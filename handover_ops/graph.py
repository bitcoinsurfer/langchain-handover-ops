"""LangGraph 상태 머신 — 인계하는 비서.

    INGEST → TRIAGE → INVESTIGATE → DRAFT → GATE → ACT → RECORD
                 │(중복·해결됨)          │(보류)      │(거절)
                 └→ 침묵(기록만)          └→ 질문      └→ 거절 기록

설계 원칙
- TRIAGE 에서 "이미 열린 사건 / 이미 해결된 사건 / 방금 알린 사건"을 걸러 개입하지 않는다.
- INVESTIGATE 는 Deep Agents 가 읽기 도구로 원문을 확인한다.
- GATE 는 근거 부족 → 보류, 교대 임계값 미만 → 인계 브리핑 이월, 외부 영향 → 승인 카드.
- 승인은 LangGraph interrupt 로 진짜 사람 응답을 기다린다(앱 1탭).
- 모든 판단·근거·실행은 RECORD 에서 JSON 기록으로 남는다.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timedelta
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from handover_ops.drafts import build_draft
from handover_ops.gate import compute_severity, decide
from handover_ops.investigation import investigate
from handover_ops.profiles import load_profiles, shift_at
from handover_ops.recorder import Recorder
from handover_ops.state import HandoverState
from handover_ops.store import Store
from handover_ops.tools.read_tools import Fixtures

MIN_CONFIDENCE = 0.6
REOPEN_WINDOW_HOURS = 6
NOTIFY_COOLDOWN_MIN = 30


def signature(event: dict[str, Any]) -> str:
    """같은 사건인지 비교하는 지문 — payload 만 본다(수신 시각 제외)."""
    payload = event.get("payload", {}) or {}
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def build_graph(
    store: Store | None = None,
    recorder: Recorder | None = None,
    model: Any = None,
    fixtures: Fixtures | None = None,
    checkpointer: Any = None,
):
    store = store or Store()
    rec = recorder or Recorder()
    fx = fixtures or Fixtures()
    saver = checkpointer if checkpointer is not None else InMemorySaver()

    def _now(state: HandoverState) -> datetime:
        return datetime.fromisoformat(state["now"])

    # ---------------- INGEST ----------------
    def ingest(state: HandoverState) -> dict[str, Any]:
        profiles = load_profiles()
        profile = profiles[state["profile_id"]]
        shift = shift_at(_now(state), profile)
        entry = {
            "step": "INGEST",
            "at": state["now"],
            "event": state["event"].get("id"),
            "kind": state["event"].get("kind"),
            "shift": f"{shift['name']} ({shift['label']})",
            "detail": f"이벤트 수신 · {event_summary(state['event'])}",
        }
        return {"profile": profile, "shift": shift, "trace": [entry]}

    # ---------------- TRIAGE ----------------
    def triage(state: HandoverState) -> dict[str, Any]:
        ev = state["event"]
        now = _now(state)
        dedup = ev["dedup_key"]
        sig = signature(ev)

        # 1) 정정 이벤트는 기존 사건을 이어받는다
        if ev.get("corrects_incident"):
            inc = store.get(ev["corrects_incident"])
            if inc:
                store.touch(
                    inc,
                    state["now"],
                    {"type": "correction", "detail": ev.get("note", "정정 이벤트 수신")},
                )
                return {
                    "incident": inc,
                    "triage": {
                        "decision": "correction",
                        "reason": f"{inc['id']} 에 대한 정정 — 열린 사건을 다시 조사",
                        "evidence": [f"event:{ev.get('id')}"],
                    },
                    "trace": [{"step": "TRIAGE", "at": state["now"], "decision": "correction",
                               "reason": f"{inc['id']} 정정 접수", "evidence": [f"event:{ev.get('id')}"]}],
                }

        # 2) 같은 건이 이미 열려 있으면 병합하고 조용히 넘어간다
        opened = store.find_by_key(dedup)
        if opened:
            opened["occurrences"] = int(opened.get("occurrences", 1)) + 1
            opened.setdefault("event_ids", []).append(ev.get("id", ""))
            store.touch(opened, state["now"],
                        {"type": "duplicate", "detail": f"같은 사건 재수신 ({opened['occurrences']}번째)"})
            return {
                "incident": opened,
                "status": "merged",
                "triage": {
                    "decision": "duplicate",
                    "reason": f"{opened['id']} 가 이미 열려 있음 — 병합하고 알림 없음",
                    "evidence": [f"incident:{opened['id']}"],
                },
                "trace": [{"step": "TRIAGE", "at": state["now"], "decision": "duplicate",
                           "reason": f"{opened['id']} 병합", "evidence": [f"incident:{opened['id']}"]}],
            }

        # 3) 이미 해결된 사건이 같은 내용으로 다시 들어오면 아무것도 하지 않는다
        closed = store.last_closed_by_key(dedup)
        if closed and closed.get("closed_at"):
            closed_at = datetime.fromisoformat(closed["closed_at"])
            hours = (now - closed_at).total_seconds() / 3600
            if hours <= REOPEN_WINDOW_HOURS and closed.get("signature") in (None, sig):
                return {
                    "incident": closed,
                    "status": "silent",
                    "triage": {
                        "decision": "already_resolved",
                        "reason": f"{closed['id']} 는 {hours:.1f}시간 전 해결됨 · 새 근거 없음 → 개입하지 않음",
                        "evidence": [f"incident:{closed['id']}"],
                    },
                    "trace": [{"step": "TRIAGE", "at": state["now"], "decision": "already_resolved",
                               "reason": f"{closed['id']} 해결 후 재수신, 새 근거 없음",
                               "evidence": [f"incident:{closed['id']}"]}],
                }

        # 4) 방금 같은 알림을 보냈으면 억제
        if store.notified_within(dedup, now, NOTIFY_COOLDOWN_MIN):
            inc = store.new_incident(ev, state["now"])
            inc["signature"] = sig
            return {
                "incident": inc,
                "status": "silent",
                "triage": {
                    "decision": "recently_notified",
                    "reason": f"{NOTIFY_COOLDOWN_MIN}분 내 같은 알림 발송 이력 → 억제",
                    "evidence": [f"notification:{dedup}"],
                },
                "trace": [{"step": "TRIAGE", "at": state["now"], "decision": "recently_notified",
                           "reason": "알림 억제 구간", "evidence": [f"notification:{dedup}"]}],
            }

        # 5) 새 사건
        inc = store.new_incident(ev, state["now"])
        inc["signature"] = sig
        return {
            "incident": inc,
            "triage": {
                "decision": "new",
                "reason": f"같은 건 없음 → {inc['id']} 신규 등록",
                "evidence": [f"incident:{inc['id']}"],
            },
            "trace": [{"step": "TRIAGE", "at": state["now"], "decision": "new",
                       "reason": f"{inc['id']} 신규 사건", "evidence": [f"incident:{inc['id']}"]}],
        }

    # ---------------- INVESTIGATE ----------------
    def investigate_node(state: HandoverState) -> dict[str, Any]:
        inv = investigate(state["event"], state["incident"], state["shift"], model=model, fixtures=fx)
        entry = {
            "step": "INVESTIGATE",
            "at": state["now"],
            "agent": "deep-agents",
            "root_cause": inv.get("root_cause"),
            "confidence": inv.get("confidence"),
            "tool_calls": inv.get("tool_calls", []),
            "detail": " · ".join(f"{e['tool']}({json.dumps(e['args'], ensure_ascii=False)})" for e in inv.get("evidence", [])),
        }
        return {"investigation": inv, "trace": [entry]}

    # ---------------- VALIDATE ----------------
    def validate_node(state: HandoverState) -> dict[str, Any]:
        inv = state["investigation"]
        evidence_ids = {e["call_id"] for e in inv.get("evidence", [])}
        reasons: list[str] = []
        unverified = [
            c for c in inv.get("claims", []) if not c.get("evidence") or any(
                e not in evidence_ids for e in c.get("evidence", [])
            )
        ]
        if unverified:
            reasons.append(f"근거 없는 주장 {len(unverified)}건")
        if not inv.get("claims"):
            reasons.append("주장 없음")
        if inv.get("missing_info"):
            reasons.append("빠진 정보: " + ", ".join(inv["missing_info"]))
        if float(inv.get("confidence", 0.0)) < MIN_CONFIDENCE:
            reasons.append(f"confidence {inv.get('confidence')} < {MIN_CONFIDENCE}")

        validation = {
            "ok": not reasons,
            "needs_info": bool(reasons),
            "reasons": reasons,
            "verified_claims": len(inv.get("claims", [])) - len(unverified),
            "evidence_count": len(evidence_ids),
        }
        return {
            "validation": validation,
            "trace": [{"step": "VALIDATE", "at": state["now"], "ok": validation["ok"],
                       "reasons": reasons, "detail": f"근거 {len(evidence_ids)}건 · 검증된 주장 {validation['verified_claims']}건"}],
        }

    # ---------------- DRAFT ----------------
    def draft_node(state: HandoverState) -> dict[str, Any]:
        draft = build_draft(state["event"], state["incident"], state["investigation"], state["shift"])
        return {
            "draft": draft,
            "trace": [{"step": "DRAFT", "at": state["now"], "kind": draft["draft_kind"],
                       "risk": draft["risk"], "title": draft["title"]}],
        }

    # ---------------- GATE ----------------
    def gate_node(state: HandoverState) -> dict[str, Any]:
        severity, parts = compute_severity(state["event"], state["incident"])
        action_kind = state["draft"].get("action_kind", "internal_note")
        decision = decide(severity, state["shift"], action_kind, state["validation"])
        gate = {**decision, "severity_parts": parts, "action_kind": action_kind}
        return {
            "gate": gate,
            "notification": decision["notification"],
            "trace": [{"step": "GATE", "at": state["now"], "decision": decision["decision"],
                       "severity": severity, "threshold": decision["threshold"],
                       "reason": decision["reason"], "severity_parts": parts}],
        }

    # ---------------- APPROVAL (사람 1탭) ----------------
    def approval_node(state: HandoverState) -> dict[str, Any]:
        gate = state["gate"]
        draft = state["draft"]
        card = {
            "type": "approval_card",
            "incident": state["incident"]["id"],
            "title": draft["title"],
            "severity": gate["severity"],
            "threshold": gate["threshold"],
            "shift": gate["shift_label"],
            "body": draft["body"],
            "basis": draft.get("basis", ""),
            "command": draft.get("paired_command", ""),
            "options": ["approve", "reject"],
        }
        response = interrupt(card)
        if not isinstance(response, dict):
            response = {"decision": str(response)}
        response.setdefault("by", "user")
        rejected = response.get("decision") == "reject"
        return {
            "approval": response,
            **(({"status": "rejected"}) if rejected else {}),
            "trace": [{"step": "APPROVAL", "at": state["now"], "decision": "approval_response",
                       "reason": f"사용자 응답: {response.get('decision')}",
                       "evidence": [f"incident:{state['incident']['id']}"]}],
        }

    # ---------------- ACT ----------------
    def act_node(state: HandoverState) -> dict[str, Any]:
        gate = state["gate"]
        approval = state.get("approval") or {}
        auto = gate["decision"] == "auto"
        if not (auto or approval.get("decision") == "approve"):
            return {"action": {"executed": False, "reason": "승인되지 않음"}, "trace": []}

        action_kind = state["draft"]["action_kind"]
        order = state["event"].get("payload", {}).get("order_id", "")
        run_id = state["run_id"]
        payload = {
            "run_id": run_id,
            "incident": state["incident"]["id"],
            "kind": action_kind,
            "approved_by": "auto" if auto else approval.get("by", "user"),
            "note": approval.get("note", ""),
            "draft": state["draft"]["body"],
            "command": state["draft"].get("paired_command", ""),
        }
        name = f"{run_id}-{action_kind}{('-' + order) if order else ''}.json"
        path = store.write_outbox(name, payload)

        inc = state["incident"]
        inc.setdefault("actions", []).append({"at": state["now"], "kind": action_kind, "path": path,
                                              "approved_by": payload["approved_by"]})
        inc.setdefault("drafts", []).append({"at": state["now"], "title": state["draft"]["title"],
                                             "kind": state["draft"]["draft_kind"], "status": "executed"})
        if action_kind in ("rollback_deploy", "correction_notice"):
            inc["status"] = "resolved"
            inc["closed_at"] = state["now"]
        store.touch(inc, state["now"], {"type": "action", "detail": f"{action_kind} 실행 ({name})"})

        return {
            "action": {"executed": True, "kind": action_kind, "path": path,
                       "approved_by": payload["approved_by"], "order_id": order},
            "status": "acted",
            "incident": inc,
            "trace": [{"step": "ACT", "at": state["now"], "action": action_kind, "executed": True,
                       "evidence": [f"outbox:{name}"]}],
        }

    # ---------------- RECORD ----------------
    def record_node(state: HandoverState) -> dict[str, Any]:
        gate = state.get("gate") or {}
        notification = state.get("notification") or {}
        status = state.get("status")
        if status is None:
            status = {
                "hold": "held",
                "defer": "deferred",
                "silent": "silent",
                "approval": "awaiting",
                "auto": "acted",
            }.get(gate.get("decision"), "silent")

        inc = state.get("incident")
        if inc:
            # 알림 발송 기록 (지금 알림 / 인계 브리핑 이월)
            if notification.get("plan") in ("now", "digest"):
                store.add_notification(
                    {
                        "at": state["now"],
                        "dedup_key": inc["dedup_key"],
                        "incident": inc["id"],
                        "plan": notification["plan"],
                        "channel": notification.get("channel"),
                        "severity": gate.get("severity"),
                        "deliver_at": notification.get("deliver_at"),
                        "run_id": state["run_id"],
                    }
                )
                inc["notification_count"] = int(inc.get("notification_count", 0)) + 1
                inc["last_notified_at"] = state["now"]
            detail = state.get("triage", {}).get("reason") or gate.get("reason") or status
            store.touch(inc, state["now"], {"type": "run_end", "detail": f"{state['run_id']} → {status}: {detail}"})

        record = rec.write({**state, "status": status, "trace": [*(state.get("trace") or []), {"step": "RECORD", "at": state["now"], "status": status}]})
        entry = {
            "step": "RECORD",
            "at": state["now"],
            "status": status,
            "path": record["path"],
            "summary": record["summary"],
        }
        return {"status": status, "record": record, "trace": [entry]}

    # ---------------- 라우팅 ----------------
    def after_triage(state: HandoverState) -> str:
        return "record" if state.get("status") in ("merged", "silent") else "investigate"

    def after_gate(state: HandoverState) -> str:
        decision = state["gate"]["decision"]
        if decision == "approval":
            return "approval"
        if decision == "auto":
            return "act"
        return "record"

    def after_approval(state: HandoverState) -> str:
        decision = (state.get("approval") or {}).get("decision")
        if decision == "approve":
            return "act"
        if decision == "reject":
            return "record"
        return "record"

    g = StateGraph(HandoverState)
    g.add_node("ingest", ingest)
    g.add_node("triage", triage)
    g.add_node("investigate", investigate_node)
    g.add_node("validate", validate_node)
    g.add_node("draft", draft_node)
    g.add_node("gate", gate_node)
    g.add_node("approval", approval_node)
    g.add_node("act", act_node)
    g.add_node("record", record_node)

    g.add_edge(START, "ingest")
    g.add_edge("ingest", "triage")
    g.add_conditional_edges("triage", after_triage, {"investigate": "investigate", "record": "record"})
    g.add_edge("investigate", "validate")
    g.add_edge("validate", "draft")
    g.add_edge("draft", "gate")
    g.add_conditional_edges("gate", after_gate, {"approval": "approval", "act": "act", "record": "record"})
    g.add_conditional_edges("approval", after_approval, {"act": "act", "record": "record"})
    g.add_edge("act", "record")
    g.add_edge("record", END)

    return g.compile(checkpointer=saver)


def event_summary(event: dict[str, Any]) -> str:
    payload = event.get("payload", {}) or {}
    bits = [f"{k}={v}" for k, v in payload.items() if not isinstance(v, (dict, list))]
    return f"{event.get('source', '-')} · " + (", ".join(bits) if bits else event.get("note", ""))


def new_run_id(scenario_id: str) -> str:
    return f"{scenario_id}-{uuid.uuid4().hex[:6]}"


def run_scenario(
    scenario: dict[str, Any],
    store: Store | None = None,
    recorder: Recorder | None = None,
    model: Any = None,
    fixtures: Fixtures | None = None,
) -> list[dict[str, Any]]:
    """시나리오 1개(1개 이상의 이벤트 단계)를 끝까지 실행한다.

    승인 카드가 뜨면 시나리오에 적힌 사용자 응답으로 재개한다(1탭 응답 재현).
    """
    store = store or Store()
    graph = build_graph(store=store, recorder=recorder, model=model, fixtures=fixtures)
    results: list[dict[str, Any]] = []

    setup = scenario.get("setup") or {}
    for inc in setup.get("incidents", []):
        store.upsert(dict(inc))
    for note in setup.get("notifications", []):
        store.add_notification(dict(note))

    last_incident: str | None = None
    for phase in scenario["events"]:
        event = dict(phase["event"])
        if event.get("corrects_incident") == "$last":
            event["corrects_incident"] = last_incident or ""
        run_id = f"{scenario['id']}-{event['id']}"
        state_in = {
            "run_id": run_id,
            "scenario_id": scenario["id"],
            "now": phase["now"],
            "event": event,
            "profile_id": scenario.get("profile_id", "shift_3_2"),
            "trace": [],
        }
        config = {"configurable": {"thread_id": run_id}}
        out = graph.invoke(state_in, config)

        if "__interrupt__" in out:
            user = phase.get("user") or {}
            decision = (user.get("approval") or {}).get("decision", "no_answer")
            out = graph.invoke(
                Command(resume={"decision": decision,
                                "by": user.get("approval", {}).get("by", "user"),
                                "note": user.get("approval", {}).get("note", "")}),
                config,
            )
        results.append(out)
        last_incident = (out.get("incident") or {}).get("id") or last_incident
    return results
