"""runs/*.json 을 읽어 설명서에 붙일 실행 기록 요약(docs/execution-records.md)을 만든다.

    python3 scripts/make_records_doc.py
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "runs"
OUT = ROOT / "docs" / "execution-records.md"


def main() -> None:
    files = sorted(RUNS.glob("s*.json"))
    rows: list[str] = []
    details: list[str] = []
    for f in files:
        r = json.loads(f.read_text(encoding="utf-8"))
        gate = r.get("gate") or {}
        draft = r.get("draft") or {}
        inv = r.get("investigation") or {}
        triage = r.get("triage") or {}
        action = r.get("action") or {}
        noti = r.get("notification") or {}
        rows.append(
            "| {run} | {kind} | {shift} | {sev}/{thr} | {dec} | {plan} | **{status}** |".format(
                run=r["run_id"],
                kind=r["event"]["kind"],
                shift=gate.get("shift") or "-",
                sev=gate.get("severity", "-"),
                thr=gate.get("threshold", "-"),
                dec=gate.get("decision") or triage.get("decision"),
                plan=noti.get("plan") or "-",
                status=r["status"],
            )
        )
        lines = [
            f"### {r['run_id']} — {r['status']}",
            "",
            f"- **입력**: `{r['event']['kind']}` / `{r['event']['dedup_key']}` ({r['now']})",
            f"- **TRIAGE**: {triage.get('decision')} — {triage.get('reason')}",
        ]
        if inv:
            lines += [
                f"- **조사 결론**: {inv.get('root_cause')} (confidence {inv.get('confidence')})",
                f"- **도구 호출**: " + ", ".join(f"`{c}`" for c in inv.get("tool_calls", [])),
                "- **근거**: " + " / ".join(
                    f"{c['text']} [{', '.join(c['evidence'])}]" for c in inv.get("claims", [])
                ),
            ]
        if draft:
            body = " ".join(draft.get("body", "").split())[:180]
            lines += [f"- **결과물** ({draft.get('draft_kind')}): {body}…"]
        if gate:
            lines += [f"- **GATE**: {gate.get('decision')} — {gate.get('reason')}"]
            lines += [f"- **알림**: {noti}"]
        if action:
            lines += [f"- **실행**: {action.get('executed')} · {action.get('kind')} · 승인자 {action.get('approved_by')}"]
        if r.get("approval"):
            lines += [f"- **사용자 응답**: {r['approval'].get('decision')} ({r['approval'].get('note', '')})"]
        lines += [f"- **기록 파일**: `runs/{f.name}`", ""]
        details.append("\n".join(lines))

    doc = [
        f"# 실행 기록 {len(files)}건 (자동 생성)",
        "",
        "`python -m handover_ops.cli --all` 로 재현한 결과를 `scripts/make_records_doc.py` 가 정리한 문서다.",
        "설명서 7쪽(실행 기록 요약)에 그대로 붙일 수 있다.",
        "",
        "| run | 사건 종류 | 교대 | 심각도/임계값 | 판정 | 알림 | 상태 |",
        "|---|---|---|---|---|---|---|",
        *rows,
        "",
        "---",
        "",
        *details,
    ]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(doc), encoding="utf-8")
    print(f"wrote {OUT} ({len(files)} records)")


if __name__ == "__main__":
    main()
