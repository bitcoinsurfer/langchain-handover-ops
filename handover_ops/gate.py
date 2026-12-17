"""GATE 단계 — 심각도 산정과 개인화된 개입 판단.

여기가 이 작품의 핵심이다. "무엇이든 다 알려 주는 비서"가 아니라
- 지금 알려야 하는가 (교대·임계값)
- 사람 손을 거쳐야 하는가 (바깥에 영향을 주는 행동인가)
- 판단할 근거가 충분한가 (근거 없는 자신감 금지)
를 코드로 고정한다. 판단 결과와 그 이유는 전부 기록에 남는다.
"""

from __future__ import annotations

import math
from typing import Any

BASE_SEVERITY = {
    "payment_webhook_gap": 30,
    "deploy_failure": 40,
    "scheduled_job_failure": 30,
    "customer_inquiry": 18,
    "correction": 45,
}

SCOPE_POINTS = {"single_order": 0, "partial": 8, "all_orders": 18, "internal": 0}

# 바깥(고객·결제·배포)에 영향을 주는 행동은 반드시 승인 후 실행
EXTERNAL_ACTIONS = {"webhook_replay", "rollback_deploy", "customer_reply", "correction_notice", "rerun_job"}
INTERNAL_ACTIONS = {"internal_note", "request_log_detail"}


def compute_severity(event: dict[str, Any], incident: dict[str, Any]) -> tuple[int, dict[str, int]]:
    """0~100 심각도. 계산 근거를 함께 돌려주어 기록에 남긴다."""
    kind = event["kind"]
    inp = event.get("severity_inputs", {}) or {}
    parts: dict[str, int] = {"base": BASE_SEVERITY.get(kind, 20)}

    customers = int(inp.get("customers_affected", 0) or 0)
    parts["customers"] = int(min(25, 5 * math.log2(1 + customers))) if customers else 0

    krw = int(inp.get("revenue_at_risk_krw", 0) or 0)
    parts["revenue"] = int(min(15, 5 * math.log2(1 + krw / 20000))) if krw else 0

    parts["scope"] = SCOPE_POINTS.get(str(inp.get("error_scope", "single_order")), 0)
    parts["duration"] = int(min(10, float(inp.get("duration_min", 0) or 0) / 10))

    occurrences = int(incident.get("occurrences", 1) or 1)
    parts["recurrence"] = int(min(10, 3 * max(0, occurrences - 1)))

    # 고객이 기다리는 건은 같은 심각도라도 더 급하다
    if (event.get("payload", {}) or {}).get("customer_waiting"):
        parts["customer_waiting"] = 10

    # 이미 나간 안내를 정정해야 하는 경우: 신뢰 손상 위험을 가중
    if kind == "correction" and incident.get("actions"):
        parts["correction_prior_action"] = 20

    score = max(0, min(100, sum(parts.values())))
    return score, parts


def decide(
    severity: int,
    shift: dict[str, Any],
    action_kind: str,
    validation: dict[str, Any],
) -> dict[str, Any]:
    """게이트 판정 + 알림 계획."""
    threshold = int(shift["notify_threshold"])
    floor = int(shift["digest_floor"])
    base = {
        "severity": severity,
        "threshold": threshold,
        "digest_floor": floor,
        "shift": shift["name"],
        "shift_label": shift["label"],
        "external_action": action_kind in EXTERNAL_ACTIONS,
    }

    # 1) 근거가 부족하면 아무것도 실행하지 않고 질문 1개로 보류
    if validation.get("needs_info"):
        return {
            **base,
            "decision": "hold",
            "reason": "근거 부족: " + "; ".join(validation.get("reasons", [])),
            "notification": {"plan": "now", "channel": _channel(severity, shift)},
        }

    # 2) 지금 알릴 일인가 (교대 임계값)
    if severity < floor:
        return {
            **base,
            "decision": "silent",
            "reason": f"심각도 {severity} < 모아둠 기준 {floor} — 기록만 남김",
            "notification": {"plan": "silent", "channel": None},
        }
    if severity < threshold:
        return {
            **base,
            "decision": "defer",
            "reason": f"심각도 {severity} < {shift['label']} 임계값 {threshold} — {shift['handover_label']}까지 이월",
            "notification": {
                "plan": "digest",
                "channel": shift["channels"][0],
                "deliver_at": shift["handover_at"],
            },
        }

    # 3) 지금 알린다 — 바깥에 영향을 주는 행동은 승인 카드
    notification = {"plan": "now", "channel": _channel(severity, shift)}
    if action_kind in EXTERNAL_ACTIONS:
        return {
            **base,
            "decision": "approval",
            "reason": f"심각도 {severity} ≥ 임계값 {threshold} · 외부 영향 행동({action_kind}) → 승인 필요",
            "notification": notification,
        }
    return {
        **base,
        "decision": "auto",
        "reason": f"심각도 {severity} ≥ 임계값 {threshold} · 되돌릴 수 있는 내부 행동 → 자동 실행",
        "notification": notification,
    }


def _channel(severity: int, shift: dict[str, Any]) -> str:
    if severity >= int(shift.get("urgent_threshold", 100)):
        return shift.get("urgent_channel", "phone_call")
    return shift["channels"][0]
