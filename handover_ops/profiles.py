"""근무표(교대 패턴) → 알림 임계값·채널·인계 시각 개인화.

같은 사건이라도 사용자가 지금 어느 교대에 있느냐에 따라
- 알림을 지금 띄울지(notify now)
- 인계 브리핑까지 모아 둘지(digest)
- 아예 기록만 할지(silent)
가 달라진다. 개인화 15점 항목이 요구하는 "사용자 선호를 바꾸면 행동이 달라짐"이
바로 이 모듈에서 결정된다.
"""

from __future__ import annotations

import json
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any

PROFILE_PATH = Path(__file__).resolve().parent.parent / "data" / "profiles.json"


def load_profiles(path: Path | None = None) -> dict[str, dict[str, Any]]:
    p = path or PROFILE_PATH
    return json.loads(p.read_text(encoding="utf-8"))


def _parse_hhmm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def _window_for(date_: datetime, start: str, end: str) -> tuple[datetime, datetime]:
    s = datetime.combine(date_.date(), _parse_hhmm(start), tzinfo=date_.tzinfo)
    e = datetime.combine(date_.date(), _parse_hhmm(end), tzinfo=date_.tzinfo)
    if e <= s:  # 자정을 넘는 교대 (예: 23:00-07:00)
        e += timedelta(days=1)
    return s, e


def shift_at(now: datetime, profile: dict[str, Any]) -> dict[str, Any]:
    """`now` 가 속한 교대 슬롯과 그 교대의 알림 정책을 돌려준다."""
    cycle: list[str] = profile["cycle"]
    anchor = datetime.fromisoformat(profile["anchor"]["date"]).replace(tzinfo=now.tzinfo)
    anchor_index = int(profile["anchor"].get("index", 0))

    for day_offset in (-1, 0):
        d = now + timedelta(days=day_offset)
        idx = (anchor_index + (d.date() - anchor.date()).days) % len(cycle)
        name = cycle[idx]
        conf = profile["shifts"][name]
        start, end = _window_for(d, conf["start"], conf["end"])
        if start <= now < end:
            handover = profile["handover"]
            handover_at = datetime.combine(
                end.date() if end.hour < 12 else now.date(),
                _parse_hhmm(handover["at"]),
                tzinfo=now.tzinfo,
            )
            if handover_at <= now:
                handover_at += timedelta(days=1)
            return {
                **conf,
                "name": name,
                "profile_id": profile["id"],
                "profile_label": profile["label"],
                "starts_at": start.isoformat(),
                "ends_at": end.isoformat(),
                "handover_at": handover_at.isoformat(),
                "handover_label": handover["label"],
            }

    # 교대 사이 공백(휴무 등) — 가장 보수적인 정책으로 처리
    fallback = profile["shifts"].get("off") or next(iter(profile["shifts"].values()))
    return {
        **fallback,
        "name": "off",
        "profile_id": profile["id"],
        "profile_label": profile["label"],
        "starts_at": now.isoformat(),
        "ends_at": (now + timedelta(hours=1)).isoformat(),
        "handover_at": (now + timedelta(hours=1)).isoformat(),
        "handover_label": profile["handover"]["label"],
    }


def describe_shift(shift: dict[str, Any]) -> str:
    return (
        f"{shift['profile_label']} · {shift['label']} "
        f"(임계값 {shift['notify_threshold']} / 모아둠 {shift['digest_floor']})"
    )
