#!/usr/bin/env bash
# 3분 시연용 한 번에 돌리기: 8개 시나리오 실행 → 실행 기록 표
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m handover_ops.cli --all --reset
