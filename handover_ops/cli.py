"""CLI — 시나리오 재현 실행기.

    python -m handover_ops.cli --all                 # 8개 시나리오 전부 실행
    python -m handover_ops.cli --scenario s01        # 1개만
    python -m handover_ops.cli --table               # 실행 기록 표
    python -m handover_ops.cli --all --state-dir /tmp/handover-demo --reset

실행하면 var/state(사건·알림)와 var/outbox(모의 실행 결과), runs/(추적 기록)가 생긴다.
바깥으로 나가는 요청은 하나도 없다.
"""

from __future__ import annotations

import argparse
import json
from typing import Any

from handover_ops.graph import run_scenario
from handover_ops.recorder import Recorder
from handover_ops.scenarios import SCENARIOS, get
from handover_ops.store import Store


def _print_run(result: dict[str, Any]) -> None:
    gate = result.get("gate") or {}
    triage = result.get("triage") or {}
    draft = result.get("draft") or {}
    print(f"\n=== {result.get('run_id')} · {result.get('status')} ===")
    print(f"  TRIAGE      : {triage.get('decision')} — {triage.get('reason')}")
    if gate:
        print(f"  조사 결론   : {result.get('investigation', {}).get('root_cause')}")
        print(f"  심각도      : {gate.get('severity')}/{gate.get('threshold')} ({gate.get('shift_label')})")
        print(f"  GATE        : {gate.get('decision')} — {gate.get('reason')}")
        print(f"  알림        : {result.get('notification')}")
    if draft:
        print(f"  결과물      : [{draft.get('draft_kind')}] {draft.get('title')}")
        for line in str(draft.get("body", "")).splitlines()[:4]:
            print(f"      {line}")
    action = result.get("action") or {}
    if action:
        print(f"  실행        : {action.get('executed')} ({action.get('kind')}, approved_by={action.get('approved_by')})")
    approval = result.get("approval") or {}
    if approval:
        print(f"  사용자 응답 : {approval.get('decision')} — {approval.get('note', '')}")
    print(f"  기록        : {(result.get('record') or {}).get('path')}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="인계하는 비서 — 시나리오 실행기")
    p.add_argument("--scenario", action="append", default=[], help="실행할 시나리오 id (예: s01)")
    p.add_argument("--all", action="store_true", help="8개 시나리오 전부")
    p.add_argument("--list", action="store_true", help="시나리오 목록")
    p.add_argument("--table", action="store_true", help="실행 기록 표 출력")
    p.add_argument("--state-dir", default="var", help="사건·알림·outbox 저장 위치")
    p.add_argument("--runs-dir", default="runs", help="추적 기록 저장 위치")
    p.add_argument("--reset", action="store_true", help="시작 전에 상태/기록을 비운다(--all 은 기본 적용)")
    p.add_argument("--json", action="store_true", help="요약을 JSON 으로도 출력")
    args = p.parse_args(argv)

    store = Store(args.state_dir)
    rec = Recorder(args.runs_dir)

    if args.list:
        for s in SCENARIOS:
            print(f"{s['id']}  {s['title']}")
        return 0

    if args.table:
        print(rec.table())
        return 0

    if args.reset or args.all:
        # --all 은 "9건 전체를 다시 낸다"는 뜻이므로 항상 깨끗한 상태에서 시작한다.
        # (색인은 run_id 로 upsert 되므로 겹치지도 않지만, 이전 실행에서 사라진
        #  시나리오의 낡은 파일이 남지 않게 같이 비운다.)
        store.reset()
        rec.reset()

    targets = SCENARIOS if args.all else [get(sid) for sid in args.scenario]
    if not targets:
        p.print_help()
        return 1

    summaries: list[dict[str, Any]] = []
    for scenario in targets:
        # 시나리오는 각각 초기 상태에서 시작한다(다른 시나리오와 상태가 섞이지 않게)
        store.reset()
        results = run_scenario(scenario, store=store, recorder=rec)
        for result in results:
            _print_run(result)
            summaries.append(
                {
                    "run_id": result.get("run_id"),
                    "status": result.get("status"),
                    "incident": (result.get("incident") or {}).get("id"),
                    "decision": (result.get("gate") or {}).get("decision"),
                    "severity": (result.get("gate") or {}).get("severity"),
                    "notification": (result.get("notification") or {}).get("plan"),
                }
            )

    if args.json:
        print(json.dumps(summaries, ensure_ascii=False, indent=2))
    print("\n" + rec.table())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
