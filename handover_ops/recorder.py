"""RECORD 단계 — 입력·근거·도구 호출·최종 행동(또는 보류 사유)을 남긴다.

LangSmith 를 붙이면 같은 흐름이 그대로 trace 로 올라간다
(LANGCHAIN_TRACING_V2=true, LANGCHAIN_API_KEY=... — `.env.example` 참고).
키가 없을 때도 심사·검증에 필요한 기록이 남도록 로컬 JSON 기록을 항상 쓴다.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

KEEP_KEYS = (
    "run_id",
    "scenario_id",
    "now",
    "profile_id",
    "event",
    "shift",
    "incident",
    "triage",
    "investigation",
    "validation",
    "draft",
    "gate",
    "approval",
    "action",
    "notification",
    "status",
    "trace",
)


class Recorder:
    def __init__(self, root: str | Path | None = None) -> None:
        self.root = Path(root or os.environ.get("HANDOVER_RUNS_DIR", "runs"))
        self.root.mkdir(parents=True, exist_ok=True)

    def write(self, state: dict[str, Any]) -> dict[str, Any]:
        run_id = state["run_id"]
        gate = state.get("gate", {}) or {}
        incident = state.get("incident", {}) or {}
        summary = (
            f"{incident.get('id', '-')} · {state['event'].get('kind')} · "
            f"심각도 {gate.get('severity', '-')}/{gate.get('threshold', '-')}"
            f"({gate.get('shift_label', '-')}) · {state.get('status')}"
        )
        payload = {k: state.get(k) for k in KEEP_KEYS}
        payload["summary"] = summary
        payload["recorded_at"] = datetime.now().astimezone().isoformat(timespec="seconds")

        path = self.root / f"{run_id}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        with (self.root / "index.jsonl").open("a", encoding="utf-8") as f:
            f.write(
                json.dumps(
                    {
                        "run_id": run_id,
                        "scenario_id": state.get("scenario_id"),
                        "at": state.get("now"),
                        "incident": incident.get("id"),
                        "status": state.get("status"),
                        "severity": gate.get("severity"),
                        "threshold": gate.get("threshold"),
                        "shift": gate.get("shift"),
                        "decision": gate.get("decision"),
                        "notification": (state.get("notification") or {}).get("plan"),
                        "summary": summary,
                        "path": str(path),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
        return {"path": str(path), "summary": summary}

    def table(self) -> str:
        index = self.root / "index.jsonl"
        if not index.exists():
            return "(기록 없음)"
        rows = [json.loads(line) for line in index.read_text(encoding="utf-8").splitlines() if line.strip()]
        head = "| run | 시나리오 | 사건 | 심각도/임계값 | 교대 | 판정 | 알림 | 상태 |"
        sep = "|---|---|---|---|---|---|---|---|"
        body = [
            f"| {r['run_id']} | {r['scenario_id']} | {r['incident'] or '-'} | "
            f"{r['severity'] if r['severity'] is not None else '-'}/{r['threshold'] if r['threshold'] is not None else '-'} | "
            f"{r['shift'] or '-'} | {r['decision'] or '-'} | {r['notification'] or '-'} | {r['status']} |"
            for r in rows
        ]
        return "\n".join([head, sep, *body])
