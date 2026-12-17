"""시험 시나리오 8건 — 제출 요건 "핵심 실행 기록 5건 이상"을 8건으로 채운다.

모든 사건은 비식별 모의 데이터다. 주문번호·고객 주소는 example.com / 가명이다.
"""

from __future__ import annotations

import copy
from typing import Any


def _event(
    eid: str,
    kind: str,
    source: str,
    at: str,
    dedup: str,
    payload: dict[str, Any],
    severity: dict[str, Any],
    note: str = "",
) -> dict[str, Any]:
    return {
        "id": eid,
        "kind": kind,
        "source": source,
        "received_at": at,
        "dedup_key": dedup,
        "payload": payload,
        "severity_inputs": severity,
        "note": note,
    }


# 1) 신규 결제 웹훅 누락 — 조사 후 승인 카드 → 승인 → 실행
S01 = {
    "id": "s01",
    "title": "신규 장애 · 원인 조사 후 승인 1탭으로 실행",
    "profile_id": "shift_3_2",
    "events": [
        {
            "now": "2026-12-17T14:20:00+09:00",
            "event": _event(
                "e01",
                "payment_webhook_gap",
                "payments-webhook",
                "2026-12-17T14:20:00+09:00",
                "webhook:MS-2412-0041",
                {
                    "order_id": "MS-2412-0041",
                    "event": "payment.succeeded",
                    "missing_deliveries": 1,
                    "customer_waiting": True,
                },
                {"customers_affected": 1, "revenue_at_risk_krw": 39000, "error_scope": "single_order", "duration_min": 18},
                "구독 활성화 웹훅 미전달, 고객이 14:12 문의",
            ),
            "user": {"approval": {"decision": "approve", "note": "재전송하고 회신 보내"}},
        }
    ],
}

# 2) 같은 장애 반복 — 병합하고 알림 없음
S02 = {
    "id": "s02",
    "title": "동일 장애 반복 · 중복 알림 없이 기존 사건에 병합",
    "profile_id": "shift_3_2",
    "setup": {
        "incidents": [
            {
                "id": "INC-0005",
                "dedup_key": "webhook:MS-2412-0041",
                "kind": "payment_webhook_gap",
                "status": "open",
                "opened_at": "2026-12-17T14:20:00+09:00",
                "updated_at": "2026-12-17T14:20:00+09:00",
                "closed_at": None,
                "event_ids": ["e01"],
                "occurrences": 1,
                "notification_count": 1,
                "last_notified_at": "2026-12-17T14:20:00+09:00",
                "drafts": [{"at": "2026-12-17T14:21:00+09:00", "title": "고객 회신 초안", "kind": "customer_reply", "status": "executed"}],
                "actions": [{"at": "2026-12-17T14:21:00+09:00", "kind": "webhook_replay"}],
                "timeline": [{"at": "2026-12-17T14:21:00+09:00", "type": "action", "detail": "웹훅 재전송 요청"}],
            }
        ],
        "notifications": [
            {"at": "2026-12-17T14:20:00+09:00", "dedup_key": "webhook:MS-2412-0041", "incident": "INC-0005", "plan": "now"}
        ],
    },
    "events": [
        {
            "now": "2026-12-17T14:55:00+09:00",
            "event": _event(
                "e02",
                "payment_webhook_gap",
                "payments-webhook",
                "2026-12-17T14:55:00+09:00",
                "webhook:MS-2412-0041",
                {"order_id": "MS-2412-0041", "event": "payment.succeeded", "missing_deliveries": 1, "customer_waiting": True},
                {"customers_affected": 1, "revenue_at_risk_krw": 39000, "error_scope": "single_order", "duration_min": 35},
                "35분 뒤 같은 알림 재수신 — 이미 열린 사건",
            ),
        }
    ],
}

