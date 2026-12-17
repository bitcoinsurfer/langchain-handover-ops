# 실행 기록 8건 (자동 생성)

`python -m handover_ops.cli --all` 로 재현한 결과를 `scripts/make_records_doc.py` 가 정리한 문서다.
설명서 7쪽(실행 기록 요약)에 그대로 붙일 수 있다.

| run | 사건 종류 | 교대 | 심각도/임계값 | 판정 | 알림 | 상태 |
|---|---|---|---|---|---|---|
| s01-e01 | payment_webhook_gap | day | 53/40 | approval | now | **acted** |
| s02-e02 | payment_webhook_gap | - | -/- | duplicate | - | **merged** |
| s03-e03 | deploy_failure | - | -/- | already_resolved | - | **silent** |
| s04-e04 | customer_inquiry | day | 42/40 | approval | now | **rejected** |
| s05-e05 | scheduled_job_failure | evening | 31/60 | hold | now | **held** |
| s06-e06a | payment_webhook_gap | evening | 78/60 | approval | now | **acted** |
| s06-e06b | correction | evening | 86/60 | approval | now | **acted** |
| s07-e07 | payment_webhook_gap | night | 59/70 | defer | digest | **deferred** |
| s08-e08 | deploy_failure | night | 100/70 | approval | now | **acted** |

---

### s01-e01 — acted

- **입력**: `payment_webhook_gap` / `webhook:MS-2412-0041` (2026-12-17T14:20:00+09:00)
- **TRIAGE**: new — 같은 건 없음 → INC-0001 신규 등록
- **조사 결론**: 게이트웨이 504 타임아웃으로 웹훅 전송 2회 실패 후 재시도 소진 — 결제는 승인, 구독 활성화 웹훅만 미전달 (confidence 0.86)
- **도구 호출**: `call-001`, `call-002`, `call-003`, `call-004`
- **근거**: 웹훅 전송이 504로 두 번 실패하고 재시도가 소진됨 [call-002, call-001] / 실패 직전 payments 배포에서 재시도 횟수가 5→2회로 줄어든 커밋이 있음 [call-003]
- **결과물** (customer_reply): 안녕하세요, 문의하신 주문 MS-2412-0041 건 확인했습니다. 결제는 정상 승인되었고, 구독 활성화 알림(웹훅)이 일시적으로 전달되지 않았습니다. 해당 건만 다시 전송해 구독을 활성화하겠습니다. 완료되면 바로 다시 안내드리겠습니다. 불편을 드려 죄송합니다. — 서프스트래티지 운영…
- **GATE**: approval — 심각도 53 ≥ 임계값 40 · 외부 영향 행동(webhook_replay) → 승인 필요
- **알림**: {'plan': 'now', 'channel': 'app_push'}
- **실행**: True · webhook_replay · 승인자 user
- **사용자 응답**: approve (재전송하고 회신 보내)
- **기록 파일**: `runs/s01-e01.json`

### s02-e02 — merged

- **입력**: `payment_webhook_gap` / `webhook:MS-2412-0041` (2026-12-17T14:55:00+09:00)
- **TRIAGE**: duplicate — INC-0005 가 이미 열려 있음 — 병합하고 알림 없음
- **기록 파일**: `runs/s02-e02.json`

### s03-e03 — silent

- **입력**: `deploy_failure` / `deploy:web:4be71d2` (2026-12-18T10:10:00+09:00)
- **TRIAGE**: already_resolved — INC-0009 는 0.4시간 전 해결됨 · 새 근거 없음 → 개입하지 않음
- **기록 파일**: `runs/s03-e03.json`

### s04-e04 — rejected

