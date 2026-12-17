"""사건 보관소(store).

실서비스에서는 DB/이슈 트래커가 할 일을 파일로 대신한다.
- var/state/incidents.json : 열린/해결된 사건 목록 (중복·해결 판정의 근거)
- var/state/notifications.jsonl : 실제로 띄운 알림 기록 (알림 억제·빈도 판정)
- var/outbox/*.json : 실행(발송·재전송·배포)을 흉내 낸 결과물. 바깥으로 나가지 않는다.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any


class Store:
    def __init__(self, root: str | Path | None = None) -> None:
        self.root = Path(root or os.environ.get("HANDOVER_STATE_DIR", "var"))
        self.state_dir = self.root / "state"
        self.outbox_dir = self.root / "outbox"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.outbox_dir.mkdir(parents=True, exist_ok=True)
        self._incidents_path = self.state_dir / "incidents.json"
        self._notifications_path = self.state_dir / "notifications.jsonl"

    # --- 사건 ---
    def incidents(self) -> list[dict[str, Any]]:
        if not self._incidents_path.exists():
            return []
        return json.loads(self._incidents_path.read_text(encoding="utf-8"))

    def _save(self, incidents: list[dict[str, Any]]) -> None:
        self._incidents_path.write_text(
            json.dumps(incidents, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def find_by_key(self, dedup_key: str) -> dict[str, Any] | None:
        for inc in self.incidents():
            if inc.get("dedup_key") == dedup_key and inc.get("status") == "open":
                return inc
        return None

    def last_closed_by_key(self, dedup_key: str) -> dict[str, Any] | None:
        closed = [i for i in self.incidents() if i.get("dedup_key") == dedup_key and i.get("status") == "resolved"]
        if not closed:
            return None
        return sorted(closed, key=lambda i: i.get("closed_at") or "")[-1]

    def get(self, incident_id: str) -> dict[str, Any] | None:
        for inc in self.incidents():
            if inc["id"] == incident_id:
                return inc
        return None

    def upsert(self, incident: dict[str, Any]) -> dict[str, Any]:
        items = self.incidents()
        for i, inc in enumerate(items):
            if inc["id"] == incident["id"]:
                items[i] = incident
                break
        else:
            items.append(incident)
        self._save(items)
        return incident

    def next_incident_id(self) -> str:
        items = self.incidents()
        n = 0
        for inc in items:
            try:
                n = max(n, int(str(inc["id"]).split("-")[-1]))
            except (KeyError, ValueError):
                continue
        return f"INC-{n + 1:04d}"

    def new_incident(self, event: dict[str, Any], now: str) -> dict[str, Any]:
        inc = {
            "id": self.next_incident_id(),
            "dedup_key": event["dedup_key"],
            "kind": event["kind"],
            "status": "open",
            "opened_at": now,
            "updated_at": now,
            "closed_at": None,
            "event_ids": [event.get("id", "")],
            "occurrences": 1,
            "notification_count": 0,
            "last_notified_at": None,
            "drafts": [],
            "actions": [],
            "timeline": [
                {"at": now, "type": "opened", "detail": f"{event['kind']} 사건으로 열림 (이벤트 {event.get('id')})"}
            ],
        }
        return self.upsert(inc)

    def touch(self, incident: dict[str, Any], at: str, entry: dict[str, Any]) -> dict[str, Any]:
        incident["updated_at"] = at
        incident.setdefault("timeline", []).append({"at": at, **entry})
        return self.upsert(incident)

    # --- 알림 ---
    def notifications(self) -> list[dict[str, Any]]:
        if not self._notifications_path.exists():
            return []
        rows = []
        for line in self._notifications_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                rows.append(json.loads(line))
        return rows

    def last_notified_at(self, dedup_key: str) -> str | None:
        rows = [r for r in self.notifications() if r.get("dedup_key") == dedup_key]
        return max((r["at"] for r in rows), default=None)

    def add_notification(self, record: dict[str, Any]) -> None:
        with self._notifications_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def notified_within(self, dedup_key: str, now: datetime, minutes: int) -> bool:
        last = self.last_notified_at(dedup_key)
        if not last:
            return False
        return now - datetime.fromisoformat(last) < timedelta(minutes=minutes)

    # --- 실행(모의) ---
    def write_outbox(self, name: str, payload: dict[str, Any]) -> str:
        path = self.outbox_dir / name
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return str(path)

    def reset(self) -> None:
        for p in (self._incidents_path, self._notifications_path):
            if p.exists():
                p.unlink()
        for f in self.outbox_dir.glob("*.json"):
            f.unlink()
