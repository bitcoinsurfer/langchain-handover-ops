# 인계하는 비서 (Handover Ops Agent)

> 교대근무하는 1인 사업자의 **야간 운영을 이어받는** 퍼스널 에이전트.
> 사용자가 일하거나 자는 동안 생긴 운영 사건을 **알아채고, 원인까지 확인해, 다음 단계를 준비해 둔다.**
> 확신이 없으면 아무것도 하지 않고, 바깥에 영향을 주는 일만 승인을 받는다.

- 대회: **2026 LangChain Personal Agent Hackathon** (LangChain KR · AIFactory)
- 제출 마감: 2026-12-21 20:00
- 구조: **LangGraph 상태 머신 + Deep Agents 조사 하위 에이전트**
- 원칙: **유료 API 호출 없이 로컬에서 100% 재현** (같은 입력 → 같은 판단 → 같은 기록)

---

## 1. 누구를 위한 것인가

| 항목 | 내용 |
|---|---|
| 사용자 | 본업이 **3조2교대**(주 07–15 / 중 15–23 / 야 23–07)인 1인 사업자 |
| 운영 | 한국어 시장분석 유료 구독 서비스를 혼자 운영합니다(`marketsurfer.co.kr`). 이 저장소는 그 운영에서 겪은 사건 유형을 에이전트로 옮긴 것입니다. |
| 목표 | 고객이 기다리는 시간 0 |
| 선호 | 야간에는 **진짜 급한 것만** 알림 |
| 이력 | 지난주에 놓친 사건 — 결제 웹훅 누락, 야간 배포 장애, 예약 작업 실패 |

교대 근무 중에는 화면을 볼 수 없다. 그래서 "무엇이든 다 알려 주는 비서"는 오히려 방해가 된다.
이 에이전트가 하는 일은 세 가지다.

1. **알아챈다** — 이벤트가 들어오면 같은 사건인지, 이미 해결된 건지 먼저 따진다.
2. **확인한다** — 로그·웹훅 이력·최근 커밋·메일·런북을 직접 읽어 원인을 좁힌다.
3. **준비해 둔다** — 고객 회신 초안 / 재전송·롤백 명령 / 확인 질문을 만들어 두고,
   바깥에 영향을 주는 것은 **승인 1탭** 뒤에만 실행한다.

---

## 2. 상태 머신

```
              ┌──────────── 중복 · 이미 해결 · 방금 알림 ────────────┐
              │                                                  ▼
INGEST ─► TRIAGE ─► INVESTIGATE ─► VALIDATE ─► DRAFT ─► GATE ─► ACT ─► RECORD
                         (Deep Agents)                    │
                                                          ├─ 근거 부족 ──► 보류 + 질문 ─► RECORD
                                                          ├─ 임계값 미만 ─► 인계 브리핑 이월 ─► RECORD
                                                          └─ 외부 영향 ──► 승인 카드(interrupt)
                                                                              ├─ 승인 ─► ACT
                                                                              └─ 거절 ─► RECORD
```

| 단계 | 하는 일 | 구현 |
|---|---|---|
| INGEST | 이벤트 1건 수신, 지금 교대(임계값·채널·인계 시각) 결정 | `graph.ingest`, `profiles.shift_at` |
| TRIAGE | 열린 사건/해결된 사건/알림 억제 구간 확인 → 중복이면 **침묵** | `graph.triage` |
| INVESTIGATE | Deep Agents 가 읽기 도구 5종으로 원문 확인 | `investigation.investigate` |
| VALIDATE | 주장마다 근거(도구 호출 id)가 있는지 검사. 없으면 **보류** | `graph.validate_node` |
| DRAFT | 바로 쓸 수 있는 결과물 1개 생성 | `drafts.build_draft` |
| GATE | 심각도 × 교대 임계값 × 외부 영향 여부로 개입 결정 | `gate.decide` |
| ACT | 승인된 행동만 실행(모의 outbox) | `graph.act_node` |
| RECORD | 입력·근거·도구 호출·판단·행동을 JSON 기록 | `recorder.Recorder` |