- **입력**: `customer_inquiry` / `inquiry:MS-2412-0067` (2026-12-18T11:30:00+09:00)
- **TRIAGE**: new — 같은 건 없음 → INC-0001 신규 등록
- **조사 결론**: ledger 응답 유실로 승인 여부가 불확실 — 중복 결제 여부는 원장 확인이 필요 (confidence 0.72)
- **도구 호출**: `call-001`, `call-002`, `call-003`, `call-004`
- **근거**: 고객이 중복 결제를 문의함 [call-001] / 결제 시도가 ledger write timeout(500)으로 응답 유실됨 [call-003, call-002]
- **결과물** (customer_reply): 안녕하세요, 주문 MS-2412-0067 건 확인 중입니다. 말씀하신 중복 결제 여부를 원장에서 확인하고 있습니다. 확인되는 즉시 처리 결과를 안내드리겠습니다. 확인에 30분 정도 걸릴 수 있습니다. — 서프스트래티지 운영…
- **GATE**: approval — 심각도 42 ≥ 임계값 40 · 외부 영향 행동(customer_reply) → 승인 필요
- **알림**: {'plan': 'now', 'channel': 'app_push'}
- **사용자 응답**: reject (환불은 내가 원장 보고 직접 판단할게)
- **기록 파일**: `runs/s04-e04.json`

### s05-e05 — held

- **입력**: `scheduled_job_failure` / `job:daily_report_export:2026-12-19` (2026-12-19T20:10:00+09:00)
- **TRIAGE**: new — 같은 건 없음 → INC-0001 신규 등록
- **조사 결론**: 원인 미확인 — 로그 로테이션으로 작업 실패 상세가 유실됨 (confidence 0.3)
- **도구 호출**: `call-001`, `call-002`
- **근거**: 실패 로그가 잘려(TRUNCATED) 상세를 볼 수 없음 [call-001]
- **결과물** (question): daily_report_export 실패 상세를 archived 로그에서 열어 확인할까요?…
- **GATE**: hold — 근거 부족: 빠진 정보: job_error_detail; confidence 0.3 < 0.6
- **알림**: {'plan': 'now', 'channel': 'app_push'}
- **기록 파일**: `runs/s05-e05.json`

### s06-e06a — acted

- **입력**: `payment_webhook_gap` / `webhook:MS-2412-0072` (2026-12-19T16:40:00+09:00)
- **TRIAGE**: new — 같은 건 없음 → INC-0001 신규 등록
- **조사 결론**: 게이트웨이 504 타임아웃으로 웹훅 전송 2회 실패 후 재시도 소진 — 결제는 승인, 구독 활성화 웹훅만 미전달 (confidence 0.86)
- **도구 호출**: `call-001`, `call-002`, `call-003`, `call-004`
- **근거**: 웹훅 전송이 504로 두 번 실패하고 재시도가 소진됨 [call-002, call-001] / 실패 직전 payments 배포에서 재시도 횟수가 5→2회로 줄어든 커밋이 있음 [call-003]
- **결과물** (customer_reply): 안녕하세요, 문의하신 주문 MS-2412-0072 건 확인했습니다. 결제는 정상 승인되었고, 구독 활성화 알림(웹훅)이 일시적으로 전달되지 않았습니다. 해당 건만 다시 전송해 구독을 활성화하겠습니다. 완료되면 바로 다시 안내드리겠습니다. 불편을 드려 죄송합니다. — 서프스트래티지 운영…
- **GATE**: approval — 심각도 78 ≥ 임계값 60 · 외부 영향 행동(webhook_replay) → 승인 필요
- **알림**: {'plan': 'now', 'channel': 'app_push'}
- **실행**: True · webhook_replay · 승인자 user
- **사용자 응답**: approve (재전송하고 안내 보내)
- **기록 파일**: `runs/s06-e06a.json`

### s06-e06b — acted

