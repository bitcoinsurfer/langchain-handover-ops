"""결정론적 오프라인 플래너 모델 (OfflinePlannerModel).

이 저장소의 원칙: **유료 API 호출 없이, 같은 입력이면 같은 판단·같은 기록이 나온다.**
그래서 조사 단계의 LLM 자리에 이 결정론적 모델이 들어간다. 하는 일은 두 가지다.

1) 이벤트 종류별 조사 계획(어떤 읽기 도구를 어떤 순서로 부를지)을 세운다.
2) 도구 결과를 근거(도구 호출 id)와 함께 묶어 판단 JSON 을 낸다.

실배포에서는 `handover_ops/investigation.py` 의 `resolve_model()` 에
`HANDOVER_MODEL=openai:gpt-...` 처럼 실제 모델 이름을 주면 이 파일 대신 그 모델이
같은 프롬프트·같은 도구로 같은 일을 한다. 즉 판단 게이트·임계값·기록은 코드가
쥐고 있고, 모델은 "무엇을 근거로 삼을지"만 고른다.
"""

from __future__ import annotations

import json
from typing import Any, Sequence

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

_TOOL_PLANS: dict[str, list[tuple[str, dict[str, Any] | None]]] = {
    # 결제 웹훅 누락: 주문 로그 → delivery 이력 → 최근 배포 → 런북
    "payment_webhook_gap": [
        ("search_logs", {"query": "$order_id"}),
        ("get_webhook_deliveries", {"order_id": "$order_id"}),
        ("list_recent_commits", {"since": "$since"}),
        ("lookup_runbook", {"symptom": "webhook_504"}),
    ],
    # 배포 후 장애: 에러 로그 → 최근 커밋 → 런북
    "deploy_failure": [
        ("search_logs", {"query": "$service"}),
        ("list_recent_commits", {"since": "$incident_start"}),
        ("lookup_runbook", {"symptom": "deploy_rollback"}),
    ],
    # 예약 작업 실패: 작업 로그 → 런북
    "scheduled_job_failure": [
        ("search_logs", {"query": "$job"}),
        ("lookup_runbook", {"symptom": "scheduled_job_failed"}),
    ],
    # 고객 문의: 메일 → 주문 로그 → delivery 이력 → 런북
    "customer_inquiry": [
        ("search_mail", {"query": "$order_id"}),
        ("search_logs", {"query": "$order_id"}),
        ("get_webhook_deliveries", {"order_id": "$order_id"}),
        ("lookup_runbook", {"symptom": "payment_duplicate_charge"}),
    ],
    # 정정: 메일 → 주문 로그 → delivery 이력
    "correction": [
        ("search_mail", {"query": "$order_id"}),
        ("search_logs", {"query": "$order_id"}),
        ("get_webhook_deliveries", {"order_id": "$order_id"}),
    ],
}


def _fill(arg: dict[str, Any], ctx: dict[str, str]) -> dict[str, Any] | None:
    out: dict[str, Any] = {}
    for k, v in arg.items():
        if isinstance(v, str) and v.startswith("$"):
            val = ctx.get(v[1:])
            if not val:
                return None
            out[k] = val
        else:
            out[k] = v
    return out


def _messages(task: dict[str, Any], tool_results: list[tuple[str, str, str]]) -> dict[str, Any]:
    received = task["event"].get("received_at", "")
    since = received
    try:
        from datetime import datetime, timedelta

        since = (datetime.fromisoformat(received) - timedelta(hours=3)).isoformat()
    except ValueError:
        pass
    ctx = {
        "order_id": task["event"].get("payload", {}).get("order_id", ""),
        "job": task["event"].get("payload", {}).get("job", ""),
        "service": task["event"].get("payload", {}).get("service", ""),
        "since": since,
        "incident_start": since,
    }
    by_tool: dict[str, list[dict[str, Any]]] = {}
    for call_id, name, content in tool_results:
        try:
            payload = json.loads(content)
        except json.JSONDecodeError:
            payload = {"raw": content}
        by_tool.setdefault(name, []).append({"call_id": call_id, "payload": payload})
    return {"ctx": ctx, "by_tool": by_tool}


def _find(by_tool: dict[str, list[dict[str, Any]]], name: str, key: str = "results") -> tuple[str | None, list[Any]]:
    """도구 이름으로 (첫 호출 id, 결과 리스트)를 꺼낸다."""
    rows = by_tool.get(name) or []
    if not rows:
        return None, []
    payload = rows[0]["payload"]
    return rows[0]["call_id"], payload.get(key) or []


def _claims(*pairs: tuple[str, str]) -> list[dict[str, Any]]:
    return [{"text": text, "evidence": [cid] if isinstance(cid, str) else list(cid)} for text, cid in pairs]


