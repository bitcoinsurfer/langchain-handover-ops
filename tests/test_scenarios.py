"""8개 시나리오 회귀 시험.

    pytest -q

시험은 전부 오프라인으로 돈다(API 키·네트워크 없음). 같은 입력이면 같은 판단이
나오는지, 그리고 "개입하지 않아야 할 때 개입하지 않는지"를 확인한다.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from handover_ops.graph import run_scenario
from handover_ops.recorder import Recorder
from handover_ops.scenarios import SCENARIOS, get, night_event_under_day_shift
from handover_ops.store import Store


def _run(scenario: dict, tmp_path: Path) -> list[dict]:
    store = Store(tmp_path / "var")
    rec = Recorder(tmp_path / "runs")
    return run_scenario(scenario, store=store, recorder=rec)


def _outbox(tmp_path: Path) -> list[dict]:
    files = sorted((tmp_path / "var" / "outbox").glob("*.json"))
    return [json.loads(f.read_text(encoding="utf-8")) for f in files]


# ---------------------------------------------------------------- 1
def test_s01_new_incident_investigates_and_acts_after_approval(tmp_path):
    out = _run(get("s01"), tmp_path)[0]
    assert out["status"] == "acted"
    assert out["triage"]["decision"] == "new"
    assert out["gate"]["decision"] == "approval"
    assert out["approval"]["decision"] == "approve"
    assert out["action"]["executed"] is True
    assert out["action"]["kind"] == "webhook_replay"
    assert out["notification"]["plan"] == "now"
    assert "MS-2412-0041" in out["draft"]["body"]
    # 실제 발송이 아니라 outbox 파일로만 남는다
    assert [o for o in _outbox(tmp_path) if o["kind"] == "webhook_replay"]


# ---------------------------------------------------------------- 2
def test_s02_duplicate_merges_without_notification(tmp_path):
    out = _run(get("s02"), tmp_path)[0]
    assert out["status"] == "merged"
    assert out["triage"]["decision"] == "duplicate"
    assert out["incident"]["id"] == "INC-0005"
    assert out["incident"]["occurrences"] == 2
    # 알림이 추가되지 않았다 (기존 1건 그대로)
    assert out["incident"]["notification_count"] == 1
    assert _outbox(tmp_path) == []


# ---------------------------------------------------------------- 3
def test_s03_already_resolved_stays_silent(tmp_path):
    out = _run(get("s03"), tmp_path)[0]
    assert out["status"] == "silent"
    assert out["triage"]["decision"] == "already_resolved"
    assert out["incident"]["id"] == "INC-0009"
    assert out["incident"]["status"] == "resolved"
    assert "gate" not in {k for k, v in out.items() if v}  # 조사·게이트까지 가지 않음
    assert _outbox(tmp_path) == []


# ---------------------------------------------------------------- 4
def test_s04_user_rejection_is_recorded_and_nothing_executes(tmp_path):
    out = _run(get("s04"), tmp_path)[0]
    assert out["status"] == "rejected"
    assert out["approval"]["decision"] == "reject"
    assert out.get("action", {}).get("executed") is not True
    assert _outbox(tmp_path) == []
    record = json.loads(Path(out["record"]["path"]).read_text(encoding="utf-8"))
    assert record["approval"]["decision"] == "reject"
    assert record["status"] == "rejected"


# ---------------------------------------------------------------- 5
def test_s05_missing_information_holds_and_asks(tmp_path):
    out = _run(get("s05"), tmp_path)[0]
    assert out["status"] == "held"
    assert out["gate"]["decision"] == "hold"
    assert out["investigation"]["missing_info"] == ["job_error_detail"]
    assert out["draft"]["draft_kind"] == "question"
    assert out["notification"]["plan"] == "now"
    assert _outbox(tmp_path) == []


# ---------------------------------------------------------------- 6
def test_s06_correction_supersedes_previous_judgement(tmp_path):
    outs = _run(get("s06"), tmp_path)
    first, second = outs
    assert first["draft"]["draft_kind"] == "customer_reply"
    assert second["triage"]["decision"] == "correction"
    assert second["status"] == "acted"
    assert second["draft"]["draft_kind"] == "correction_notice"
    assert "이전 안내를 정정" in second["draft"]["body"]
    assert second["incident"]["status"] == "resolved"
    kinds = [a["kind"] for a in second["incident"]["actions"]]
    assert kinds == ["webhook_replay", "correction_notice"]


# ---------------------------------------------------------------- 7
def test_s07_night_shift_defers_to_handover_briefing(tmp_path):
    out = _run(get("s07"), tmp_path)[0]
    assert out["gate"]["shift"] == "night"
    assert out["status"] == "deferred"
    assert out["gate"]["decision"] == "defer"
    assert out["notification"]["plan"] == "digest"
    assert out["notification"]["deliver_at"].endswith("T07:00:00+09:00")
    assert out["gate"]["severity"] < out["gate"]["threshold"]


def test_s07_same_event_in_day_shift_alerts_immediately(tmp_path):
    """개인화: 근무표(교대)만 바뀌어도 행동이 달라진다."""
    night = _run(get("s07"), tmp_path / "night")[0]
    day = _run(night_event_under_day_shift(), tmp_path / "day")[0]
    assert night["gate"]["severity"] == day["gate"]["severity"]  # 같은 사건, 같은 심각도
    assert night["notification"]["plan"] == "digest"
    assert day["notification"]["plan"] == "now"
    assert night["gate"]["decision"] == "defer"
    assert day["gate"]["decision"] == "approval"


# ---------------------------------------------------------------- 8
def test_s08_night_urgent_escalates_with_phone_call(tmp_path):
    out = _run(get("s08"), tmp_path)[0]
    assert out["gate"]["decision"] == "approval"
    assert out["notification"]["channel"] == "phone_call"
    assert out["action"]["executed"] is True
    assert out["action"]["kind"] == "rollback_deploy"
    assert out["incident"]["status"] == "resolved"


# ------------------------------------------------ 기록(통제·추적) 요건
def test_every_claim_has_evidence_and_record_traces_the_run(tmp_path):
    out = _run(get("s01"), tmp_path)[0]
    evidence_ids = {e["call_id"] for e in out["investigation"]["evidence"]}
    assert evidence_ids, "도구 호출 기록이 있어야 한다"
    for claim in out["investigation"]["claims"]:
        assert claim["evidence"], f"근거 없는 주장: {claim}"
        assert set(claim["evidence"]) <= evidence_ids

    record = json.loads(Path(out["record"]["path"]).read_text(encoding="utf-8"))
    for key in ("event", "triage", "investigation", "draft", "gate", "action", "trace"):
        assert record[key], f"기록에 {key} 가 빠졌다"
    steps = [t["step"] for t in record["trace"]]
    assert steps[0] == "INGEST" and steps[-1] == "RECORD"
    assert {"TRIAGE", "INVESTIGATE", "VALIDATE", "DRAFT", "GATE", "ACT"} <= set(steps)


def test_runs_offline_without_api_key(monkeypatch, tmp_path):
    monkeypatch.delenv("HANDOVER_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    out = _run(get("s01"), tmp_path)[0]
    assert out["investigation"]["model"] == "offline-planner"


def test_index_does_not_grow_when_scenarios_rerun(tmp_path):
    """색인 회귀 시험 — 같은 실행을 두 번 돌려도 index.jsonl 이 늘지 않는다.

    (수정 전: runs/index.jsonl 이 9 → 18 → 27행으로 누적됐다.)
    """
    store = Store(tmp_path / "var")
    rec = Recorder(tmp_path / "runs")
    for _ in range(2):
        for scenario in SCENARIOS:
            store.reset()
            run_scenario(scenario, store=store, recorder=rec)
    rows = [json.loads(line) for line in (tmp_path / "runs" / "index.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(rows) == 9
    assert len({r["run_id"] for r in rows}) == 9
    assert [r["run_id"] for r in rows] == [
        "s01-e01", "s02-e02", "s03-e03", "s04-e04", "s05-e05", "s06-e06a", "s06-e06b", "s07-e07", "s08-e08",
    ]
    assert len(list((tmp_path / "runs").glob("*.json"))) == 9


def test_all_scenarios_are_runnable(tmp_path):
    for scenario in SCENARIOS:
        outs = _run(scenario, tmp_path / scenario["id"])
        assert outs, scenario["id"]
        assert outs[-1]["status"] in {
            "acted", "merged", "silent", "held", "deferred", "rejected", "awaiting"
        }