---

## 3. 판단 규칙 (심사 기준 "판단 정확성 25점")

### 3.1 TRIAGE — 개입하지 않는 네 가지 경우

| 조건 | 결과 |
|---|---|
| 같은 `dedup_key` 의 사건이 **열려 있음** | 병합(`occurrences+1`), 알림 없음, 조사도 하지 않음 |
| 같은 사건이 **해결된 지 6시간 이내**이고 새 근거(payload 지문) 없음 | 침묵 |
| 같은 `dedup_key` 로 **30분 내 알림 발송** | 억제 |
| 정정 이벤트(`corrects_incident`) | 기존 사건을 이어받아 재조사 (새 사건 만들지 않음) |

### 3.2 심각도 (0–100) — 계산 근거를 기록에 남긴다

```
base(사건 종류) + 고객 수 + 매출 위험 + 영향 범위 + 지속 시간 + 반복 + 고객 대기 + 정정 가중
```

예: `payment_webhook_gap`(30) + 고객 1명(5) + 매출 3.9만원(7) + 단일 주문(0) + 18분(1) + 대기 고객(10) = **53**
(이 18분은 fixture의 모의 입력값입니다. 실측 시간이 아닙니다.)

### 3.3 GATE — 네 갈래

| 판정 | 조건 | 사용자에게 보이는 것 |
|---|---|---|
| `hold` | 근거 부족·confidence < 0.6·빠진 정보 있음 | **질문 1개**, 실행 없음 |
| `silent` | 심각도 < 모아둠 기준 | 아무것도 안 보임(기록만) |
| `defer` | 모아둠 기준 ≤ 심각도 < 교대 임계값 | **인계 브리핑**(교대 종료 시각)으로 이월 |
| `approval` | 임계값 이상 + **외부 영향 행동** | 승인 카드 1탭 |
| `auto` | 임계값 이상 + 되돌릴 수 있는 내부 행동 | 조용히 실행 |

외부 영향 행동: `webhook_replay`, `rollback_deploy`, `customer_reply`, `correction_notice`, `rerun_job`

### 3.4 교대별 임계값 (개인화 15점)

`data/profiles.json`

| 교대 | 알림 임계값 | 모아둠 기준 | 긴급(전화) 기준 |
|---|---|---|---|
| 주 07–15 | 40 | 20 | 85 |
| 중 15–23 | 60 | 30 | 85 |
| 야 23–07 | 70 | 35 | 85 |
| 휴무 | 50 | 25 | 80 |

같은 사건(심각도 59)이 **야간**이면 인계 브리핑으로 이월되고, **주간**이면 즉시 승인 카드가 뜬다.
`2교대`·`주간 사무직` 프로필도 들어 있어, 근무표를 바꾸면 행동이 같이 바뀌는 것을 바로 확인할 수 있다.

---

## 4. Deep Agents가 맡는 단계

`investigation.py` — Deep Agents 에 읽기 도구만 쥐여 주고, 원문 확인과 근거 수집을 맡긴다.

| 도구 | 용도 |
|---|---|
| `search_logs` | 운영 로그 검색 (심각도·시간 순) |
| `get_webhook_deliveries` | 주문별 웹훅 attempt/status/error |
| `list_recent_commits` | 최근 배포·설정 변경 |
| `search_mail` | 고객·운영 메일 |
| `lookup_runbook` | 증상별 대응 절차 |

Deep Agents 의 반환값은 **주장(claim) + 근거(도구 호출 id)** 형태로 고정되어 있고,
`VALIDATE` 단계가 "근거 없는 주장"을 걸러 낸다. 근거가 없으면 게이트가 `hold` 로 내려간다.
= 그럴듯한 추측으로 고객에게 메일이 나가는 일을 구조적으로 막는다.

---

## 5. 실행 기록 8건

`python -m handover_ops.cli --all` 로 재현된다. 결과는 `runs/` 에 JSON 으로 남는다.