- **입력**: `correction` / `correction:MS-2412-0072` (2026-12-19T21:00:00+09:00)
- **TRIAGE**: correction — INC-0001 에 대한 정정 — 열린 사건을 다시 조사
- **조사 결론**: 정정: 해당 주문은 고객이 직접 취소 요청한 건 — 결제 실패가 아니므로 이전 판단(결제 실패 안내)이 틀렸다 (confidence 0.88)
- **도구 호출**: `call-001`, `call-002`, `call-003`
- **근거**: 고객 취소 요청 메일이 확인됨 [call-001] / 주문은 취소 처리 대상이며 재전송 대상이 아님 [call-002, call-001]
- **결과물** (correction_notice): 안녕하세요, 주문 MS-2412-0072 건과 관련해 이전 안내를 정정드립니다. 확인 결과 해당 주문은 고객님께서 직접 취소를 요청하신 건으로, 결제 오류가 아니었습니다. 재결제나 추가 청구는 없으며, 취소 처리만 진행하겠습니다. 잘못 안내드린 점 사과드립니다. — 서프스트래티지 운영…
- **GATE**: approval — 심각도 86 ≥ 임계값 60 · 외부 영향 행동(correction_notice) → 승인 필요
- **알림**: {'plan': 'now', 'channel': 'phone_call'}
- **실행**: True · correction_notice · 승인자 user
- **사용자 응답**: approve (정정 안내 보내)
- **기록 파일**: `runs/s06-e06b.json`

### s07-e07 — deferred

- **입력**: `payment_webhook_gap` / `webhook:MS-2412-0031` (2026-12-13T23:40:00+09:00)
- **TRIAGE**: new — 같은 건 없음 → INC-0001 신규 등록
- **조사 결론**: 게이트웨이 504 타임아웃으로 웹훅 전송 2회 실패 후 재시도 소진 — 결제는 승인, 구독 활성화 웹훅만 미전달 (confidence 0.86)
- **도구 호출**: `call-001`, `call-002`, `call-003`, `call-004`
- **근거**: 웹훅 전송이 504로 두 번 실패하고 재시도가 소진됨 [call-002, call-001] / 실패 직전 payments 배포에서 재시도 횟수가 5→2회로 줄어든 커밋이 있음 [call-003]
- **결과물** (customer_reply): 안녕하세요, 문의하신 주문 MS-2412-0031 건 확인했습니다. 결제는 정상 승인되었고, 구독 활성화 알림(웹훅)이 일시적으로 전달되지 않았습니다. 해당 건만 다시 전송해 구독을 활성화하겠습니다. 완료되면 바로 다시 안내드리겠습니다. 불편을 드려 죄송합니다. — 서프스트래티지 운영…
- **GATE**: defer — 심각도 59 < 야간 근무 (23:00-07:00) 임계값 70 — 야간→주간 인계 브리핑까지 이월
- **알림**: {'plan': 'digest', 'channel': 'app_push', 'deliver_at': '2026-12-14T07:00:00+09:00'}
- **기록 파일**: `runs/s07-e07.json`

### s08-e08 — acted

- **입력**: `deploy_failure` / `deploy:payments:v2.15.0` (2026-12-14T03:40:00+09:00)
- **TRIAGE**: new — 같은 건 없음 → INC-0001 신규 등록
- **조사 결론**: v2.15.0 배포 후 결제 API 전면 503 (ledger sql pool 축소 영향) — 직전 정상 버전으로 롤백 필요 (confidence 0.9)
- **도구 호출**: `call-001`, `call-002`, `call-003`
- **근거**: 결제 엔드포인트 전면 503, 에러율 0.62, 영향 범위 all_orders [call-001] / 장애 직전 v2.15.0 배포 커밋이 확인됨 [call-002]
- **결과물** (operator_notice): ■ 결제 API 전면 장애 대응 (운영자용) 판단: v2.15.0 배포 후 결제 API 전면 503 (ledger sql pool 축소 영향) — 직전 정상 버전으로 롤백 필요 1) 롤백: payments-service → 이전 정상 버전 commands: deploy rollback payments --to b21f7c…
- **GATE**: approval — 심각도 100 ≥ 임계값 70 · 외부 영향 행동(rollback_deploy) → 승인 필요
- **알림**: {'plan': 'now', 'channel': 'phone_call'}
- **실행**: True · rollback_deploy · 승인자 user
- **사용자 응답**: approve (롤백 바로 해)
- **기록 파일**: `runs/s08-e08.json`
