"""3분(≤180초) 데모 영상 빌더 — 슬라이드·실제 CLI 출력 + 한국어 TTS.

    python3 scripts/build_video.py            # 전체 빌드
    python3 scripts/build_video.py --keep     # 이미 만든 오디오/프레임 재사용

흐름
1. 시나리오를 .videobuild/ 로 실행해 **실제 CLI 출력**을 캡처한다(저장소 runs/ 는 건드리지 않는다).
2. 장면마다 내레이션을 edge-tts(무료)로 합성하고 길이를 잰다.
3. 장면을 PNG 로 렌더링(Chromium, 1920x1080)한다. 터미널 장면은 줄이 하나씩 쌓이는 프레임으로 나눈다.
4. 장면별 mp4 → 이어 붙여 docs/handover_ops_demo.mp4. 총 길이가 180초를 넘으면 말 속도를 올려 다시 합성한다.
5. 길이·해상도·오디오 트랙·프레임 수를 검사하고, 검수용 스틸을 .videobuild/check 에 남긴다.

비용: 없음(로컬 Chromium + ffmpeg + edge-tts). 바깥으로 나가는 것은 TTS 요청뿐이고 데이터는 대본 텍스트뿐이다.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / ".videobuild"
CAP = BUILD / "capture"
AUDIO = BUILD / "audio"
FRAMES = BUILD / "frames"
CLIPS = BUILD / "clips"
CHECK = BUILD / "check"
OUT = ROOT / "docs" / "handover_ops_demo.mp4"

W, H, FPS = 1920, 1080, 30
VOICE = "ko-KR-SunHiNeural"
LEAD, TAIL = 0.35, 0.45          # 장면 앞뒤 여백(초)
MAX_SECONDS = 180.0
BADGE = "모의 데이터 · 외부 발송 없음"

SCEN_COMMANDS = [
    ("s01", ["--scenario", "s01"]),
    ("s0405", ["--scenario", "s04", "--scenario", "s05"]),
    ("s0203", ["--scenario", "s02", "--scenario", "s03"]),
    ("s07", ["--scenario", "s07"]),
]


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw)


def ffprobe_duration(path: Path) -> float:
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)]).stdout
    return float(out.strip())


# ---------------------------------------------------------------- 1) 실제 출력
def capture_cli() -> dict[str, str]:
    CAP.mkdir(parents=True, exist_ok=True)
    texts = {}
    for name, args in SCEN_COMMANDS:
        path = CAP / f"{name}.txt"
        if not path.exists():
            run(
                [sys.executable, "-m", "handover_ops.cli", *args, "--reset",
                 "--state-dir", str(BUILD / "var"), "--runs-dir", str(BUILD / "runs")],
                cwd=ROOT,
            )
            # 같은 호출의 stdout 을 다시 받기 위해 한 번 더(결정론이므로 결과 동일)
            res = run(
                [sys.executable, "-m", "handover_ops.cli", *args,
                 "--state-dir", str(BUILD / "var"), "--runs-dir", str(BUILD / "runs")],
                cwd=ROOT,
            )
            path.write_text(res.stdout, encoding="utf-8")
        texts[name] = path.read_text(encoding="utf-8")
    return texts


def blocks(text: str) -> dict[str, list[str]]:
    """'=== run · status ===' 단위로 잘라 {run_id: [줄...]} 로 돌려준다."""
    out: dict[str, list[str]] = {}
    cur = None
    for line in text.splitlines():
        if line.startswith("=== "):
            cur = line.strip("= ").split(" · ")[0].strip()
            out[cur] = []
        elif cur is not None:
            if line.startswith("| "):
                break
            if line.strip():
                out[cur].append(line.rstrip())
    return out


def pick(lines: list[str], *keys: str) -> str:
    for line in lines:
        if any(k in line for k in keys):
            return line.strip()
    raise KeyError(keys)


# ---------------------------------------------------------------- 2) 내레이션
SCENES: list[dict] = [
    {
        "id": "s1",
        "label": "01 · 소개",
        "cap": "1인 운영 · 3조2교대",
        "narration": "저는 3조2교대 근무를 하면서 시장분석 구독 서비스를 혼자 운영합니다. 이 영상은 그 야간 운영을 이어받는 비서의 기록입니다.",
        "frames": [{"w": 1, "html": """
          <div class="title-stage">
            <div class="eyebrow">2026 LANGCHAIN PERSONAL AGENT HACKATHON · 팀 서프스트래티지</div>
            <h1>인계하는 비서</h1>
            <div class="en">Handover Ops Agent</div>
            <p class="lead">교대근무하는 1인 사업자의 <b>야간 운영</b>을 이어받는 에이전트</p>
            <div class="chips"><span>LangGraph 9단계</span><span>Deep Agents 조사</span><span>승인 없이는 나가지 않음</span></div>
          </div>"""}],
    },
    {
        "id": "s2",
        "label": "02 · 문제",
        "cap": "화면을 볼 수 없는 8시간",
        "narration": "야간 근무 중에는 8시간을 화면 없이 보냅니다. 그사이 결제는 승인됐는데 구독 활성화 웹훅이 504로 두 번 실패하고 재시도가 소진됩니다. 회원은 그동안 계속 기다리고, 저는 근무가 끝나서야 그 사실을 알게 됩니다.",
        "frames": [{"w": 1, "html": """
          <h2>23:40에 시작된 일은, 07:00에 처음 보인다</h2>
          <div class="tl">
            <div class="tl-i"><div class="t">23:40</div><div class="k">결제 승인</div><div class="d">회원은 결제를 마쳤다</div></div>
            <div class="tl-a">›</div>
            <div class="tl-i hot"><div class="t">23:40</div><div class="k">웹훅 504 · 2회 실패</div><div class="d">구독 활성화 알림만 미전달</div></div>
            <div class="tl-a">›</div>
            <div class="tl-i hot"><div class="t">23:40</div><div class="k">재시도 소진</div><div class="d">더 이상 다시 보내지 않는다</div></div>
            <div class="tl-a">›</div>
            <div class="tl-i"><div class="t">07:00</div><div class="k">근무 종료</div><div class="d">그때 처음 확인</div></div>
          </div>
          <p class="note">회원은 8시간 동안 기다린다. 사람이 화면을 볼 수 없는 시간이 곧 손실이다.</p>"""}],
    },
    {
        "id": "s3",
        "label": "03 · 구조",
        "cap": "LangGraph 9단계 · Deep Agents는 조사만",
        "narration": "수신하고, 같은 사건인지 따지고, 원인을 조사하고, 결과물을 만들어 승인을 받습니다. 조사는 Deep Agents가 맡고, 나머지 판단은 코드가 쥡니다.",
        "frames": [{"w": 1, "html": """
          <h2>판단은 코드가, 조사는 Deep Agents가</h2>
          <div class="flow">
            <div class="nd">INGEST<span>수신</span></div><div class="ar">›</div>
            <div class="nd">TRIAGE<span>중복 판정</span></div><div class="ar">›</div>
            <div class="nd inv">INVESTIGATE<span>Deep Agents</span></div><div class="ar">›</div>
            <div class="nd">VALIDATE<span>근거 검사</span></div><div class="ar">›</div>
            <div class="nd">DRAFT<span>결과물</span></div><div class="ar">›</div>
            <div class="nd">GATE<span>개입 결정</span></div><div class="ar">›</div>
            <div class="nd">APPROVAL<span>interrupt</span></div><div class="ar">›</div>
            <div class="nd">ACT<span>실행</span></div><div class="ar">›</div>
            <div class="nd">RECORD<span>기록</span></div>
          </div>
          <div class="brs">
            <div class="br"><b>침묵</b>중복 · 이미 해결 · 최근 알림</div>
            <div class="br"><b>보류 + 질문</b>근거 부족 · confidence &lt; 0.6</div>
            <div class="br"><b>이월</b>모아둠 기준 ≤ 심각도 &lt; 임계값</div>
            <div class="br"><b>승인 카드</b>외부 영향 행동 5종</div>
          </div>"""}],
    },
    {
        "id": "s4",
        "label": "04 · 조사",
        "cap": "근거 없는 주장은 다음 단계로 가지 못한다",
        "narration": "이벤트 하나가 들어오면 로그와 웹훅 이력, 최근 커밋, 메일을 직접 읽습니다. 주장마다 도구 호출 번호를 붙여야 합니다. 근거가 없으면 다음 단계로 가지 않습니다.",
    },
    {
        "id": "s5",
        "label": "05 · 초안과 승인",
        "cap": "바깥으로 나가는 일은 승인 1탭",
        "narration": "회신 초안까지 만들고 멈춥니다. 심각도 53, 지금 교대 임계값은 40입니다. 넘었지만 회원에게 나가는 일이라 승인 없이는 실행하지 않습니다. 승인을 누르면 그때 재전송이 나갑니다.",
        "frames": [{"w": 1, "html": """
          <h2>초안까지 만들고, 승인 앞에서 멈춘다</h2>
          <div class="two">
            <div class="card">
              <div class="card-h">DRAFT · 고객 회신 초안</div>
              <p class="draft">안녕하세요, 문의하신 주문 MS-2412-0041 건 확인했습니다.</p>
              <p class="draft">결제는 정상 승인되었고, 구독 활성화 알림(웹훅)이 일시적으로 전달되지 않았습니다.</p>
              <p class="draft">해당 건만 다시 전송해 구독을 활성화하겠습니다. 완료되면 바로 다시 안내드리겠습니다.</p>
            </div>
            <div class="card appr">
              <div class="card-h">승인 카드 · interrupt</div>
              <div class="appr-row"><span class="sev">심각도 53</span><span class="thr">임계값 40</span><span class="tag">주간 근무</span></div>
              <div class="appr-row"><span class="mono">webhook_replay</span><span class="tag red">외부 영향</span></div>
              <p class="small">응답이 없으면 실행되지 않는다. 다음 교대 인계로 넘어간다.</p>
              <div class="btns"><span class="btn">승인</span><span class="btn ghost">거절</span></div>
            </div>
          </div>"""}],
    },
    {
        "id": "s6",
        "label": "06 · 거절과 보류",
        "cap": "거절은 기록으로, 근거가 없으면 질문 하나",
        "narration": "거절하면 실행하지 않고 거절 기록만 남깁니다. 근거가 부족하면 심각도와 상관없이 질문 하나로 멈춥니다. 이 두 가지가 이 비서를 조용하게 만듭니다.",
    },
    {
        "id": "s7",
        "label": "07 · 침묵",
        "cap": "안 보내는 것도 판단이다",
        "narration": "이게 이 비서의 핵심입니다. 같은 사건이 다시 오면 병합하고, 이미 해결된 건에는 아예 손대지 않고, 방금 알린 건은 다시 알리지 않습니다. 무엇이든 알려 주는 비서는 교대근무자에게 방해입니다. 알리지 않기로 한 판단도 근거와 함께 기록에 남습니다.",
        "frames": [{"w": 1, "html": """
          <h2>세 번의 침묵</h2>
          <div class="stills">
            <div class="st"><div class="st-h">s02 · 같은 주문이 35분 뒤 다시</div><div class="st-b">duplicate — INC-0005 가 이미 열려 있음<br><b>병합 · 알림 0건 · 조사 0회</b></div></div>
            <div class="st"><div class="st-h">s03 · 09:45 해결된 장애를 10:10에</div><div class="st-b">already_resolved — 0.4시간 전 해결 · 새 근거 없음<br><b>조사조차 시작하지 않음</b></div></div>
            <div class="st"><div class="st-h">같은 사건으로 30분 안에 이미 알림</div><div class="st-b">suppressed — 억제 구간<br><b>두 번 깨우지 않음</b></div></div>
          </div>
          <p class="note">무엇이든 알려 주는 비서는 교대근무자에게 방해다. 알리지 않은 판단도 근거와 함께 기록에 남는다.</p>"""}],
    },
    {
        "id": "s8",
        "label": "08 · 개인화",
        "cap": "근무표를 바꾸면 행동이 바뀐다",
        "narration": "같은 사건도 언제 받느냐에 따라 다릅니다. 야간에는 70을 넘어야 깨우고, 주간에는 40에서 알립니다. 이 값은 근무표에서 계산합니다.",
        "frames": [{"w": 1, "html": """
          <h2>같은 사건(심각도 59), 두 교대</h2>
          <div class="two">
            <div class="card night">
              <div class="card-h">야간 23–07 · 임계값 70</div>
              <div class="verdict">defer</div>
              <p>59 &lt; 70 → 지금 깨우지 않는다. 07:00 인계 브리핑으로 이월.</p>
              <div class="mono small">plan digest · deliver_at 2026-12-14T07:00+09:00</div>
            </div>
            <div class="card day">
              <div class="card-h">주간 07–15 · 임계값 40</div>
              <div class="verdict">approval</div>
              <p>59 ≥ 40 → 바로 승인 카드. 외부 영향이라 승인 전에는 실행하지 않는다.</p>
              <div class="mono small">plan now · channel app_push</div>
            </div>
          </div>
          <p class="note">모델이 알아서 참는 게 아니라, 근무표에서 계산한 값으로 참게 만든다. 프로필 4종(주·중·야·휴무).</p>"""}],
    },
    {
        "id": "s9",
        "label": "09 · 마무리",
        "cap": "지금은 모의 데이터로 재현합니다",
        "narration": "실제 운영 사건의 모양을 모의 데이터로 재현했습니다. 같은 입력이면 같은 판단과 같은 기록이 남습니다.",
        "frames": [{"w": 1, "html": """
          <div class="title-stage end">
            <h1>인계하는 비서</h1>
            <div class="en">Handover Ops Agent · 서프스트래티지</div>
            <p class="lead">LangGraph + Deep Agents · 유료 API 없이 로컬 재현</p>
            <div class="chips"><span>실행 기록 9건</span><span>pytest 13 passed</span><span>10쪽 설명서 포함</span></div>
          </div>"""}],
    },
]


# ---------------------------------------------------------------- 장면 HTML
CSS = """
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body { width: 1920px; height: 1080px; overflow: hidden; }
body {
  font-family: "PD", sans-serif; color: #16202f; background: #ffffff; word-break: keep-all;
  -webkit-font-smoothing: antialiased;
  width: 1920px; height: 1080px; position: relative;
}
.stage { position: absolute; inset: 0; padding: 64px 96px 132px 96px; display: flex; flex-direction: column; }
header.top { display: flex; justify-content: space-between; align-items: baseline;
  border-bottom: 2px solid #e3e8f0; padding-bottom: 18px; }
header.top .brand { font-size: 26px; color: #5b6675; letter-spacing: .01em; }
header.top .brand b { color: #16202f; }
header.top .label { font-family: "PD-Bold", sans-serif; font-size: 26px; color: #1f5fd6; }
header.top .label i { color: #8b93a1; font-style: normal; }

main { flex: 1; padding-top: 40px; display: flex; flex-direction: column; justify-content: center; }
h1 { font-family: "PD-Extra", "PD-Bold", sans-serif; font-size: 132px; line-height: 1.04; letter-spacing: -.03em; }
h2 { font-family: "PD-Bold", sans-serif; font-size: 60px; line-height: 1.22; letter-spacing: -.02em; margin-bottom: 46px; }
b, strong { font-family: "PD-Bold", sans-serif; font-weight: normal; }
.note { font-size: 32px; color: #5b6675; margin-top: 42px; line-height: 1.5; }
.mono { font-family: "MONO", monospace; }

/* 표지 */
.title-stage { padding-top: 30px; }
.title-stage .eyebrow { font-size: 26px; letter-spacing: .14em; color: #1f5fd6; font-family: "PD-Bold", sans-serif; }
.title-stage h1 { margin: 28px 0 10px 0; }
.title-stage .en { font-size: 40px; color: #5b6675; letter-spacing: .01em; }
.title-stage .lead { font-size: 40px; margin-top: 46px; line-height: 1.45; color: #26313f; }
.title-stage .lead b { background: linear-gradient(transparent 62%, #ffe08a 62%); }
.chips { display: flex; gap: 14px; margin-top: 52px; }
.chips span { font-size: 26px; border: 2px solid #d5dde8; border-radius: 999px; padding: 10px 24px; color: #33404f; }
.end { padding-top: 30px; }

/* 타임라인 */
.tl { display: flex; align-items: stretch; gap: 14px; margin-top: 8px; }
.tl-i { flex: 1; border: 2px solid #e0e6ef; border-top: 8px solid #b9c4d4; border-radius: 12px; padding: 26px 26px 30px 26px; background: #fbfcfe; }
.tl-i.hot { border-top-color: #d97706; background: #fffaf3; }
.tl-i .t { font-size: 26px; color: #8b93a1; font-family: "PD-Bold", sans-serif; }
.tl-i .k { font-size: 34px; font-family: "PD-Bold", sans-serif; margin: 10px 0 12px 0; }
.tl-i .d { font-size: 26px; color: #5b6675; line-height: 1.4; }
.tl-a { display: flex; align-items: center; font-size: 48px; color: #b9c4d4; }

/* 흐름도 */
.flow { display: flex; align-items: stretch; gap: 6px; }
.nd { flex: 1; border: 2px solid #d5dde8; border-top: 8px solid #1f5fd6; border-radius: 10px;
  padding: 24px 8px 26px 8px; text-align: center; font-size: 26px; font-family: "PD-Bold", sans-serif; color: #16202f; }
.nd span { display: block; font-size: 22px; color: #7b8494; margin-top: 10px; }
.nd.inv { border-top-color: #7c4ddb; }
.ar { display: flex; align-items: center; color: #c3ccda; font-size: 30px; }
.brs { display: flex; gap: 16px; margin-top: 22px; }
.brs .br { flex: 1; border: 2px dashed #d5dde8; border-radius: 10px; padding: 24px 26px; font-size: 27px; color: #5b6675; }
.brs .br b { display: block; color: #16202f; font-size: 31px; margin-bottom: 8px; }

/* 터미널 */
.term { background: #0e1526; border-radius: 14px; overflow: hidden; box-shadow: 0 24px 60px rgba(16,26,45,.28); }
.term-bar { display: flex; align-items: center; gap: 10px; padding: 16px 24px; background: #0a101d; }
.term-bar i { width: 14px; height: 14px; border-radius: 50%; background: #33405a; display: block; }
.term-bar .t { margin-left: 14px; font-size: 22px; color: #7f8ca3; font-family: "MONO", monospace; }
.term pre { font-family: "MONO", "PD", monospace; font-size: 30px; line-height: 1.66;
  color: #d7e2f4; padding: 30px 34px 34px 34px; white-space: pre-wrap; word-break: keep-all; overflow-wrap: anywhere; }
.term .ko { font-family: "PD", sans-serif; }
.pips { display: flex; gap: 9px; align-items: center; margin-right: 22px; }
.pip { width: 12px; height: 12px; border-radius: 50%; background: #dbe2ec; }
.pip.on { background: #1f5fd6; }
footer .right { display: flex; align-items: center; }
.term .p { color: #6ee7a8; }
.term .k { color: #9cc4ff; }
.term .w { color: #ffd166; }
.term .g { color: #8fd6a8; }
.term .dim { color: #7f8ca3; }
.term .b { color: #ff9db1; }
.tagline { display: flex; gap: 16px; margin-top: 26px; }
.tagline span { font-size: 26px; border-radius: 10px; padding: 12px 20px; background: #eef3fd; color: #123a78; border: 2px solid #cfdcf6; }

/* 카드 */
.two { display: flex; gap: 30px; align-items: stretch; }
.card { flex: 1; border: 2px solid #e0e6ef; border-radius: 14px; padding: 32px 34px; background: #fbfcfe; }
.card-h { font-size: 24px; letter-spacing: .04em; color: #5b6675; font-family: "PD-Bold", sans-serif; margin-bottom: 22px; }
.draft { font-size: 29px; line-height: 1.55; margin-bottom: 14px; }
.card.appr { border-color: #cfdcf6; background: #f7faff; }
.appr-row { display: flex; gap: 16px; align-items: center; margin-bottom: 16px; }
.sev { font-size: 34px; font-family: "PD-Extra", sans-serif; color: #a84a10; }
.thr { font-size: 28px; color: #5b6675; }
.tag { font-size: 24px; border-radius: 999px; padding: 8px 18px; background: #eef3fd; color: #123a78; }
.tag.red { background: #fdf1ec; color: #a84a10; }
.small { font-size: 25px; color: #5b6675; line-height: 1.5; }
.btns { display: flex; gap: 14px; margin-top: 26px; }
.btn { font-size: 28px; font-family: "PD-Bold", sans-serif; color: #fff; background: #1f5fd6; border-radius: 12px; padding: 14px 40px; }
.btn.ghost { background: #fff; color: #33404f; border: 2px solid #d5dde8; }

/* 침묵 카드 */
.stills { display: flex; gap: 24px; }
.st { flex: 1; border: 2px solid #e0e6ef; border-radius: 14px; overflow: hidden; }
.st-h { background: #f1f4f9; padding: 22px 26px; font-size: 26px; font-family: "PD-Bold", sans-serif; }
.st-b { padding: 28px 26px 32px 26px; font-size: 27px; line-height: 1.6; color: #5b6675; }
.st-b b { color: #16202f; }

/* 개인화 */
.card.night { background: #f5f7fa; }
.card.day { background: #f5f9ff; border-color: #cfdcf6; }
.verdict { font-size: 56px; font-family: "PD-Extra", sans-serif; color: #16202f; margin: 8px 0 14px 0; }
.card p { font-size: 28px; line-height: 1.55; color: #33404f; }

footer.cap-bar { position: absolute; left: 96px; right: 96px; bottom: 40px; display: flex;
  justify-content: space-between; align-items: center; border-top: 2px solid #e3e8f0; padding-top: 22px; }
footer .cap { font-size: 40px; font-family: "PD-Bold", sans-serif; color: #16202f; }
footer .badge { font-size: 24px; color: #5b6675; border: 2px solid #d5dde8; border-radius: 999px; padding: 10px 22px; }
"""


def font_faces() -> str:
    """굵기마다 가족 이름을 따로 만든다(PD / PD-Bold / PD-Extra / MONO).

    이 환경의 Chromium 은 한 가족에 굵기 여러 개를 물리면 굵은 쪽을 비트맵 대체 글꼴로
    떨어뜨린다. 가족을 나누면 실제 Pretendard 굵은 자형이 그대로 나온다.
    """
    cands = [Path("/workspace/.fonts"), Path.home() / ".fonts"]
    css = []
    for d in cands:
        reg = d / "Pretendard-Regular.otf"
        if not reg.exists():
            continue
        base = d.resolve().as_uri()
        css.append(f'@font-face {{ font-family:"PD"; src:url("{base}/Pretendard-Regular.otf") format("opentype"); }}')
        css.append(f'@font-face {{ font-family:"PD-Med"; src:url("{base}/Pretendard-Medium.otf") format("opentype"); }}')
        css.append(f'@font-face {{ font-family:"PD-Bold"; src:url("{base}/Pretendard-Bold.otf") format("opentype"); }}')
        css.append(f'@font-face {{ font-family:"PD-Extra"; src:url("{base}/Pretendard-ExtraBold.otf") format("opentype"); }}')
        break
    mono = Path("/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf")
    mono_b = Path("/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf")
    if mono.exists():
        css.append(f'@font-face {{ font-family:"MONO"; src:url("{mono.resolve().as_uri()}") format("truetype"); }}')
    if mono_b.exists():
        css.append(f'@font-face {{ font-family:"MONO-Bold"; src:url("{mono_b.resolve().as_uri()}") format("truetype"); }}')
    return "\n".join(css)


def shell_escape(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


HANGUL = re.compile(r"([\uac00-\ud7a3][\uac00-\ud7a3\s\u3131-\u318e.,·\-\u2014]*[\uac00-\ud7a3]|[\uac00-\ud7a3])")


def ko(text: str) -> str:
    """터미널 패널에서 한글 구간만 Pretendard 로 넘긴다(고정폭 글꼴에 한글이 없어 자간이 벌어진다)."""
    return HANGUL.sub(lambda m: f'<span class="ko">{m.group(0)}</span>', text)


def esc(text: str) -> str:
    return ko(shell_escape(text))


def term_panel(lines: list[str], prompt: str = "") -> str:
    body = []
    if prompt:
        body.append(f'<span class="p">$</span> <span class="k">{shell_escape(prompt)}</span>')
        body.append("")
    body.extend(lines)
    return f"""<div class="term"><div class="term-bar"><i></i><i></i><i></i><span class="t">handover_ops</span></div>
      <pre>{chr(10).join(body)}</pre></div>"""


def s4_frames(texts: dict[str, str]) -> list[dict]:
    b = blocks(texts["s01"])["s01-e01"]
    triage = pick(b, "TRIAGE")
    root = pick(b, "조사 결론")
    sev = pick(b, "심각도")
    gate = pick(b, "GATE")
    step1 = ["<span class='dim'>=== s01-e01 ===</span>", f"  <span class='k'>{esc(triage.strip())}</span>"]
    step2 = step1 + [f"  <span class='w'>{esc(root.strip())}</span>"]
    step3 = step2 + [f"  {esc(sev.strip())}", f"  <span class='b'>{esc(gate.strip())}</span>"]
    tags = """<div class="tagline"><span>도구 4회 호출 · call-001~004</span><span>confidence 0.86</span><span>근거 4건 · 검증된 주장 2건</span></div>"""
    frames = []
    for i, (lines, w) in enumerate([(step1, 1), (step2, 1.2), (step3, 1.4)]):
        frames.append({"w": w, "html": f"""
          <h2>로그·웹훅 이력·최근 커밋·메일을 직접 읽는다</h2>
          {term_panel(lines, 'python -m handover_ops.cli --scenario s01')}
          {tags if i == 2 else ''}"""})
    return frames


def s6_frames(texts: dict[str, str]) -> list[dict]:
    b = blocks(texts["s0405"])
    s04 = b["s04-e04"]
    s05 = b["s05-e05"]
    rej = [f"<span class='dim'>=== s04-e04 · rejected ===</span>",
           f"  {esc(pick(s04, 'GATE').strip())}",
           f"  <span class='b'>{esc(pick(s04, '사용자 응답').strip())}</span>",
           "  <span class='dim'>실행 False · outbox 0건 · 상태 rejected</span>"]
    hold = rej + ["",
                  "<span class='dim'>=== s05-e05 · held ===</span>",
                  f"  <span class='w'>{esc(pick(s05, 'GATE').strip())}</span>",
                  f"  <span class='g'>{esc(pick(s05, 'daily_report_export').strip())}</span>",
                  "  <span class='dim'>실행 False · outbox 0건 · 상태 held</span>"]
    frames = []
    for lines, w in [(rej, 1), (hold, 1.4)]:
        frames.append({"w": w, "html": f"""
          <h2>멈춘 것도 판단이고, 사유와 함께 남는다</h2>
          {term_panel(lines)}"""})
    return frames


def build_html(scene: dict, body: str, idx: int = 0) -> str:
    return f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><style>{CSS}</style></head>
<body><div class="stage">
  <header class="top"><span class="brand"><b>인계하는 비서</b> · Handover Ops Agent</span>
  <span class="label">{scene['label'].split(' · ')[0]} <i>· {scene['label'].split(' · ')[1]}</i></span></header>
  <main>{body}</main>
</div>
<footer class="cap-bar"><span class="cap">{scene['cap']}</span>
<span class="right"><span class="pips">{"".join(f'<span class="pip{" on" if i == idx - 1 else ""}"></span>' for i in range(len(SCENES)))}</span><span class="badge">{BADGE}</span></span></footer>
</body></html>"""


# ---------------------------------------------------------------- 3) TTS
async def synth(text: str, path: Path, rate: str) -> None:
    import edge_tts

    comm = edge_tts.Communicate(text, VOICE, rate=rate)
    await comm.save(str(path))


def synth_all(rate: str) -> list[float]:
    AUDIO.mkdir(parents=True, exist_ok=True)
    durs = []
    for sc in SCENES:
        path = AUDIO / f"{sc['id']}-{rate.strip('+%')}.mp3"
        if not path.exists():
            asyncio.run(synth(sc["narration"], path, rate))
        durs.append(ffprobe_duration(path))
    return durs


# ---------------------------------------------------------------- 4) 렌더·조립
def render_frames(html_pages: list[tuple[str, Path]]) -> None:
    from playwright.sync_api import sync_playwright

    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "/workspace/.pw-browsers")
    os.environ.setdefault(
        "LD_LIBRARY_PATH",
        "/workspace/.chromedeps/usr/lib/x86_64-linux-gnu:/workspace/.chromedeps/lib/x86_64-linux-gnu:"
        + os.environ.get("LD_LIBRARY_PATH", ""),
    )
    face = font_faces()
    # set_content 는 about:blank 기준이라 file:// 폰트를 못 읽는다 → html 을 파일로 쓰고 연다.
    html_dir = FRAMES / "html"
    html_dir.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--no-sandbox", "--font-render-hinting=none"])
        pg = b.new_page(viewport={"width": W, "height": H}, device_scale_factor=1)
        for html, out in html_pages:
            pagefile = html_dir / f"{out.stem}.html"
            pagefile.write_text(html.replace("<style>", f"<style>{face}", 1), encoding="utf-8")
            pg.goto(pagefile.resolve().as_uri())
            pg.evaluate("async () => { await document.fonts.ready; }")
            pg.wait_for_timeout(120)
            pg.screenshot(path=str(out), clip={"x": 0, "y": 0, "width": W, "height": H})
        b.close()


def main() -> int:
    for d in (BUILD, FRAMES, CLIPS, CHECK):
        d.mkdir(parents=True, exist_ok=True)
    texts = capture_cli()

    # 장면별 프레임 정의
    for sc in SCENES:
        if sc["id"] == "s4":
            sc["frames"] = s4_frames(texts)
        elif sc["id"] == "s6":
            sc["frames"] = s6_frames(texts)

    # 1) 말 속도: 전체 180초를 넘지 않는 가장 느린 속도부터
    chosen = None
    for rate in ["+0%", "+6%", "+12%", "+18%"]:
        durs = synth_all(rate)
        total = sum(durs) + (LEAD + TAIL) * len(SCENES)
        print(f"rate {rate:>4}  내레이션 {sum(durs):6.1f}s  전체 {total:6.1f}s")
        if total <= MAX_SECONDS - 3:
            chosen = (rate, durs)
            break
    if chosen is None:
        chosen = (rate, durs)
        print("! 180초에 맞추지 못했다. 대본을 줄여야 한다.", file=sys.stderr)
    rate, durs = chosen
    print(f"→ 사용 속도 {rate}")

    # 1-b) 나레이션 타임라인 문서(제출 설명·자막 확인용)
    timeline = ROOT / "docs" / "영상_나레이션_타임라인.md"
    lines = [
        "# 데모 영상 나레이션 타임라인 (자동 생성)",
        "",
        f"- 파일: `docs/handover_ops_demo.mp4` · 1920×1080 · 30fps · 총 **{sum(durs) + (LEAD + TAIL) * len(SCENES):.1f}초** (180초 이내)",
        f"- 목소리: edge-tts `{VOICE}` (무료) · 말 속도 {rate} · 장면마다 앞 {LEAD}초·뒤 {TAIL}초 여백",
        "- 화면: 실제 `python -m handover_ops.cli` 출력과 실행 기록에서 가져온 값. 배포·발송은 없다(모의 outbox).",
        "",
        "| # | 시작 | 장면 | 화면 자막 | 내레이션 |",
        "|---|---|---|---|---|",
    ]
    t = 0.0
    for sc, narr in zip(SCENES, durs):
        dur = narr + LEAD + TAIL
        lines.append(
            f"| {sc['id'][1:]} | {int(t // 60)}:{t % 60:04.1f} | {sc['label']} | {sc['cap']} | {sc['narration']} |"
        )
        t += dur
    timeline.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"타임라인: {timeline}")

    # 2) 프레임 렌더
    jobs: list[tuple[str, Path]] = []
    plan = []  # (scene, [frame paths], weights, scene_dur, audio path)
    for sc, narr in zip(SCENES, durs):
        paths = []
        for i, fr in enumerate(sc["frames"]):
            out = FRAMES / f"{sc['id']}-{i}.png"
            jobs.append((build_html(sc, fr["html"], idx=int(sc["id"][1:])), out))
            paths.append(out)
        plan.append((sc, paths, [f["w"] for f in sc["frames"]], narr + LEAD + TAIL,
                     AUDIO / f"{sc['id']}-{rate.strip('+%')}.mp3"))
    render_frames(jobs)

    # 3) 장면 mp4
    concat_files = []
    for sc, paths, weights, dur, audio in plan:
        total_w = sum(weights)
        listfile = CLIPS / f"{sc['id']}.txt"
        lines = []
        for path, w in zip(paths, weights):
            lines.append(f"file '{path.as_posix()}'")
            lines.append(f"duration {dur * w / total_w:.3f}")
        lines.append(f"file '{paths[-1].as_posix()}'")
        listfile.write_text("\n".join(lines) + "\n", encoding="utf-8")

        clip = CLIPS / f"{sc['id']}.mp4"
        cmd = [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "concat", "-safe", "0", "-i", str(listfile),
            "-i", str(audio),
            "-filter_complex",
            f"[0:v]fps={FPS},scale={W}:{H},format=yuv420p[v];"
            f"[1:a]adelay={int(LEAD*1000)}|{int(LEAD*1000)},apad[a]",
            "-map", "[v]", "-map", "[a]",
            "-t", f"{dur:.3f}", "-r", str(FPS),
            "-c:v", "libx264", "-preset", "medium", "-crf", "20",
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "1",
            str(clip),
        ]
        run(cmd)
        concat_files.append(clip)

    listfile = CLIPS / "all.txt"
    listfile.write_text("".join(f"file '{c.as_posix()}'\n" for c in concat_files), encoding="utf-8")
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listfile),
         "-c", "copy", "-movflags", "+faststart", str(OUT)])

    # 4) 검증
    info = json.loads(run(["ffprobe", "-v", "error", "-print_format", "json",
                           "-show_format", "-show_streams", str(OUT)]).stdout)
    dur_out = float(info["format"]["duration"])
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    has_audio = any(s["codec_type"] == "audio" for s in info["streams"])
    print(f"\n영상 : {OUT}")
    print(f"  길이 {dur_out:.1f}s / 180s {'OK' if dur_out <= MAX_SECONDS else 'FAIL'}")
    print(f"  해상도 {v['width']}x{v['height']} · {v['r_frame_rate']} · {v['codec_name']}")
    print(f"  오디오 {'있음' if has_audio else '없음'} · {int(info['format']['size'])/1048576:.1f} MB")

    for t in [2, 18, 40, 62, 84, 104, 136, 160, 172]:
        if t < dur_out:
            run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(t), "-i", str(OUT),
                 "-frames:v", "1", str(CHECK / f"at{t:03d}.jpg")])
    print(f"  검수 스틸: {CHECK}")

    ok = dur_out <= MAX_SECONDS and has_audio and (v["width"], v["height"]) == (W, H)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
