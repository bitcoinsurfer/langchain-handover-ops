"""읽기 도구 — 원문·이전 상태를 확인하는 용도.

모든 도구는 로컬 fixture 만 읽는다. 실제 마켓서퍼 고객정보·API 키는 없고
전부 비식별 모의 데이터다. 도구 결과는 1,200자까지만 돌려준다
(에이전트가 긴 로그를 통째로 삼키지 않게 하는 실무 습관).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from langchain_core.tools import BaseTool, tool

FIXTURES_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "fixtures"
MAX_CHARS = 2000
LEVEL_RANK = {"ERROR": 0, "WARN": 1, "INFO": 2}


@dataclass
class Fixtures:
    root: Path = FIXTURES_DIR
    _cache: dict[str, Any] = field(default_factory=dict)

    def _load(self, name: str) -> Any:
        if name not in self._cache:
            path = self.root / name
            if path.suffix == ".jsonl":
                rows = []
                for line in path.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        rows.append(json.loads(line))
                self._cache[name] = rows
            else:
                self._cache[name] = json.loads(path.read_text(encoding="utf-8"))
        return self._cache[name]

    @property
    def logs(self) -> list[dict[str, Any]]:
        return self._load("ops_logs.jsonl")

    @property
    def deliveries(self) -> dict[str, list[dict[str, Any]]]:
        return self._load("webhook_deliveries.json")

    @property
    def commits(self) -> list[dict[str, Any]]:
        return self._load("commits.json")

    @property
    def mails(self) -> list[dict[str, Any]]:
        return self._load("mails.json")

    @property
    def runbooks(self) -> dict[str, dict[str, Any]]:
        return self._load("runbooks.json")


def _dump(payload: Any) -> str:
    """JSON 문자열을 돌려주되, 길면 JSON 을 깨지 않고 목록을 줄인다."""
    def _shrink(obj: Any) -> Any:
        if isinstance(obj, str):
            return obj if len(obj) <= 200 else obj[:200] + "…"
        if isinstance(obj, list):
            return [_shrink(x) for x in obj]
        if isinstance(obj, dict):
            return {k: _shrink(v) for k, v in obj.items()}
        return obj

    payload = _shrink(payload)
    for key in ("results", "deliveries"):
        if isinstance(payload.get(key), list):
            while len(payload[key]) > 1 and len(json.dumps(payload, ensure_ascii=False)) > MAX_CHARS:
                payload[key].pop()
            if len(json.dumps(payload, ensure_ascii=False)) > MAX_CHARS or payload[key]:
                payload[f"{key}_note"] = "결과가 길어 일부만 표시"
    s = json.dumps(payload, ensure_ascii=False)
    return s if len(s) <= MAX_CHARS else json.dumps({"truncated": True, "raw": s[:MAX_CHARS]}, ensure_ascii=False)


def build_read_tools(fixtures: Fixtures | None = None) -> list[BaseTool]:
    fx = fixtures or Fixtures()

    @tool
    def search_logs(query: str, service: str = "") -> str:
        """운영 로그를 검색한다. query 는 부분 문자열(주문번호, job 이름, 에러코드 등)."""
        q = query.lower()
        hits = [
            row
            for row in fx.logs
            if q in json.dumps(row, ensure_ascii=False).lower()
            and (not service or row.get("service") == service)
        ]
        # 실제 검색처럼 관련도 순: 심각한 로그 먼저, 같으면 시간 순
        hits.sort(key=lambda r: (LEVEL_RANK.get(r.get("level", "INFO"), 3), r.get("ts", "")))
        return _dump({"tool": "search_logs", "query": query, "matches": len(hits), "results": hits[:8]})

    @tool
    def get_webhook_deliveries(order_id: str) -> str:
        """주문번호로 결제 웹훅 전송 이력을 조회한다 (attempt, status, error)."""
        rows = fx.deliveries.get(order_id, [])
        return _dump({"tool": "get_webhook_deliveries", "order_id": order_id, "deliveries": rows})

    @tool
    def list_recent_commits(since: str = "", service: str = "") -> str:
        """최근 커밋(배포·설정 변경) 목록. since 는 ISO8601 시각, 이후 커밋만."""
        rows = [c for c in fx.commits if (not since or c["at"] >= since) and (not service or c.get("service") == service)]
        rows = sorted(rows, key=lambda c: c["at"])
        return _dump({"tool": "list_recent_commits", "since": since, "results": rows})

    @tool
    def search_mail(query: str) -> str:
        """고객·운영 메일을 제목/본문 부분 문자열로 검색한다."""
        q = query.lower()
        hits = [m for m in fx.mails if q in json.dumps(m, ensure_ascii=False).lower()]
        return _dump({"tool": "search_mail", "query": query, "results": hits[:5]})

    @tool
    def lookup_runbook(symptom: str) -> str:
        """증상 키로 런북(대응 절차)을 찾는다. 예: webhook_504, deploy_rollback."""
        rb = fx.runbooks.get(symptom)
        return _dump({"tool": "lookup_runbook", "symptom": symptom, "runbook": rb})

    return [search_logs, get_webhook_deliveries, list_recent_commits, search_mail, lookup_runbook]