# 3) 이미 해결된 장애 — 아무것도 하지 않음
S03 = {
    "id": "s03",
    "title": "이미 해결된 장애 · 침묵",
    "profile_id": "shift_3_2",
    "setup": {
        "incidents": [
            {
                "id": "INC-0009",
                "dedup_key": "deploy:web:4be71d2",
                "kind": "deploy_failure",
                "status": "resolved",
                "opened_at": "2026-12-18T09:38:00+09:00",
                "updated_at": "2026-12-18T09:45:00+09:00",
                "closed_at": "2026-12-18T09:45:00+09:00",
                "event_ids": ["e00"],
                "occurrences": 1,
                "notification_count": 1,
                "last_notified_at": "2026-12-18T09:38:00+09:00",
                "drafts": [],
                "actions": [{"at": "2026-12-18T09:42:00+09:00", "kind": "rollback_deploy"}],
                "timeline": [{"at": "2026-12-18T09:45:00+09:00", "type": "resolved", "detail": "핫픽스 배포로 해결"}],
            }
        ],
        "notifications": [
            {"at": "2026-12-18T09:38:00+09:00", "dedup_key": "deploy:web:4be71d2", "incident": "INC-0009", "plan": "now"}
        ],
    },
    "events": [
        {
            "now": "2026-12-18T10:10:00+09:00",
            "event": _event(
                "e03",
                "deploy_failure",
                "deploy-watcher",
                "2026-12-18T10:10:00+09:00",
                "deploy:web:4be71d2",
                {"commit": "4be71d2", "service": "web", "scope": "signup"},
                {"customers_affected": 0, "revenue_at_risk_krw": 0, "error_scope": "internal", "duration_min": 0},
                "모니터링이 09:45 해결된 사건을 다시 감지",
            ),
        }
    ],
}

# 4) 사용자가 조치를 거절 — 실행하지 않고 거절 기록
S04 = {
    "id": "s04",
    "title": "사용자 거절 · 실행 취소 없이 거절 기록",
    "profile_id": "shift_3_2",
    "events": [
        {
            "now": "2026-12-18T11:30:00+09:00",
            "event": _event(
                "e04",
                "customer_inquiry",
                "mail",
                "2026-12-18T11:30:00+09:00",
                "inquiry:MS-2412-0067",
                {"order_id": "MS-2412-0067", "channel": "email", "customer_waiting": True},
                {"customers_affected": 1, "revenue_at_risk_krw": 58000, "error_scope": "single_order", "duration_min": 5},
                "중복 결제 문의 메일",
            ),
            "user": {"approval": {"decision": "reject", "note": "환불은 내가 원장 보고 직접 판단할게"}},
        }
    ],
}

# 5) 정보 부족 — 임의 판단 없이 보류 + 질문
S05 = {
    "id": "s05",
    "title": "정보 부족 · 보류 + 질문 (임의 판단 금지)",
    "profile_id": "shift_3_2",
    "events": [
        {
            "now": "2026-12-19T20:10:00+09:00",
            "event": _event(
                "e05",
                "scheduled_job_failure",
                "scheduler",
                "2026-12-19T20:10:00+09:00",
                "job:daily_report_export:2026-12-19",
                {"job": "daily_report_export", "run_at": "2026-12-19T20:00:00+09:00"},
                {"customers_affected": 0, "revenue_at_risk_krw": 0, "error_scope": "internal", "duration_min": 10},
                "로그 로테이션으로 실패 상세 유실",
            ),
        }
    ],
}