| # | 시나리오 | 상황 | 기대 | 실제 결과 |
|---|---|---|---|---|
| 1 | `s01` | 신규 결제 웹훅 누락 (주간) | 조사 → 회신 초안 → 승인 → 재전송 | `acted` · 심각도 53 ≥ 40 · 승인 후 실행 |
| 2 | `s02` | 같은 주문 35분 뒤 재수신 | 중복 알림 없이 병합 | `merged` · 알림 0건 추가 |
| 3 | `s03` | 09:45 해결된 배포 장애를 10:10 재감지 | 아무것도 하지 않음 | `silent` · 조사조차 시작하지 않음 |
| 4 | `s04` | 중복 결제 문의, 사용자가 거절 | 실행 없이 거절 기록 | `rejected` · outbox 0건 |
| 5 | `s05` | 예약 작업 실패, 로그 유실 | 임의 판단 없이 보류 + 질문 | `held` · confidence 0.3 < 0.6 |
| 6 | `s06` | 나간 안내가 틀렸다는 정정 (2단계) | 이전 판단·초안 갱신 | `acted` · 회신 → **정정 안내**로 교체, 사건 종결 |
| 7 | `s07` | 야간 근무 중 심각도 59 | 임계값 상향 → 이월 | `deferred` · 07:00 인계 브리핑 |
| 8 | `s08` | 야간 결제 전면 장애 (심각도 100) | 즉시 알림(전화) + 승인 | `approval` · channel `phone_call` · 롤백 실행 |

추가 시험: `s07` 과 **같은 사건**을 낮 교대에 받으면 `now`(즉시 승인 카드)로 바뀐다 → 개인화 검증.

---

## 6. 실행 방법 (재현)

```bash
python3 -m venv .venv && source .venv/bin/activate     # 파이썬 3.12
pip install -r requirements.txt

# 1) 시험 (13개, 오프라인)
pytest -q

# 2) 8개 시나리오 전부 실행 + 실행 기록 표
#    --all 은 항상 깨끗한 상태에서 시작한다(var/state·var/outbox·runs/ 초기화).
#    몇 번을 다시 돌려도 runs/index.jsonl 은 9행 그대로다(색인은 run_id 기준 upsert).
python -m handover_ops.cli --all

# 3) 하나만
python -m handover_ops.cli --scenario s01

# 4) 개인화 비교 (같은 사건, 낮 교대)
python -m handover_ops.cli --scenario s07

# 5) 기록 표만 다시 보기
python -m handover_ops.cli --table
```

출력 예 (s08, 야간 긴급):

```
=== s08-e08 · acted ===
  TRIAGE      : new — 같은 건 없음 → INC-0001 신규 등록
  조사 결론   : v2.15.0 배포 후 결제 API 전면 503 (ledger sql pool 축소 영향) — 직전 정상 버전으로 롤백 필요
  심각도      : 100/70 (야간 근무 (23:00-07:00))
  GATE        : approval — 심각도 100 ≥ 임계값 70 · 외부 영향 행동(rollback_deploy) → 승인 필요
  알림        : {'plan': 'now', 'channel': 'phone_call'}
  실행        : True (rollback_deploy, approved_by=user)
```

### 산출물 위치

| 경로 | 내용 |
|---|---|
| `var/state/incidents.json` | 사건 목록(중복·해결 판정 근거) |
| `var/state/notifications.jsonl` | 실제로 띄운/이월한 알림 기록 |
| `var/outbox/*.json` | 승인 후 실행한 행동(모의 — 바깥으로 나가지 않음) |
| `runs/<run>.json` | 추적 기록: 입력·조사 근거·도구 호출·판단·행동·보류 사유 |
| `runs/index.jsonl` | 실행 요약 표(행 1개 = `run_id` 1개, 재실행 시 교체) |

