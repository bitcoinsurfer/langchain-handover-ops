"""INVESTIGATE 단계 — Deep Agents 조사 하위 에이전트.

Deep Agents 가 맡는 한 단계:
  이벤트 1건을 받아, 읽기 도구로 원문(로그·delivery 이력·커밋·메일·런북)을
  직접 확인하고, "무엇을 근거로 그렇게 판단했는지" 도구 호출 id 와 함께 돌려준다.

모델은 교체 가능하다.
  - 기본값(환경변수 없음): OfflinePlannerModel — API 키 없이 결정론적으로 재현
  - HANDOVER_MODEL=openai:gpt-5.1 / anthropic:claude-... : 실제 모델로 같은 프롬프트·도구 실행
"""

from __future__ import annotations

import json
import os
from typing import Any

from deepagents import create_deep_agent
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from handover_ops.models.offline_planner import OfflinePlannerModel
from handover_ops.tools.read_tools import Fixtures, build_read_tools

SYSTEM_PROMPT = """당신은 1인 사업자의 운영 사건을 조사하는 하위 에이전트다.

규칙:
1. 추측하지 말고 읽기 도구로 원문을 확인한다. 로그 → 이력 → 최근 변경 → 런북 순서가 기본이다.
2. 모든 주장(claim)에는 근거가 된 도구 호출 id 를 붙인다. 근거가 없으면 주장하지 않는다.
3. 정보가 부족하면 confidence 를 낮추고 missing_info 에 무엇이 없는지 적는다.
   부족한 채로 결론을 만들지 않는다.
4. 마지막 답변은 아래 JSON 하나만 낸다. (설명 문장 금지)
{"root_cause": str, "confidence": 0.0~1.0, "claims": [{"text": str, "evidence": [call_id]}],
 "missing_info": [str], "next_question": str, "recommended_action": {"kind": str, "params": {}}}
"""


def resolve_model() -> Any:
    """환경변수로 모델을 고른다. 기본은 오프라인 결정론 모델(무과금)."""
    spec = os.environ.get("HANDOVER_MODEL", "").strip()
    if spec in ("", "offline", "scripted", "none"):
        return OfflinePlannerModel()
    from langchain.chat_models import init_chat_model  # 실제 모델을 쓸 때만 로드

    return init_chat_model(spec)


def build_investigator(model: Any = None, fixtures: Fixtures | None = None):
    return create_deep_agent(
        model=model or resolve_model(),
        tools=build_read_tools(fixtures),
        system_prompt=SYSTEM_PROMPT,
        name="handover-investigator",
    )


def investigate(event: dict[str, Any], incident: dict[str, Any], shift: dict[str, Any],
                model: Any = None, fixtures: Fixtures | None = None) -> dict[str, Any]:
    """Deep Agents 를 한 번 돌려 조사 결과와 근거 목록을 만든다."""
    agent = build_investigator(model=model, fixtures=fixtures)
    task = {
        "event": event,
        "incident": {
            "id": incident.get("id"),
            "dedup_key": incident.get("dedup_key"),
            "status": incident.get("status"),
            "occurrences": incident.get("occurrences"),
            "timeline": incident.get("timeline", [])[-5:],
        },
        "shift": {"name": shift.get("name"), "label": shift.get("label")},
    }
    result = agent.invoke({"messages": [HumanMessage(content=json.dumps(task, ensure_ascii=False))]})
    messages = result["messages"]

    # 도구 호출 id ↔ (도구 이름, 인자) 매핑
    call_args: dict[str, dict[str, Any]] = {}
    for m in messages:
        if isinstance(m, AIMessage):
            for tc in m.tool_calls or []:
                call_args[tc["id"]] = {"tool": tc["name"], "args": tc.get("args", {})}

    evidence: list[dict[str, Any]] = []
    for m in messages:
        if isinstance(m, ToolMessage):
            meta = call_args.get(m.tool_call_id, {"tool": m.name, "args": {}})
            evidence.append(
                {
                    "call_id": m.tool_call_id,
                    "tool": meta["tool"],
                    "args": meta["args"],
                    "result_excerpt": str(m.content)[:400],
                }
            )

    final = next(
        (m for m in reversed(messages) if isinstance(m, AIMessage) and m.content and not m.tool_calls),
        None,
    )
    analysis: dict[str, Any] = {}
    if final is not None:
        try:
            analysis = json.loads(final.content if isinstance(final.content, str) else str(final.content))
        except json.JSONDecodeError:
            analysis = {"root_cause": str(final.content)[:400], "confidence": 0.0, "claims": [], "missing_info": ["parse_error"]}

    analysis.setdefault("confidence", 0.0)
    analysis.setdefault("claims", [])
    analysis.setdefault("missing_info", [])
    analysis.setdefault("recommended_action", {"kind": "request_log_detail", "params": {}})
    analysis["evidence"] = evidence
    analysis["tool_calls"] = [e["call_id"] for e in evidence]
    analysis["model"] = os.environ.get("HANDOVER_MODEL") or "offline-planner"
    return analysis