def _analyze(task: dict[str, Any], by_tool: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    kind = task["event"]["kind"]
    order_id = task["event"].get("payload", {}).get("order_id", "")

    if kind == "payment_webhook_gap":
        log_id, logs = _find(by_tool, "search_logs")
        dlv_id, deliveries = _find(by_tool, "get_webhook_deliveries", "deliveries")
        com_id, commits = _find(by_tool, "list_recent_commits")
        blob = json.dumps(logs, ensure_ascii=False)
        statuses = [d.get("status") for d in deliveries]

        if "TRUNCATED" in blob:
            return {
                "root_cause": "확인 불가 — 로그가 로테이션으로 잘려 원인을 특정할 수 없음",
                "confidence": 0.3,
                "claims": _claims(("로그 상세가 유실되어 원인 미확인", log_id or "")),
                "missing_info": ["webhook_error_detail"],
                "next_question": f"{order_id} 웹훅 실패 상세(아카이브 로그)를 열어 드릴까요?",
                "recommended_action": {"kind": "request_log_detail", "params": {"order_id": order_id}},
            }

        if 504 in statuses and "retry queue exhausted" in blob:
            return {
                "root_cause": "게이트웨이 504 타임아웃으로 웹훅 전송 2회 실패 후 재시도 소진 — 결제는 승인, 구독 활성화 웹훅만 미전달",
                "confidence": 0.86,
                "claims": _claims(
                    ("웹훅 전송이 504로 두 번 실패하고 재시도가 소진됨", [i for i in [dlv_id, log_id] if i]),
                    ("실패 직전 payments 배포에서 재시도 횟수가 5→2회로 줄어든 커밋이 있음", com_id or ""),
                ),
                "missing_info": [],
                "recommended_action": {"kind": "webhook_replay", "params": {"order_id": order_id, "replay_only": True}},
            }

        if 500 in statuses:
            return {
                "root_cause": "ledger 응답 유실(500) — 승인 여부가 확정되지 않아 재전송 전 확인 필요",
                "confidence": 0.6,
                "claims": _claims(("ledger write timeout으로 응답이 유실됨", dlv_id or "")),
                "missing_info": ["ledger_confirmation"],
                "next_question": "ledger 원장에서 이 주문의 승인 여부를 확인해 주실 수 있나요?",
                "recommended_action": {"kind": "request_log_detail", "params": {"order_id": order_id}},
            }

        return {
            "root_cause": "웹훅 실패 이력을 찾지 못함",
            "confidence": 0.35,
            "claims": _claims(("delivery 이력이 비어 있음", dlv_id or "")),
            "missing_info": ["delivery_history"],
            "next_question": f"{order_id} 의 결제 채널을 알려주실 수 있나요?",
            "recommended_action": {"kind": "request_log_detail", "params": {"order_id": order_id}},
        }

    if kind == "deploy_failure":
        log_id, logs = _find(by_tool, "search_logs")
        com_id, commits = _find(by_tool, "list_recent_commits")
        blob = json.dumps(logs, ensure_ascii=False)
        # 장애 시각 이전에 배포된 가장 최근 커밋 = 의심 배포
        prior = [c for c in commits if c.get("at", "") <= task["event"].get("received_at", "")]
        deploy = max(prior, key=lambda c: c["at"]) if prior else {}
        if "503" in blob and "all_orders" in blob:
            return {
                "root_cause": "v2.15.0 배포 후 결제 API 전면 503 (ledger sql pool 축소 영향) — 직전 정상 버전으로 롤백 필요",
                "confidence": 0.9,
                "claims": _claims(
                    ("결제 엔드포인트 전면 503, 에러율 0.62, 영향 범위 all_orders", log_id or ""),
                    ("장애 직전 v2.15.0 배포 커밋이 확인됨", com_id or ""),
                ),
                "missing_info": [],
                "recommended_action": {
                    "kind": "rollback_deploy",
                    "params": {
                        "service": "payments",
                        "from_sha": deploy.get("sha", ""),
                        "to_sha": deploy.get("previous_sha", "b21f7c9"),
                    },
                },
            }
        return {
            "root_cause": "배포 관련 장애로 보이나 영향 범위 확인 필요",
            "confidence": 0.5,
            "claims": _claims(("에러 로그는 확인되나 범위가 불명확", log_id or "")),
            "missing_info": ["impact_scope"],
            "next_question": "영향 범위(전체/일부)를 확인해 주실 수 있나요?",
            "recommended_action": {"kind": "request_log_detail", "params": {}},
        }

    if kind == "scheduled_job_failure":
        log_id, logs = _find(by_tool, "search_logs")
        blob = json.dumps(logs, ensure_ascii=False)
        job = task["event"].get("payload", {}).get("job", "")
        if "TRUNCATED" in blob:
            return {
                "root_cause": "원인 미확인 — 로그 로테이션으로 작업 실패 상세가 유실됨",
                "confidence": 0.3,
                "claims": _claims(("실패 로그가 잘려(TRUNCATED) 상세를 볼 수 없음", log_id or "")),
                "missing_info": ["job_error_detail"],
                "next_question": f"{job} 실패 상세를 archived 로그에서 열어 확인할까요?",
                "recommended_action": {"kind": "request_log_detail", "params": {"job": job}},
            }
        return {
            "root_cause": "예약 작업 실패 — 런북 기준 재실행 가능",
            "confidence": 0.7,
            "claims": _claims(("작업 실패 로그 확인", log_id or "")),
            "missing_info": [],
            "recommended_action": {"kind": "rerun_job", "params": {"job": job}},
        }

    if kind == "customer_inquiry":
        mail_id, mails = _find(by_tool, "search_mail")
        log_id, logs = _find(by_tool, "search_logs")
        dlv_id, deliveries = _find(by_tool, "get_webhook_deliveries", "deliveries")
        statuses = [d.get("status") for d in deliveries]
        if 500 in statuses:
            return {
                "root_cause": "ledger 응답 유실로 승인 여부가 불확실 — 중복 결제 여부는 원장 확인이 필요",
                "confidence": 0.72,
                "claims": _claims(
                    ("고객이 중복 결제를 문의함", mail_id or ""),
                    ("결제 시도가 ledger write timeout(500)으로 응답 유실됨", [i for i in [dlv_id, log_id] if i]),
                ),
                "missing_info": [],
                "recommended_action": {"kind": "customer_reply", "params": {"order_id": order_id, "tone": "확인중"}},
            }
        return {
            "root_cause": "고객 문의 — 원장 확인 후 회신 필요",
            "confidence": 0.65,
            "claims": _claims(("고객 문의 확인", mail_id or "")),
            "missing_info": [],
            "recommended_action": {"kind": "customer_reply", "params": {"order_id": order_id}},
        }

    if kind == "correction":
        mail_id, mails = _find(by_tool, "search_mail")
        log_id, logs = _find(by_tool, "search_logs")
        cancelled = any("취소" in json.dumps(m, ensure_ascii=False) for m in mails)
        if cancelled:
            return {
                "root_cause": "정정: 해당 주문은 고객이 직접 취소 요청한 건 — 결제 실패가 아니므로 이전 판단(결제 실패 안내)이 틀렸다",
                "confidence": 0.88,
                "claims": _claims(
                    ("고객 취소 요청 메일이 확인됨", mail_id or ""),
                    ("주문은 취소 처리 대상이며 재전송 대상이 아님", [i for i in [log_id, mail_id] if i]),
                ),
                "missing_info": [],
                "recommended_action": {"kind": "correction_notice", "params": {"order_id": order_id}},
            }
        return {
            "root_cause": "정정 사유를 확인하지 못함",
            "confidence": 0.4,
            "claims": _claims(("정정 근거 메일을 찾지 못함", mail_id or "")),
            "missing_info": ["correction_evidence"],
            "next_question": "정정 근거가 되는 자료를 알려주실 수 있나요?",
            "recommended_action": {"kind": "request_log_detail", "params": {"order_id": order_id}},
        }

    return {
        "root_cause": "알 수 없는 이벤트 종류",
        "confidence": 0.2,
        "claims": [],
        "missing_info": ["event_type"],
        "next_question": "이 사건이 어떤 종류인지 알려주실 수 있나요?",
        "recommended_action": {"kind": "request_log_detail", "params": {}},
    }


class OfflinePlannerModel(BaseChatModel):
    """결정론적 재현용 모델. API 키 없이 같은 입력 → 같은 판단."""

    @property
    def _llm_type(self) -> str:
        return "handover-offline-planner"

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any):  # noqa: D102
        return self

    def _generate(
        self,
        messages: Sequence[BaseMessage],
        stop: Sequence[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        task_raw = next(m.content for m in messages if isinstance(m, HumanMessage))
        task = json.loads(task_raw) if isinstance(task_raw, str) else task_raw
        kind = task["event"]["kind"]
        used = _messages(task, [])
        ctx = used["ctx"]
        results = [(m.tool_call_id, m.name, str(m.content)) for m in messages if isinstance(m, ToolMessage)]
        used = _messages(task, results)

        plan = _TOOL_PLANS.get(kind, [])
        # 1) 아직 부르지 않은 계획 도구가 있으면 도구 호출
        for step_idx, (name, args) in enumerate(plan):
            if step_idx >= len(results):
                filled = _fill(args or {}, ctx)
                if filled is None:
                    continue
                call_id = f"call-{step_idx + 1:03d}"
                msg = AIMessage(
                    content="",
                    tool_calls=[{"name": name, "args": filled, "id": call_id, "type": "tool_call"}],
                )
                return ChatResult(generations=[ChatGeneration(message=msg)])

        # 2) 계획을 다 돌았으면 근거와 함께 판단 JSON
        analysis = _analyze(task, used["by_tool"])
        analysis["tool_calls_used"] = [c for c, _, _ in results]
        msg = AIMessage(content=json.dumps(analysis, ensure_ascii=False))
        return ChatResult(generations=[ChatGeneration(message=msg)])