`runs/<run>.json` 의 `trace` 는 단계별로 남는다.
`INGEST → TRIAGE → INVESTIGATE → VALIDATE → DRAFT → GATE → (APPROVAL) → ACT → RECORD`

---

## 6-1. 제출물(산출물)

| 파일 | 내용 | 확인한 값 |
|---|---|---|
| `docs/인계하는_비서_10쪽_설명서.pdf` | 10쪽 설명서(A4). `python3 scripts/build_pdf.py` 로 재생성 | 10쪽 · 잘림 0건 · 금지 표현 0건 |
| `docs/handover_ops_demo.mp4` | 3분 이내 데모 영상. `python3 scripts/build_video.py` 로 재생성 | 135초 · 1920x1080 · 30fps · 한국어 내레이션 |
| `docs/영상_나레이션_타임라인.md` | 장면별 시작 시각·자막·내레이션(자동 생성) | 영상과 같은 값 |
| `docs/execution-records.md` | 실행 기록 9건 요약·상세(자동 생성) | `--all` 결과와 일치 |

영상과 설명서의 숫자는 전부 `runs/*.json` 실행 기록에서 가져온 값이다. 화면에 없는 숫자를 자막으로 만들지 않는다.

## 7. 실제 모델로 바꾸기 / LangSmith

기본값은 **오프라인 결정론 플래너**(`HANDOVER_MODEL` 없음)라 API 키가 필요 없다.
같은 프롬프트·같은 도구로 실제 LLM을 쓰려면 환경변수 하나만 바꾼다.

```bash
export HANDOVER_MODEL="openai:gpt-5.1"        # 또는 anthropic:claude-... 등
export OPENAI_API_KEY="..."                   # 해당 provider 키

export LANGCHAIN_TRACING_V2=true              # LangSmith trace
export LANGCHAIN_API_KEY="..."
export LANGCHAIN_PROJECT="handover-ops"
```

`.env.example` 참고. 판단 게이트·임계값·기록은 모델이 아니라 코드가 쥐고 있으므로,
모델을 바꿔도 "언제 알리고 언제 침묵하는지"는 그대로 유지된다.

---

## 8. 데이터와 비식별 원칙

- 실제 마켓서퍼 고객정보·API 키·비밀번호는 **없다**. 전부 `data/fixtures/` 의 모의 데이터다.
- 고객은 `고객A <customer-a@example.com>`, 주문은 `MS-2412-****` 형태의 가명이다.
- 실행은 `var/outbox/` 파일로만 남는다. 실제 메일 발송·배포·결제 재전송은 하지 않는다.

---

## 9. 알려진 한계

1. **모델 대체물**: 기본 실행은 결정론적 플래너 모델이다. 재현성·무과금을 위한 선택이고,
   실제 LLM 성능(문장 품질·미묘한 판단)은 `HANDOVER_MODEL` 로 확인해야 한다.
2. **도구는 파일 fixture**: 로그·웹훅·커밋이 실제 시스템이 아니라 JSON 파일이다.
   실연결은 각 도구 함수만 교체하면 된다(`profiles`·`gate`·`graph` 는 그대로).
3. **승인 UI는 CLI/LangGraph interrupt**: 앱 화면(1탭 카드)은 이 저장소 밖이다.
   interrupt 로 멈췄다가 `Command(resume={"decision": "approve"})` 로 재개되는 구조는 동일하다.
4. **복잡한 근본 원인**: 단일 원인 가설만 세운다. 다중 원인·장기 추적은 다음 단계.
5. **LangSmith 무료 한도**: trace 를 몰아서 만들면 한도에 걸린다. 로컬 기록을 항상 남기는 이유다.

## 10. 다음 단계

- 실도구 연결(마켓서퍼 로그·웹훅 재전송 API·GitHub 커밋) — 읽기 도구부터
- 승인 카드를 앱 화면으로 (interrupt payload 그대로 렌더)
- 같은 사건의 원인 사슬 추적(사건 → 배포 → 설정 변경)
- 인계 브리핑 문서 자동 생성(07:00 다이제스트)
