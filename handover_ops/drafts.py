"""DRAFT 단계 — 바로 쓸 수 있는 결과물 1개를 만든다.

판단은 조사 결과(investigation)에서만 가져온다. 초안이 사실을 새로 만들지 않는다.
문구는 실제로 복사해 쓸 수 있는 형태(고객 회신 / 운영자 안내 / 확인 질문)로 만든다.
"""

from __future__ import annotations

from typing import Any


def _evidence_lines(investigation: dict[str, Any]) -> str:
    lines = []
    for c in investigation.get("claims", []):
        ev = ", ".join(c.get("evidence", []))
        lines.append(f"- {c['text']} (근거: {ev})")
    return "\n".join(lines) if lines else "- (근거 없음)"


def build_draft(
    event: dict[str, Any],
    incident: dict[str, Any],
    investigation: dict[str, Any],
    shift: dict[str, Any],
) -> dict[str, Any]:
    action = investigation.get("recommended_action", {}) or {}
    kind = action.get("kind", "internal_note")
    params = action.get("params", {}) or {}
    order_id = event.get("payload", {}).get("order_id", "")
    severity_note = investigation.get("root_cause", "")
    evid = _evidence_lines(investigation)

    if kind == "webhook_replay":
        body = (
            f"안녕하세요, 문의하신 주문 {order_id} 건 확인했습니다.\n\n"
            "결제는 정상 승인되었고, 구독 활성화 알림(웹훅)이 일시적으로 전달되지 않았습니다.\n"
            "해당 건만 다시 전송해 구독을 활성화하겠습니다. 완료되면 바로 다시 안내드리겠습니다.\n\n"
            "불편을 드려 죄송합니다.\n— 서프스트래티지 운영"
        )
        return {
            "draft_kind": "customer_reply",
            "title": f"고객 회신 초안 · 주문 {order_id}",
            "body": body,
            "risk": "external",
            "action_kind": kind,
            "basis": evid,
            "paired_command": f"POST /internal/webhooks/replay {{'order_id': '{order_id}'}}",
        }

    if kind == "rollback_deploy":
        body = (
            "■ 결제 API 전면 장애 대응 (운영자용)\n"
            f"판단: {severity_note}\n\n"
            "1) 롤백: payments-service → 이전 정상 버전\n"
            f"   commands: deploy rollback payments --to {params.get('to_sha', '<prev>')}\n"
            "2) health check 3회 (30초 간격) 후 에러율 확인\n"
            "3) 고객 공지 필요 여부 판단 (영향 10분 이상이면 공지)\n\n"
            f"근거:\n{evid}"
        )
        return {
            "draft_kind": "operator_notice",
            "title": "배포 롤백 · 운영자 안내문",
            "body": body,
            "risk": "external",
            "action_kind": kind,
            "basis": evid,
            "paired_command": f"deploy rollback {params.get('service', 'payments')} --to {params.get('to_sha', '')}",
        }

    if kind == "customer_reply":
        body = (
            f"안녕하세요, 주문 {order_id} 건 확인 중입니다.\n\n"
            "말씀하신 중복 결제 여부를 원장에서 확인하고 있습니다. 확인되는 즉시 처리 결과를 안내드리겠습니다.\n"
            "확인에 30분 정도 걸릴 수 있습니다.\n\n"
            "— 서프스트래티지 운영"
        )
        return {
            "draft_kind": "customer_reply",
            "title": f"고객 회신 초안 · 주문 {order_id}",
            "body": body,
            "risk": "external",
            "action_kind": kind,
            "basis": evid,
        }

    if kind == "correction_notice":
        body = (
            f"안녕하세요, 주문 {order_id} 건과 관련해 이전 안내를 정정드립니다.\n\n"
            "확인 결과 해당 주문은 고객님께서 직접 취소를 요청하신 건으로, 결제 오류가 아니었습니다.\n"
            "재결제나 추가 청구는 없으며, 취소 처리만 진행하겠습니다.\n"
            "잘못 안내드린 점 사과드립니다.\n\n"
            "— 서프스트래티지 운영"
        )
        return {
            "draft_kind": "correction_notice",
            "title": f"정정 안내 초안 · 주문 {order_id}",
            "body": body,
            "risk": "external",
            "action_kind": kind,
            "basis": evid,
        }

    if kind == "rerun_job":
        job = params.get("job", "")
        body = (
            f"■ 예약 작업 재실행 (운영자용)\n1) {job} 재실행\n   command: jobs run {job}\n"
            f"2) 결과 확인 후 실패 시 상세 로그 보관\n\n근거:\n{evid}"
        )
        return {
            "draft_kind": "operator_notice",
            "title": f"{job} 재실행 안내",
            "body": body,
            "risk": "external",
            "action_kind": kind,
            "basis": evid,
        }

    if kind == "request_log_detail":
        question = investigation.get("next_question") or "추가 자료를 확인해 주실 수 있나요?"
        return {
            "draft_kind": "question",
            "title": "확인 질문 (실행 보류)",
            "body": question,
            "risk": "internal",
            "action_kind": kind,
            "basis": evid,
        }

    body = f"■ 내부 메모\n{severity_note}\n\n근거:\n{evid}"
    return {
        "draft_kind": "internal_note",
        "title": "내부 메모",
        "body": body,
        "risk": "internal",
        "action_kind": kind,
        "basis": evid,
    }
