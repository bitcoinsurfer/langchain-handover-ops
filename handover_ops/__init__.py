"""인계하는 비서 (Handover Ops Agent).

교대근무하는 1인 사업자의 야간 운영을 이어받는 퍼스널 에이전트.
LangGraph 상태 머신: INGEST → TRIAGE → INVESTIGATE → DRAFT → GATE → ACT → RECORD
"""

__version__ = "0.1.0"

from handover_ops.graph import build_graph, run_scenario  # noqa: F401