# 6) 잘못된 정보가 정정됨 — 이전 판단·초안 갱신 (2단계)
S06 = {
    "id": "s06",
    "title": "정정 · 이전 판단과 초안을 갱신",
    "profile_id": "shift_3_2",
    "events": [
        {
            "now": "2026-12-19T16:40:00+09:00",
            "event": _event(
                "e06a",
                "payment_webhook_gap",
                "payments-webhook",
                "2026-12-19T16:40:00+09:00",
                "webhook:MS-2412-0072",
                {"order_id": "MS-2412-0072", "event": "payment.succeeded", "missing_deliveries": 1, "customer_waiting": True},
                {"customers_affected": 4, "revenue_at_risk_krw": 240000, "error_scope": "partial", "duration_min": 40},
                "여러 건 웹훅 실패 — 첫 판단: 결제는 됐고 구독 활성화만 누락",
            ),
            "user": {"approval": {"decision": "approve", "note": "재전송하고 안내 보내"}},
        },
        {
            "now": "2026-12-19T21:00:00+09:00",
            "event": {
                **_event(
                    "e06b",
                    "correction",
                    "cs-note",
                    "2026-12-19T21:00:00+09:00",
                    "correction:MS-2412-0072",
                    {"order_id": "MS-2412-0072", "customer_waiting": True},
                    {"customers_affected": 1, "revenue_at_risk_krw": 29000, "error_scope": "single_order", "duration_min": 0},
                    "CS 확인: 고객이 직접 취소 요청한 주문이었음",
                ),
                "corrects_incident": "$last",
            },
            "user": {"approval": {"decision": "approve", "note": "정정 안내 보내"}},
        },
    ],
}

# 7) 야간 교대 중 — 임계값 상향, 급하지 않은 건 인계 브리핑으로 이월
S07 = {
    "id": "s07",
    "title": "야간 교대 · 임계값 상향으로 인계 브리핑 이월",
    "profile_id": "shift_3_2",
    "events": [
        {
            "now": "2026-12-13T23:40:00+09:00",
            "event": _event(
                "e07",
                "payment_webhook_gap",
                "payments-webhook",
                "2026-12-13T23:40:00+09:00",
                "webhook:MS-2412-0031",
                {"order_id": "MS-2412-0031", "event": "payment.succeeded", "missing_deliveries": 1, "customer_waiting": True},
                {"customers_affected": 2, "revenue_at_risk_krw": 60000, "error_scope": "single_order", "duration_min": 22},
                "야간 근무 중 — 같은 사건을 낮에 받으면 바로 알림",
            ),
        }
    ],
}

# 8) 야간에 새 긴급 문제 — 즉시 알림(전화) + 승인 카드
S08 = {
    "id": "s08",
    "title": "야간 긴급 장애 · 즉시 알림(전화) + 승인",
    "profile_id": "shift_3_2",
    "events": [
        {
            "now": "2026-12-14T03:40:00+09:00",
            "event": _event(
                "e08",
                "deploy_failure",
                "gateway-alert",
                "2026-12-14T03:40:00+09:00",
                "deploy:payments:v2.15.0",
                {"service": "payments", "commit": "a71d0f2", "scope": "all_orders"},
                {"customers_affected": 120, "revenue_at_risk_krw": 1200000, "error_scope": "all_orders", "duration_min": 25},
                "결제 API 전면 503",
            ),
            "user": {"approval": {"decision": "approve", "note": "롤백 바로 해"}},
        }
    ],
}

SCENARIOS: list[dict[str, Any]] = [S01, S02, S03, S04, S05, S06, S07, S08]


def get(scenario_id: str) -> dict[str, Any]:
    for s in SCENARIOS:
        if s["id"] == scenario_id:
            return copy.deepcopy(s)
    raise KeyError(scenario_id)


def night_event_under_day_shift(scenario_id: str = "s07") -> dict[str, Any]:
    """개인화 비교용: s07 사건을 '같은 사람이 낮 교대일 때' 받은 경우."""
    s = get(scenario_id)
    phase = copy.deepcopy(s["events"][0])
    phase["now"] = "2026-12-17T14:20:00+09:00"
    phase["event"]["received_at"] = phase["now"]
    return {"id": "s07-day", "title": "개인화 비교 · 같은 사건, 낮 교대", "profile_id": "shift_3_2", "events": [phase]}


def with_setup(scenario: dict[str, Any]) -> dict[str, Any]:
    """시나리오 사본 (호출마다 상태가 섞이지 않게)."""
    return copy.deepcopy(scenario)


__all__ = ["SCENARIOS", "get", "night_event_under_day_shift"]
