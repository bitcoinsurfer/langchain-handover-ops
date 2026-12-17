"""그래프 상태 정의.

한 사건(event)이 그래프를 한 바퀴 도는 동안 남는 모든 판단·근거·행동이
HandoverState 에 쌓인다. RECORD 단계에서 이 상태가 그대로 추적 기록이 된다.
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, Literal, TypedDict

ShiftName = Literal["day", "evening", "night", "off"]

RunStatus = Literal[
    "silent",        # 개입하지 않음 (중복·이미 해결·알림 억제)
    "merged",        # 기존 사건에 병합
    "held",          # 정보 부족으로 보류 + 질문
    "deferred",      # 임계값 미만 → 인계 브리핑으로 이월
    "awaiting",      # 승인 대기 (승인 카드 표시)
    "acted",         # 실제 실행 완료
    "rejected",      # 사용자가 거절 → 실행하지 않음
]


class Incident(TypedDict, total=False):
    """열린 운영 사건. store(var/state/incidents.json)에 남는다."""

    id: str
    dedup_key: str
    kind: str
    status: Literal["open", "resolved"]
    opened_at: str
    updated_at: str
    closed_at: str | None
    event_ids: list[str]
    occurrences: int
    notification_count: int
    last_notified_at: str | None
    drafts: list[dict[str, Any]]
    actions: list[dict[str, Any]]
    timeline: list[dict[str, Any]]


class HandoverState(TypedDict, total=False):
    # --- 입력 ---
    run_id: str
    scenario_id: str
    now: str                      # 시나리오 기준 시각 (ISO8601, +09:00)
    event: dict[str, Any]         # INGEST 로 들어온 사건 1건
    profile_id: str               # 근무표 id
    profile: dict[str, Any]       # 근무표 원문
    shift: dict[str, Any]         # now 시점의 교대 정보(임계값·채널·인계 시각)

    # --- 단계별 산출 ---
    incident: dict[str, Any]      # TRIAGE 가 찾거나 새로 만든 사건
    triage: dict[str, Any]        # {decision, reason, evidence}
    investigation: dict[str, Any] # Deep Agents 조사 결과
    validation: dict[str, Any]    # 근거 검증 (주장 ↔ 도구 호출 id)
    draft: dict[str, Any]         # 바로 쓸 수 있는 결과물 1개
    gate: dict[str, Any]          # 게이트 판정 (자동/승인/보류/이월/거절)
    approval: dict[str, Any]      # 사용자 응답
    action: dict[str, Any]        # 실행 결과
    notification: dict[str, Any]  # 알림 계획 (now/digest/silent)
    record: dict[str, Any]        # 최종 기록 요약

    # --- 추적 ---
    trace: Annotated[list[dict[str, Any]], operator.add]
    status: RunStatus
