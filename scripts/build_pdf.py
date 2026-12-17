"""10쪽 설명서 PDF 빌더.

    python3 scripts/build_pdf.py

docs/설명서_source.html (A4 고정 레이아웃, section.page 10개) 를 Chromium 으로 인쇄해
docs/인계하는_비서_10쪽_설명서.pdf 를 만든다. 빌드 중에:

1. 페이지마다(정확히는 .page-body 박스마다) 내용이 넘치는지 실측한다.
2. 넘치면 그 페이지만 폰트 배율(--fs)을 낮춰 다시 재고, 넘치지 않는 가장 큰 배율을 쓴다.
3. PDF 를 만든 뒤 페이지 수가 10인지, 금지 표현이 들어갔는지 다시 확인한다.
4. 검수용 페이지 이미지(.pdfbuild/pages)를 남긴다.

외부 요청·유료 API 는 쓰지 않는다. Chromium 은 로컬에 설치된 것만 쓴다.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "docs" / "설명서_source.html"
OUT_PDF = ROOT / "docs" / "인계하는_비서_10쪽_설명서.pdf"
BUILD = ROOT / ".pdfbuild"
PAGES_PNG = BUILD / "pages"

EXPECTED_PAGES = 10
FONT_CANDIDATES = [
    Path.home() / ".fonts",
    Path("/workspace/.fonts"),
    Path("/usr/share/fonts/truetype/pretendard"),
    ROOT / "fonts",
]

# 8쪽 8.3 — 문서 어디에도 남으면 안 되는 표현(직접 쓴 형태)
FORBIDDEN = [
    "자동매매", "수익률", "승률", "적중률", "종목 추천", "매수 추천", "매도 추천",
    "투자 조언", "1:1 상담", "금감원 승인", "금감원 인증", "공식 인증",
    "완전 무인 운영", "수익 보장", "성과 보장", "구독자 수", "입금액", "전환율",
]


WEIGHTS = [("Regular", 400), ("Medium", 500), ("SemiBold", 600), ("Bold", 700), ("ExtraBold", 800)]


def font_css() -> str:
    """설치된 Pretendard 를 @font-face 로 직접 물린다(폰트 파일은 저장소에 넣지 않는다).

    Chromium 인쇄는 한글 글리프를 Type3(벡터 패스)로 적는다. 화면·인쇄 결과는 같고,
    글자 복사만 조금 불편해진다 — 대신 어떤 뷰어에서도 글꼴이 깨지지 않는다.
    """
    for d in FONT_CANDIDATES:
        otf = d / "Pretendard-Regular.otf"
        if not otf.exists():
            continue
        base = d.resolve().as_uri()
        return "\n".join(
            f'@font-face {{ font-family: "Pretendard"; font-weight: {weight}; font-style: normal; '
            f'src: url("{base}/Pretendard-{name}.otf") format("opentype"); }}'
            for name, weight in WEIGHTS
        )
    print("! Pretendard 를 찾지 못했다. 시스템 한글 글꼴로 대체한다.", file=sys.stderr)
    return ""


MEASURE_JS = """
() => {
  const out = [];
  document.querySelectorAll('section.page').forEach((page, i) => {
    const body = page.querySelector('.page-body');
    if (body) {
      out.push({i: i + 1, scroll: body.scrollHeight, client: body.clientHeight});
    } else {
      // 표지: 흐름에 놓인 마지막 블록의 아래끝과, 하단 고지(footer)의 위끝을 비교한다.
      const pageTop = page.getBoundingClientRect().top;
      const body = page.querySelector('.cover-body');
      const bottom = body.getBoundingClientRect().bottom - pageTop;
      const foot = page.querySelector('.cover-foot');
      const limit = foot ? foot.getBoundingClientRect().top - pageTop : page.clientHeight;
      out.push({i: i + 1, scroll: bottom, client: limit});
    }
  });
  return out;
}
"""


def measure(pg) -> list[dict]:
    return pg.evaluate(MEASURE_JS)


def fits(pg, page_no: int) -> bool:
    for row in measure(pg):
        if row["i"] == page_no:
            return row["scroll"] <= row["client"] + 0.5
    raise RuntimeError(f"page {page_no} not found")


def main() -> int:
    from playwright.sync_api import sync_playwright

    BUILD.mkdir(parents=True, exist_ok=True)
    PAGES_PNG.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/workspace/.pw-browsers")
    os.environ.setdefault(
        "LD_LIBRARY_PATH",
        "/workspace/.chromedeps/usr/lib/x86_64-linux-gnu:/workspace/.chromedeps/lib/x86_64-linux-gnu:"
        + os.environ.get("LD_LIBRARY_PATH", ""),
    )

    html = SOURCE.read_text(encoding="utf-8")
    html = html.replace("<style>", "<style>\n" + font_css() + "\n", 1)
    build_html = BUILD / "설명서.html"
    build_html.write_text(html, encoding="utf-8")

    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--no-sandbox", "--font-render-hinting=none"])
        pg = browser.new_page(viewport={"width": 1240, "height": 1754})
        pg.emulate_media(media="print")
        pg.goto(build_html.as_uri())
        pg.wait_for_timeout(400)

        # 페이지별 자동 배율: 넘치지 않는 가장 큰 --fs
        report = []
        for row in measure(pg):
            i = row["i"]
            sel = f"section.page:nth-of-type({i})"
            if row["scroll"] <= row["client"] + 0.5:
                report.append((i, 1.0, row["scroll"], row["client"], True))
                continue
            lo, hi, best = 0.70, 1.0, None
            for _ in range(9):
                mid = (lo + hi) / 2
                pg.evaluate(f"document.querySelector('{sel}').style.setProperty('--fs', '{mid:.4f}')")
                if fits(pg, i):
                    best = mid
                    lo = mid
                else:
                    hi = mid
            if best is None:
                print(f"! {i}쪽은 0.70 배율로도 넘친다", file=sys.stderr)
                best = 0.70
                pg.evaluate(f"document.querySelector('{sel}').style.setProperty('--fs', '0.70')")
            report.append((i, best, row["scroll"], row["client"], False))
            pg.evaluate(f"document.querySelector('{sel}').style.setProperty('--fs', '{best:.4f}')")

        pg.wait_for_timeout(300)
        final = measure(pg)
        overflow = [r for r in final if r["scroll"] > r["client"] + 0.5]

        pg.pdf(path=str(OUT_PDF), format="A4", print_background=True, prefer_css_page_size=True)
        browser.close()

    # ---- 검증 ----
    from pypdf import PdfReader

    reader = PdfReader(str(OUT_PDF))
    pages = len(reader.pages)
    text = "\n".join((page.extract_text() or "") for page in reader.pages)
    squashed = re.sub(r"\s+", "", text)
    hits = [w for w in FORBIDDEN if w.replace(" ", "") in squashed]

    print(f"PDF  : {OUT_PDF} ({pages}쪽)")
    for i, fs, scroll, client, was_fit in report:
        print(f"  p{i:02d}  배율 {fs:.2f}  높이 {scroll}/{client}px  {'적합' if was_fit else '축소'}")
    print(f"검증 : 페이지 {pages}/{EXPECTED_PAGES} {'OK' if pages == EXPECTED_PAGES else 'FAIL'}")
    print(f"검증 : 넘침 {len(overflow)}건 {'OK' if not overflow else 'FAIL'}")
    print(f"검증 : 금지 표현 {hits if hits else '없음'}")

    # ---- 검수용 이미지 ----
    try:
        import pypdfium2 as pdfium

        doc = pdfium.PdfDocument(str(OUT_PDF))
        for idx in range(len(doc)):
            bitmap = doc[idx].render(scale=1.7)
            bitmap.to_pil().save(PAGES_PNG / f"p{idx + 1:02d}.png")
        print(f"이미지: {PAGES_PNG} ({len(doc)}장)")
    except Exception as exc:  # 이미지 생성 실패는 PDF 산출물을 막지 않는다
        print(f"! 검수 이미지 생성 실패: {exc}", file=sys.stderr)

    return 0 if (pages == EXPECTED_PAGES and not overflow and not hits) else 1


if __name__ == "__main__":
    raise SystemExit(main())
