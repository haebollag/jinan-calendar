#!/usr/bin/env python3
"""진안 달력 로컬 검증 — 로컬 HTTP 서버 + Playwright.

검증 항목
  · 데이터: events.json 3분류·원문 링크·needs_check, sources.json 6곳(전부 성공·오류 0곳)
  · 390×844 라이트/다크, 1280×800: 가로 넘침 0px, 콘솔/페이지 오류 0
  · 기본 분류 = 축제·체험만 ON (전체 버튼 없음 · 3개 토글 칩 · aria-pressed)
  · 토글 칩 다중 선택: 2개·3개 동시 ON, 중복 선택 시 달력 점·이름과 카드 리스트 동시 필터
  · 마지막 1개 보호: 하나만 남았을 때 다시 누르면 꺼지지 않고 토스트+흔들림
  · 모바일 날짜 클릭 → 선택 칸 강조 + 아래에서 올라오는 바텀시트(애니메이션·현재 탭 기준)
      - 0건 날짜: "이날 등록된 일정이 없어요." + 다가오는 일정 보기
      - 시트 카드 클릭 → 상세 모달, 모달 닫으면 시트 유지, Escape로 시트만 닫힘
      - 닫기(✕ / 바깥 딤 / Escape) 후 달력 스크롤 위치 그대로
  · PC 날짜 클릭 → 선택 강조 + 아래 패널로 스크롤·하이라이트
  · PC 12/15 "2027년 새해농업인실용교육…" 앞 연도 잘림 없음
  · 달력/목록 전환, 월 이동, 오늘 버튼
  · manifest · 아이콘 5종 · 서비스워커 등록/활성
"""
import functools
import json
import re
import os
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PREVIEW = os.path.join(ROOT, "preview")
os.makedirs(PREVIEW, exist_ok=True)
PORT = 8137
BASE = f"http://127.0.0.1:{PORT}"

EVENTS = json.load(open(os.path.join(ROOT, "data", "events.json"), encoding="utf-8"))
SOURCES = json.load(open(os.path.join(ROOT, "data", "sources.json"), encoding="utf-8"))

EXPECTED_SOURCES = [
    "진안군청 공지사항", "진안군 농업기술센터", "진안군 청년센터 월랑",
    "진안문화원", "진안 반다비 체육센터", "국립진안고원산림치유원",
]


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def serve():
    h = functools.partial(Quiet, directory=ROOT)
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class T:
    def __init__(self):
        self.passed = 0
        self.failed = 0
        self.fails = []

    def ok(self, cond, msg):
        if cond:
            self.passed += 1
        else:
            self.failed += 1
            self.fails.append(msg)
            print("  FAIL:", msg)


t = T()


def check_data():
    print("== 1. 데이터 점검")
    evs = EVENTS["events"]
    t.ok(EVENTS["total"] == len(evs) and len(evs) > 0, "events.json total == len(events) > 0")
    cats = {e["category"] for e in evs}
    t.ok(cats == {"festival", "education", "civic"}, f"세 분류 모두 존재: {cats}")
    for e in evs:
        t.ok(bool(e.get("url", "").startswith("http")), f"url 있음: {e['title'][:20]}")
        t.ok(e["start"] <= e["end"], f"start<=end: {e['title'][:22]}")
        t.ok(bool(e.get("org")) and bool(e.get("source_name")), f"org/source_name: {e['title'][:22]}")
        t.ok(bool(e.get("host")) and bool(e.get("host_basis")), f"주최(host)·근거: {e['title'][:22]}")
        t.ok(bool(e.get("source_via")) and e.get("source_via_kind") in ("direct", "curation"),
             f"수집 경로(source_via): {e['title'][:22]}")
    youth_ev = [e for e in evs if e["source_id"] == "jinan_youth"]
    t.ok(len(youth_ev) >= 1 and all(e["source_via_kind"] == "curation" and e["source_via"] == "진안군 청년센터 월랑" for e in youth_ev),
         f"월랑 수집 {len(youth_ev)}건 curation(월랑 경유)")
    host_diff = [e for e in evs if e.get("host") and e["host"] != e["org"]]
    print(f"   주최가 게시판 기관과 다른 행사 {len(host_diff)}건:", [(e['host'], e['title'][:18]) for e in host_diff[:5]])
    t.ok(len(host_diff) >= 1, f"주최 분리된 행사 {len(host_diff)}건")
    t.ok(any(e.get("host") == "진안군가족센터" for e in evs), "가족센터 행사 → 주최 진안군가족센터")
    t.ok(not any(e.get("host") == "진안군 청년센터 월랑" for e in evs if e.get("source_id") != "jinan_youth"),
         "월랑이 아닌 출처에 월랑을 주최로 단정하지 않음")
    t.ok(any(e["needs_check"] for e in evs), "needs_check 항목이 최소 1건")
    t.ok(any(e["category"] == "festival" and e["start"].startswith("2026-12") for e in evs),
         "12월 축제·체험 항목 존재(기본 탭이 비지 않음)")
    t.ok(any(e["start"].startswith("2027-01") for e in evs), "2027년 1월 항목 존재(월 이동 검증용)")

    # 진안군청 공지사항에 올라온 가족센터 행사 글은 그대로 유지
    t.ok(any(e["source_name"] == "진안군청 공지사항" and "가족센터" in e["title"] for e in evs),
         "진안군청 공지의 가족센터 행사 글 유지")

    # 12/15 제목 원형 보존 (연도 잘림 없음)
    t.ok(any(e["start"] == "2026-12-15" and e["title"].startswith("2027년 새해농업인실용교육") for e in evs),
         "12/15 제목 '2027년 새해농업인실용교육…' 원형 존재")

    srcs = SOURCES["sources"]
    t.ok(len(srcs) == 6, f"sources.json 6곳 (실제 {len(srcs)})")
    t.ok(SOURCES["total_sources"] == 6 and SOURCES["ok_sources"] == 6 and SOURCES["error_sources"] == 0,
         f"sources.json 6곳 모두 성공·오류 0곳 ({SOURCES['ok_sources']}/{SOURCES['error_sources']})")
    names = [s["name"] for s in srcs]
    t.ok(names == EXPECTED_SOURCES, f"수집 기관 6곳 이름·순서 일치: {names}")
    t.ok(all(s["status"] == "ok" for s in srcs), "모든 기관 status ok")
    t.ok(not any("가족센터" in s["name"] for s in srcs), "수집 기관 목록에 가족센터 없음")
    for s in srcs:
        t.ok(bool(s.get("checked_at")), f"checked_at 있음: {s['short']}")

    # 진짜 데이터인지(예시 문구 없는지)
    blob = json.dumps(evs, ensure_ascii=False)
    for bad in ["예시", "샘플", "lorem", "테스트 행사"]:
        t.ok(bad not in blob, f"가짜·예시 문구 없음: {bad}")


def new_context(browser, w, h, scheme, perms=None):
    ctx = browser.new_context(viewport={"width": w, "height": h}, color_scheme=scheme, device_scale_factor=2 if w < 500 else 1)
    if perms:
        ctx.grant_permissions(perms)
    return ctx


def check_page(ctx, label, shot):
    page = ctx.new_page()
    errs = []
    page.on("console", lambda m: errs.append("console: " + m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
    page.goto(BASE + "/", wait_until="networkidle")
    page.wait_for_selector("#app:not([hidden])")
    page.wait_for_timeout(300)

    # 가로 넘침 0
    sw = page.evaluate("document.documentElement.scrollWidth")
    cw = page.evaluate("document.documentElement.clientWidth")
    t.ok(sw <= cw, f"[{label}] 가로 넘침 0px (scrollW {sw} <= clientW {cw})")

    # 분류 토글 칩 3개 (전체 버튼 없음) · 기본은 축제·체험만 ON
    on = page.evaluate("[...document.querySelectorAll('.tab[aria-pressed=\"true\"]')].map(b => b.dataset.tab)")
    t.ok(on == ["festival"], f"[{label}] 기본 켜진 칩 = 축제·체험만 (실제 {on})")
    t.ok(page.locator(".tab").count() == 3, f"[{label}] 토글 칩 3개")
    t.ok(page.locator(".tab[data-tab='all']").count() == 0, f"[{label}] 전체 버튼 없음")
    t.ok("전체" not in page.locator("#tabs-bar").inner_text(), f"[{label}] 상단에 '전체' 문구 없음")
    t.ok(page.locator(".tabs").get_attribute("role") == "group" and page.locator(".tab[role='tab']").count() == 0,
         f"[{label}] 탭 목록이 아닌 토글 그룹(role=group)")
    t.ok(page.locator(".tab[aria-pressed]").count() == 3, f"[{label}] 칩 3개 모두 aria-pressed 보유")
    chip_txt = [page.locator(f'.tab[data-tab="{k}"]').inner_text().strip() for k in ("festival", "education", "civic")]
    t.ok(chip_txt == ["축제·체험", "교육·강연", "주민참여"], f"[{label}] 칩 문구 3개 ({chip_txt})")
    t.ok(page.locator("#month-label").inner_text() == "2026년 12월", f"[{label}] 첫 화면 = 2026년 12월")

    # 진안 포털 돌아가기 링크
    pl = page.locator(".portal-link")
    t.ok(pl.count() == 1 and pl.is_visible(), f"[{label}] 상단 진안 포털 링크")
    t.ok(pl.get_attribute("href") == "https://jin-an.kr" and pl.get_attribute("target") is None, f"[{label}] 포털 링크 href·현재 창 이동")
    pbx = pl.bounding_box()
    wrap_x = page.evaluate("document.querySelector('.wrap').getBoundingClientRect().left")
    t.ok(pbx and pbx["height"] <= 30 and pbx["y"] < 40 and abs(pbx["x"] - wrap_x) < 30,
         f"[{label}] 포털 링크 슬림 상단 좌측 (h {round(pbx['height']) if pbx else None}, x {round(pbx['x']) if pbx else None})")
    t.ok(pl.evaluate("el => el.getBoundingClientRect().bottom <= document.querySelector('.hero').getBoundingClientRect().top + 1"), f"[{label}] 포털 링크는 헤더 위")

    page.screenshot(path=os.path.join(PREVIEW, shot), full_page=True)
    t.ok(len(errs) == 0, f"[{label}] 콘솔/페이지 오류 0 ({errs[:2]})")
    return page, errs


def sheet_visible(page):
    return page.locator("#day-sheet").is_visible()


def wait_sheet_closed(page):
    page.wait_for_timeout(420)
    return page.locator("#day-sheet").is_hidden()



def contrast_ratio(fg_css, bg_css):
    def lum(css):
        r, g, b = [float(x) / 255 for x in re.findall(r"[\d.]+", css)[:3]]
        def ch(c):
            return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
        return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)
    a, b = lum(fg_css), lum(bg_css)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def check_design(browser):
    """A안 · 산뜻한 화이트 미니멀 리디자인 검증 (390×844 라이트/다크 · 1280×800)."""
    print("== 5. A안 화이트 미니멀 디자인")
    from urllib.parse import urljoin  # noqa: F401

    # ── 모바일 라이트 390×844 ─────────────────────────────
    ctx = new_context(browser, 390, 844, "light")
    page = ctx.new_page()
    errs = []
    page.on("console", lambda m: errs.append("console: " + m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
    page.goto(BASE + "/", wait_until="networkidle")
    page.wait_for_selector("#app:not([hidden])")
    page.wait_for_timeout(300)

    cs = page.evaluate("""() => {
      const g = s => getComputedStyle(document.querySelector(s));
      return {bodyBg: g('body').backgroundColor, bodyInk: g('body').color,
              cardBg: g('.cal-card').backgroundColor, cardLine: g('.cal-card').borderTopColor,
              tabFont: g('body').fontFamily};
    }""")
    t.ok(cs["bodyBg"] == "rgb(247, 248, 250)", f"[design] 라이트 배경 #F7F8FA ({cs['bodyBg']})")
    t.ok(cs["bodyInk"] == "rgb(25, 31, 40)", f"[design] 라이트 본문 #191F28 ({cs['bodyInk']})")
    t.ok(cs["cardBg"] == "rgb(255, 255, 255)", f"[design] 라이트 카드 #FFFFFF ({cs['cardBg']})")
    t.ok(cs["cardLine"] == "rgb(233, 236, 240)", f"[design] 라이트 테두리 #E9ECF0 ({cs['cardLine']})")
    t.ok("Pretendard" in cs["tabFont"] and "Apple SD Gothic Neo" in cs["tabFont"], f"[design] 산세리프 폰트 스택 ({cs['tabFont'][:60]})")

    hero = page.evaluate("""() => {
      const h = document.querySelector('.hero').getBoundingClientRect();
      const c = document.querySelector('#today-btn').getBoundingClientRect();
      return {h1: document.querySelector('.hero h1').textContent.trim(),
              sub: document.querySelector('.hero .sub').textContent.trim(),
              chip: document.querySelector('#today-chip').textContent.trim(),
              h: Math.round(h.height), sameRow: Math.abs((c.top + c.height/2) - (h.top + h.height/2)) <= 2};
    }""")
    t.ok(hero["h1"] == "진안 달력" and hero["sub"] == "축제·교육·모임", f"[design] 헤더 제목·부제 ({hero['h1']} / {hero['sub']})")
    t.ok(hero["chip"] == "오늘", f"[design] 헤더 '오늘' 칩 ({hero['chip']!r})")
    t.ok(hero["h"] <= 42 and hero["sameRow"], f"[design] 헤더 1줄 ({hero['h']}px, sameRow={hero['sameRow']})")

    tabs = page.evaluate("""() => {
      const on = document.querySelector('.tab[aria-pressed="true"]');
      const off = document.querySelector('.tab[aria-pressed="false"]');
      const s = getComputedStyle(on);
      const so = getComputedStyle(off);
      const dots = {};
      for (const k of ['festival','education','civic']) dots[k] = getComputedStyle(document.querySelector(`.tab[data-tab="${k}"] .dot`)).backgroundColor;
      const rs = [...document.querySelectorAll('.tab')].map(b => b.getBoundingClientRect());
      return {bg: s.backgroundColor, color: s.color, offBg: so.backgroundColor, offColor: so.color,
              onDotOpacity: getComputedStyle(on.querySelector('.dot')).opacity,
              offDotOpacity: getComputedStyle(off.querySelector('.dot')).opacity,
              trackBg: getComputedStyle(document.querySelector('.tabs')).backgroundColor,
              dots,
              oneRow: Math.max(...rs.map(r=>r.top)) - Math.min(...rs.map(r=>r.top)) <= 1,
              inView: rs.every(r => r.left >= 0 && r.right <= 390)};
    }""")
    t.ok(tabs["bg"] == "rgb(25, 31, 40)" and tabs["color"] == "rgb(255, 255, 255)", f"[design] 켜진 칩 #191F28 솔리드 + 흰 글씨 ({tabs['bg']} / {tabs['color']})")
    t.ok(tabs["offBg"] in ("rgba(0, 0, 0, 0)", "transparent") and tabs["offColor"] == "rgb(107, 118, 132)",
         f"[design] 꺼진 칩 투명 배경 + 회색 글씨 ({tabs['offBg']} / {tabs['offColor']})")
    t.ok(tabs["onDotOpacity"] == "1" and float(tabs["offDotOpacity"]) <= 0.4,
         f"[design] 꺼진 칩 점 흐림 {tabs['offDotOpacity']} · 켜진 칩 점 또렷 {tabs['onDotOpacity']}")
    cr_on = contrast_ratio(tabs["color"], tabs["bg"])
    cr_off = contrast_ratio(tabs["offColor"], tabs["trackBg"])
    t.ok(cr_on >= 7, f"[design] 켜진 칩 글자 대비 {cr_on:.1f}:1 (>= 7)")
    t.ok(cr_off >= 3, f"[design] 꺼진 칩 글자 대비 {cr_off:.1f}:1 (>= 3)")
    t.ok(tabs["dots"] == {"festival": "rgb(240, 90, 40)", "education": "rgb(22, 163, 74)", "civic": "rgb(37, 99, 235)"}, f"[design] 칩 색 점 3색 ({tabs['dots']})")
    t.ok(tabs["oneRow"] and tabs["inView"], "[design] 분류 토글 칩 3개 1줄 · 화면 안에 맞음")

    bar = page.evaluate("""() => {
      const nav = document.querySelector('.month-nav').getBoundingClientRect();
      const seg = document.querySelector('.seg').getBoundingClientRect();
      return {sameRow: Math.abs((nav.top + nav.height/2) - (seg.top + seg.height/2)) <= 2,
              h: Math.round(document.querySelector('.toolbar').getBoundingClientRect().height),
              label: document.querySelector('#month-label').textContent.trim()};
    }""")
    t.ok(bar["sameRow"] and bar["label"] == "2026년 12월", f"[design] 툴바 1줄: '< 2026년 12월 >' 와 '달력|목록' 같은 줄 ({bar['label']})")
    t.ok(bar["h"] <= 40, f"[design] 툴바 1줄 높이 {bar['h']}px")

    cells = page.evaluate("""() => {
      const cs = [...document.querySelectorAll('#cal-grid .cell')];
      const hs = cs.map(c => Math.round(c.getBoundingClientRect().height * 10) / 10);
      const c12 = document.querySelector('button.cell[data-date="2026-12-12"]');
      const r = el => { const b = el.getBoundingClientRect(); return {cx: b.left + b.width/2, cy: b.top + b.height/2, top: b.top, bottom: b.bottom, w: b.width, h: b.height}; };
      const d = c12.querySelector('.dnum'), dots = c12.querySelector('.dots');
      const rd = r(d), rdots = r(dots), rc = r(c12);
      return {uniq: [...new Set(hs)], count: cs.length,
              cell: rc, dnum: rd, dots: rdots,
              dotSize: c12.querySelector('.dots i').getBoundingClientRect().width,
              contentCenterOffset: Math.abs(((rd.top + rdots.bottom) / 2) - rc.cy)};
    }""")
    t.ok(len(cells["uniq"]) == 1 and cells["count"] == 35, f"[design] 모바일 모든 날짜 칸 높이 동일 ({cells['uniq']} · {cells['count']}칸)")
    t.ok(abs(cells["dnum"]["cx"] - cells["cell"]["cx"]) <= 1 and abs(cells["dots"]["cx"] - cells["cell"]["cx"]) <= 1,
         f"[design] 날짜 숫자·점 가로 중앙 정렬 (cell {cells['cell']['cx']:.1f} / num {cells['dnum']['cx']:.1f} / dots {cells['dots']['cx']:.1f})")
    t.ok(cells["contentCenterOffset"] <= 1.5, f"[design] 날짜 숫자·점 세로 중앙 정렬 (offset {cells['contentCenterOffset']:.1f}px)")
    t.ok(abs(cells["dotSize"] - 6) <= 0.1, f"[design] 날짜 점 6px ({cells['dotSize']})")

    today = page.evaluate("""() => {
      const c = document.querySelector('button.cell.today');
      const d = c.querySelector('.dnum');
      const rd = d.getBoundingClientRect(), rc = c.getBoundingClientRect();
      const sd = getComputedStyle(d), sc = getComputedStyle(c);
      return {cls: c.className, w: rd.width, h: rd.height, radius: sd.borderRadius, bg: sd.backgroundColor, color: sd.color, weight: sd.fontWeight,
              cellBg: sc.backgroundColor, cellBorder: sc.borderTopColor,
              aligns: Math.abs((rd.left + rd.width/2) - (rc.left + rc.width/2)) <= 1};
    }""")
    t.ok("today" in today["cls"] and today["w"] == 30 and today["h"] == 30 and today["radius"] == "50%",
         f"[design] 오늘 = 날짜 숫자만 30×30 원형 배지 ({today['w']}×{today['h']} {today['radius']})")
    t.ok(today["bg"] == "rgb(238, 241, 245)" and today["color"] == "rgb(25, 31, 40)" and int(today["weight"]) >= 700,
         f"[design] 오늘 배지 연한 회색 + 굵은 숫자 ({today['bg']} / {today['color']} / {today['weight']})")
    t.ok(today["cellBg"] in ("rgba(0, 0, 0, 0)", "transparent") and today["cellBorder"] == "rgba(0, 0, 0, 0)",
         f"[design] 오늘 칸의 큰 배경 박스 삭제 (cell bg {today['cellBg']})")
    t.ok(today["aligns"], "[design] 오늘 배지 가로 중앙 정렬")

    def sel_metrics(p, date):
        return p.evaluate("""(d) => {
          const c = document.querySelector(`button.cell[data-date="${d}"]`);
          const n = c.querySelector('.dnum'); const s = getComputedStyle(n), sc = getComputedStyle(c);
          const b = n.getBoundingClientRect();
          const dot = c.querySelector('.dots i');
          return {cls: c.className, color: s.color, bg: s.backgroundColor, w: b.width, h: b.height, radius: s.borderRadius, weight: s.fontWeight,
                  cellBg: sc.backgroundColor, dots: c.querySelectorAll('.dots i').length,
                  dotBg: dot ? getComputedStyle(dot).backgroundColor : null};
        }""", date)

    # 토요일 12일 선택 → 원형 솔리드 배지 + 흰 글씨 고대비 (요일 색에 묻히지 않음)
    page.click('button.cell[data-date="2026-12-12"]')
    page.wait_for_timeout(420)
    m12 = sel_metrics(page, "2026-12-12")
    cr12 = contrast_ratio(m12["color"], m12["bg"]) if m12["bg"].startswith("rgb(") else 0
    t.ok(m12["color"] == "rgb(255, 255, 255)" and m12["bg"] == "rgb(25, 31, 40)",
         f"[design] 토요일 12일 선택 숫자색 #FFFFFF / 배지 #191F28 ({m12['color']} / {m12['bg']})")
    t.ok(cr12 >= 7, f"[design] 선택 날짜 글자 대비 {cr12:.1f}:1 (>= 7)")
    t.ok(m12["w"] == 32 and m12["h"] == 32 and m12["radius"] == "50%" and int(m12["weight"]) >= 800,
         f"[design] 선택 배지 32×32 원형 · 굵은 글씨 ({m12['w']}×{m12['h']} {m12['radius']} {m12['weight']})")
    t.ok(m12["cellBg"] == "rgb(233, 237, 242)", f"[design] 선택 칸 옅은 강조 배경 ({m12['cellBg']})")
    t.ok(m12["dots"] >= 1 and m12["dotBg"] == "rgb(240, 90, 40)", f"[design] 선택 상태에서도 분류 색 점 또렷 ({m12['dots']}개 {m12['dotBg']})")
    page.screenshot(path=os.path.join(PREVIEW, "local_mobile_selected_sat.png"))

    # 일요일 13일 · 오늘도 선택 시 흰 글씨 유지
    page.keyboard.press("Escape")
    t.ok(wait_sheet_closed(page), "[design] 선택 검증용 시트 닫힘")
    for sel, date, label in [('button.cell[data-date="2026-12-13"]', "2026-12-13", "일요일 13일"), ('button.cell.today', None, "오늘")]:
        page.click(sel)
        page.wait_for_timeout(420)
        if date:
            m = sel_metrics(page, date)
        else:
            m = page.evaluate("""() => {
              const c = document.querySelector('button.cell.today'); const d = c.querySelector('.dnum');
              const s = getComputedStyle(d); const r = d.getBoundingClientRect();
              return {w: r.width, h: r.height, color: s.color, bg: s.backgroundColor};
            }""")
        t.ok(m["color"] == "rgb(255, 255, 255)" and m["bg"] == "rgb(25, 31, 40)" and m["w"] == 32 and m["h"] == 32,
             f"[design] {label} 선택도 #FFFFFF 원형 배지 ({m['color']} / {m['bg']})")
        page.keyboard.press("Escape")
        wait_sheet_closed(page)

    t.ok(len(errs) == 0, f"[design] 모바일 라이트 콘솔 오류 0 ({errs[:2]})")
    ctx.close()

    # ── 모바일 다크 390×844 ───────────────────────────────
    ctx = new_context(browser, 390, 844, "dark")
    page = ctx.new_page()
    errs = []
    page.on("console", lambda m: errs.append("console: " + m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
    page.goto(BASE + "/", wait_until="networkidle")
    page.wait_for_selector("#app:not([hidden])")
    page.wait_for_timeout(300)
    dk = page.evaluate("""() => {
      const g = s => getComputedStyle(document.querySelector(s));
      const on = document.querySelector('.tab[aria-pressed="true"]');
      const off = document.querySelector('.tab[aria-pressed="false"]');
      const td = document.querySelector('button.cell.today .dnum');
      return {bodyBg: g('body').backgroundColor, bodyInk: g('body').color, cardBg: g('.cal-card').backgroundColor,
              line: g('.cal-card').borderTopColor, tabBg: getComputedStyle(on).backgroundColor, tabColor: getComputedStyle(on).color,
              offColor: getComputedStyle(off).color,
              todayBg: getComputedStyle(td).backgroundColor,
              heights: [...new Set([...document.querySelectorAll('#cal-grid .cell')].map(c=>Math.round(c.getBoundingClientRect().height*10)/10))]};
    }""")
    t.ok(dk["bodyBg"] == "rgb(16, 18, 22)", f"[design-dark] 배경 #101216 ({dk['bodyBg']})")
    t.ok(dk["cardBg"] == "rgb(25, 28, 34)", f"[design-dark] 카드 #191C22 ({dk['cardBg']})")
    t.ok(dk["line"] == "rgb(39, 43, 51)", f"[design-dark] 테두리 #272B33 ({dk['line']})")
    t.ok(dk["bodyInk"] == "rgb(242, 244, 247)", f"[design-dark] 본문 #F2F4F7 ({dk['bodyInk']})")
    t.ok(dk["tabBg"] == "rgb(242, 244, 247)" and dk["tabColor"] == "rgb(16, 18, 22)", f"[design-dark] 켜진 칩 #F2F4F7 + 어두운 글씨 ({dk['tabBg']} / {dk['tabColor']})")
    t.ok(dk["offColor"] == "rgb(154, 161, 172)", f"[design-dark] 꺼진 칩 회색 글씨 ({dk['offColor']})")
    t.ok(dk["todayBg"] == "rgb(36, 41, 51)", f"[design-dark] 오늘 원형 배지 어두운 회색 ({dk['todayBg']})")
    t.ok(len(dk["heights"]) == 1, f"[design-dark] 모든 날짜 칸 높이 동일 ({dk['heights']})")

    page.click('button.cell[data-date="2026-12-12"]')
    page.wait_for_timeout(420)
    dm = sel_metrics(page, "2026-12-12")
    crm = contrast_ratio(dm["color"], dm["bg"]) if dm["bg"].startswith("rgb(") else 0
    t.ok(dm["color"] == "rgb(16, 18, 22)" and dm["bg"] == "rgb(242, 244, 247)" and dm["w"] == 32 and dm["h"] == 32,
         f"[design-dark] 토요일 12일 선택 = 밝은 원형 배지 + 어두운 글씨 ({dm['color']} / {dm['bg']})")
    t.ok(crm >= 7, f"[design-dark] 선택 날짜 글자 대비 {crm:.1f}:1 (>= 7)")
    page.screenshot(path=os.path.join(PREVIEW, "local_mobile_dark_selected.png"))
    page.keyboard.press("Escape")
    wait_sheet_closed(page)
    sw = page.evaluate("document.documentElement.scrollWidth"); cw = page.evaluate("document.documentElement.clientWidth")
    t.ok(sw <= cw, f"[design-dark] 가로 넘침 0px ({sw} <= {cw})")
    t.ok(len(errs) == 0, f"[design-dark] 콘솔 오류 0 ({errs[:2]})")
    ctx.close()

    # ── PC 1280×800 ──────────────────────────────────────
    ctx = new_context(browser, 1280, 800, "light")
    page = ctx.new_page()
    errs = []
    page.on("console", lambda m: errs.append("console: " + m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
    page.goto(BASE + "/", wait_until="networkidle")
    page.wait_for_selector("#app:not([hidden])")
    page.wait_for_timeout(300)
    pc = page.evaluate("""() => {
      const hs = [...new Set([...document.querySelectorAll('#cal-grid .cell')].map(c=>Math.round(c.getBoundingClientRect().height*10)/10))];
      const td = document.querySelector('button.cell.today .dnum').getBoundingClientRect();
      const card = document.querySelector('.cal-card').getBoundingClientRect();
      const nav = document.querySelector('.month-nav').getBoundingClientRect();
      const seg = document.querySelector('.seg').getBoundingClientRect();
      const tabs = [...document.querySelectorAll('.tab')].map(b=>b.getBoundingClientRect());
      const on = document.querySelector('.tab[aria-pressed="true"]');
      return {heights: hs, todayW: td.width, todayH: td.height, cardBottom: Math.round(card.bottom),
              toolbarSameRow: Math.abs((nav.top + nav.height/2) - (seg.top + seg.height/2)) <= 2,
              tabsOneRow: Math.max(...tabs.map(r=>r.top)) - Math.min(...tabs.map(r=>r.top)) <= 1,
              onTab: on.dataset.tab, tabsCount: tabs.length,
              offTabColor: getComputedStyle(document.querySelector('.tab[aria-pressed="false"]')).color};
    }""")
    t.ok(len(pc["heights"]) == 1, f"[design-pc] 모든 날짜 칸 높이 동일 ({pc['heights']})")
    t.ok(pc["todayW"] == 30 and pc["todayH"] == 30, f"[design-pc] 오늘 원형 배지 30×30 ({pc['todayW']}×{pc['todayH']})")
    t.ok(pc["cardBottom"] <= 800, f"[design-pc] 첫 화면에 달력 전체 표시 (달력 하단 {pc['cardBottom']}px <= 800)")
    t.ok(pc["toolbarSameRow"] and pc["tabsOneRow"], "[design-pc] 툴바·칩 각각 1줄")
    t.ok(pc["tabsCount"] == 3 and pc["onTab"] == "festival" and pc["offTabColor"] == "rgb(107, 118, 132)",
         f"[design-pc] 토글 칩 3개 · 기본 축제만 ON · 꺼진 칩 회색 ({pc['tabsCount']} / {pc['onTab']} / {pc['offTabColor']})")
    t.ok(page.locator('button.cell[data-date="2026-12-12"] .names').is_visible(), "[design-pc] PC 이름줄 표시")
    t.ok(page.locator('button.cell[data-date="2026-12-12"] .dots').is_hidden(), "[design-pc] PC에서는 점 숨김")

    page.click('button.cell[data-date="2026-12-12"]')
    page.wait_for_timeout(700)
    pm = sel_metrics(page, "2026-12-12")
    t.ok(pm["color"] == "rgb(255, 255, 255)" and pm["bg"] == "rgb(25, 31, 40)" and pm["w"] == 32 and pm["h"] == 32,
         f"[design-pc] 선택 12일 원형 배지 #191F28 + 흰 글씨 ({pm['color']} / {pm['bg']})")
    t.ok(pm["cellBg"] == "rgb(233, 237, 242)", f"[design-pc] 선택 칸 강조 배경 ({pm['cellBg']})")
    t.ok("selected" in pm["cls"], "[design-pc] PC 선택 강조 클래스")
    page.screenshot(path=os.path.join(PREVIEW, "local_desktop_a_selected.png"))
    sw = page.evaluate("document.documentElement.scrollWidth"); cw = page.evaluate("document.documentElement.clientWidth")
    t.ok(sw <= cw, f"[design-pc] 가로 넘침 0px ({sw} <= {cw})")
    t.ok(len(errs) == 0, f"[design-pc] 콘솔 오류 0 ({errs[:2]})")
    ctx.close()


def check_hosts(browser):
    """주최·운영 기관 vs 수집 경로(월랑 경유) 분리 표기 검증."""
    print("== 6. 주최·수집 경로 분리 (월랑 경유)")
    ctx = new_context(browser, 390, 844, "light")
    page = ctx.new_page()
    errs = []
    page.on("console", lambda m: errs.append("console: " + m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
    page.goto(BASE + "/", wait_until="networkidle")
    page.wait_for_selector("#app:not([hidden])")
    page.wait_for_timeout(250)

    # 12/16 (주민참여 칩 켜기: 축제+주민참여) — 진안군 청년센터 월랑 수집 글
    page.click('.tab[data-tab="civic"]')
    page.wait_for_timeout(150)
    page.click('button.cell[data-date="2026-12-16"]')
    page.wait_for_timeout(420)
    t.ok(sheet_visible(page), "[host] 16일 바텀시트 열림")
    ycard = page.locator('#sheet-cards .card:has-text("진안군 청년협의체")').first
    ytxt = ycard.inner_text()
    t.ok("주최 진안군 청년센터 월랑" in ytxt, f"[host] 월랑 글 카드 주최 표시 ({ytxt.replace(chr(10), ' | ')[:70]})")
    t.ok("월랑 경유" in ytxt, "[host] 월랑 글 카드 '월랑 경유' 태그")
    ycard.click()
    page.wait_for_selector("#modal:not([hidden])")
    page.wait_for_timeout(200)
    mt = page.locator("#modal").inner_text()
    t.ok("주최" in mt and "진안군 청년센터 월랑" in mt, "[host] 모달 주최 행")
    t.ok("수집 경로" in mt and "월랑 경유" in mt, "[host] 모달 수집 경로 · 월랑 경유")
    page.screenshot(path=os.path.join(PREVIEW, "local_mobile_modal_host_youth.png"))
    page.keyboard.press("Escape")
    page.wait_for_timeout(150)
    page.click("#sheet-close")
    page.wait_for_timeout(420)

    # 12/23 — 주민참여 칩 끄기(축제만 남김) → 진안군청 공지에 올라온 가족센터 행사 (주최 ≠ 게시판 기관)
    page.click('.tab[data-tab="civic"]')
    page.wait_for_timeout(150)
    on = page.evaluate("[...document.querySelectorAll('.tab[aria-pressed=\"true\"]')].map(b => b.dataset.tab)")
    t.ok(on == ["festival"], f"[host] 주민참여 칩 끄면 축제만 ON ({on})")
    page.click('button.cell[data-date="2026-12-23"]')
    page.wait_for_timeout(420)
    t.ok(sheet_visible(page), "[host] 23일 바텀시트 열림")
    fcard = page.locator('#sheet-cards .card:has-text("크리스마스케익")').first
    ftxt = fcard.inner_text()
    t.ok("주최 진안군가족센터" in ftxt, f"[host] 가족센터 카드 주최 표시 ({ftxt.replace(chr(10), ' | ')[:70]})")
    t.ok("월랑 경유" not in ftxt, "[host] 가족센터 카드에는 월랑 경유 없음")
    fcard.click()
    page.wait_for_selector("#modal:not([hidden])")
    page.wait_for_timeout(200)
    mt2 = page.locator("#modal").inner_text()
    t.ok("주최" in mt2 and "진안군가족센터" in mt2, "[host] 모달 주최=진안군가족센터")
    t.ok("수집 경로" in mt2 and "진안군청 공지사항" in mt2, "[host] 모달 수집 경로=진안군청 공지사항")
    t.ok("원문 본문" in mt2 or "원문 제목" in mt2, "[host] 주최 판별 근거 표시")
    page.screenshot(path=os.path.join(PREVIEW, "local_mobile_modal_host_family.png"))
    page.keyboard.press("Escape")
    page.wait_for_timeout(150)
    page.click("#sheet-close")
    page.wait_for_timeout(420)
    ovx = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
    t.ok(ovx <= 0, f"[host] 가로 넘침 0px ({ovx})")
    t.ok(len(errs) == 0, f"[host] 콘솔 오류 0 ({errs[:2]})")
    ctx.close()


def main():
    srv = serve()
    check_data()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)

        # ── 390×844 라이트 ─────────────────────────────
        print("== 2. 모바일 390×844 라이트")
        ctx = new_context(browser, 390, 844, "light", ["clipboard-read", "clipboard-write"])
        page, errs = check_page(ctx, "mobile-light", "local_mobile_light.png")

        # 달력 점: 12월 12일(겨울동화축제)에 점이 있어야
        dots12 = page.locator('button.cell[data-date="2026-12-12"] .dots i').count()
        t.ok(dots12 >= 1, f"[mobile] 12일 축제 점 표시 ({dots12})")
        t.ok(page.locator('button.cell[data-date="2026-12-12"] .dots').is_visible(), "[mobile] 모바일은 점(dots) 표시")
        t.ok(not page.locator('button.cell[data-date="2026-12-12"] .names').is_visible(), "[mobile] 모바일에서 이름줄 숨김")
        t.ok(page.locator("#day-sheet").is_hidden(), "[mobile] 첫 화면 바텀시트 닫힘")

        # 12월 22일: 기본(축제·체험만)에는 없어야 함
        t.ok(page.locator('button.cell[data-date="2026-12-22"] .dots i').count() == 0,
             "[mobile] 축제만 켜짐: 22일(주민참여)은 점 없음")

        # ── 다중 선택 토글 칩: 축제·체험 + 교육·강연 ──
        page.click('.tab[data-tab="education"]')
        page.wait_for_timeout(150)
        on = page.evaluate("[...document.querySelectorAll('.tab[aria-pressed=\"true\"]')].map(b => b.dataset.tab)")
        t.ok(on == ["festival", "education"], f"[mobile] 축제+교육 두 개 동시 ON ({on})")
        t.ok(page.locator('.tab[data-tab="festival"]').get_attribute("aria-pressed") == "true"
             and page.locator('.tab[data-tab="education"]').get_attribute("aria-pressed") == "true"
             and page.locator('.tab[data-tab="civic"]').get_attribute("aria-pressed") == "false",
             "[mobile] aria-pressed=true/true/false")
        t.ok(page.locator('button.cell[data-date="2026-12-17"] .dots i').count() >= 1, "[mobile] 축제+교육: 17일(교육) 점 있음")
        t.ok(page.locator('button.cell[data-date="2026-12-13"] .dots i').count() >= 1, "[mobile] 축제+교육: 13일(축제) 점도 유지")
        both = page.locator("#day-cards").inner_text()
        t.ok("지방소멸과 로컬창업" in both and "진안 겨울동화축제" in both,
             "[mobile] 축제+교육: 아래 일정 리스트에 두 분류 모두")
        page.screenshot(path=os.path.join(PREVIEW, "local_mobile_multiselect.png"))

        # 축제를 끄면 교육만 남는다
        page.click('.tab[data-tab="festival"]')
        page.wait_for_timeout(150)
        on = page.evaluate("[...document.querySelectorAll('.tab[aria-pressed=\"true\"]')].map(b => b.dataset.tab)")
        t.ok(on == ["education"], f"[mobile] 축제 끄면 교육만 ON ({on})")
        t.ok(page.locator('button.cell[data-date="2026-12-17"] .dots i').count() >= 1, "[mobile] 교육만: 17일 점 있음")
        t.ok(page.locator('button.cell[data-date="2026-12-13"] .dots i').count() == 0, "[mobile] 교육만: 13일(축제) 점 없음")
        cards_edu = page.locator("#day-cards .card").count()
        t.ok(cards_edu >= 1, f"[mobile] 교육만: 하단 카드 {cards_edu}건")
        t.ok("지방소멸과 로컬창업" in page.locator("#day-cards").inner_text(), "[mobile] 교육만: 카드에 지방소멸 특강")
        t.ok("겨울동화축제" not in page.locator("#day-cards").inner_text(), "[mobile] 교육만: 카드에 축제 없음")

        # 마지막 1개 보호: 교육만 남은 상태에서 다시 누르면 꺼지지 않음 + 토스트 + 흔들림
        page.click('.tab[data-tab="education"]')
        page.wait_for_timeout(120)
        t.ok(page.locator('.tab[data-tab="education"]').get_attribute("aria-pressed") == "true",
             "[mobile] 마지막 1개는 꺼지지 않음")
        t.ok(page.locator("#toast").is_visible() and "최소 1개" in page.locator("#toast").inner_text(),
             f"[mobile] 마지막 1개 보호 토스트 ({page.locator('#toast').inner_text()})")
        t.ok("shake" in (page.locator('.tab[data-tab="education"]').get_attribute("class") or ""),
             "[mobile] 마지막 1개 칩 흔들림 피드백")
        t.ok(page.locator('button.cell[data-date="2026-12-17"] .dots i').count() >= 1, "[mobile] 막힌 뒤에도 교육 점 유지")
        page.wait_for_timeout(420)

        # 주민참여 켜기 → 교육+주민참여
        page.click('.tab[data-tab="civic"]')
        page.wait_for_timeout(150)
        on = page.evaluate("[...document.querySelectorAll('.tab[aria-pressed=\"true\"]')].map(b => b.dataset.tab)")
        t.ok(on == ["education", "civic"], f"[mobile] 교육+주민참여 두 개 ON ({on})")
        t.ok(page.locator('button.cell[data-date="2026-12-22"] .dots i').count() >= 1, "[mobile] 교육+주민참여: 22일 점")
        t.ok("주민자치 정책설명회" in page.locator("#day-cards").inner_text(), "[mobile] 주민참여 카드에 정책설명회")

        # 3개 전부 ON (= 실질적 전체)
        page.click('.tab[data-tab="festival"]')
        page.wait_for_timeout(150)
        on = page.evaluate("[...document.querySelectorAll('.tab[aria-pressed=\"true\"]')].map(b => b.dataset.tab)")
        t.ok(on == ["festival", "education", "civic"], f"[mobile] 3개 전부 ON ({on})")
        t.ok(page.locator('button.cell[data-date="2026-12-23"] .dots i').count() >= 2, "[mobile] 3개 ON: 23일 점 2개 이상")
        t.ok(page.locator('button.cell[data-date="2026-12-15"] .dots .more, button.cell[data-date="2026-12-15"] .dots i').count() >= 1,
             "[mobile] 3개 ON: 15일(교육) 점")
        t.ok(page.locator('button.cell[data-date="2026-12-22"] .dots i').count() >= 1, "[mobile] 3개 ON: 22일(주민참여) 점")

        # 다시 축제만으로 되돌리기 (이후 바텀시트 검증은 축제만 기준)
        page.click('.tab[data-tab="education"]')
        page.wait_for_timeout(100)
        page.click('.tab[data-tab="civic"]')
        page.wait_for_timeout(150)
        on = page.evaluate("[...document.querySelectorAll('.tab[aria-pressed=\"true\"]')].map(b => b.dataset.tab)")
        t.ok(on == ["festival"], f"[mobile] 축제만으로 되돌림 ({on})")
        t.ok(page.locator('button.cell[data-date="2026-12-22"] .dots i').count() == 0, "[mobile] 축제만 복귀: 22일 점 없음")

        # ── 날짜 클릭 → 즉시 강조 + 바텀시트 ───────────────
        page.evaluate("window.scrollTo(0, 140)")
        page.wait_for_timeout(120)
        scroll_before = page.evaluate("window.scrollY")

        page.click('button.cell[data-date="2026-12-23"]')
        page.wait_for_timeout(60)
        # 즉시 선택 칸 강조 (바텀시트 애니메이션 시작 시점)
        t.ok(page.locator('button.cell[data-date="2026-12-23"]').evaluate("el => el.classList.contains('selected')"),
             "[mobile] 날짜 클릭 즉시 해당 칸 selected 클래스")
        sel_bg = page.locator('button.cell[data-date="2026-12-23"]').evaluate("el => getComputedStyle(el).backgroundColor")
        t.ok(sel_bg not in ("rgba(0, 0, 0, 0)", "transparent"), f"[mobile] 선택 칸 진하게 강조 배경 ({sel_bg})")
        t.ok(sheet_visible(page), "[mobile] 날짜 클릭 → 바텀시트 열림")
        t.ok(page.locator("#day-sheet.is-open").count() == 1, "[mobile] 바텀시트 is-open 클래스")
        trans = page.locator("#day-sheet .sheet-panel").evaluate(
            "el => { const s = getComputedStyle(el); return s.transitionProperty + '|' + s.transitionDuration; }")
        t.ok("transform" in trans and "0.28s" in trans, f"[mobile] 바텀시트 transform 전환 애니메이션 ({trans})")
        page.wait_for_timeout(400)
        t.ok(page.locator("#day-sheet .sheet-panel").evaluate("el => getComputedStyle(el).transform") in ("none", "matrix(1, 0, 0, 1, 0, 0)"),
             "[mobile] 애니메이션 끝나면 시트 제자리")
        box = page.locator("#day-sheet .sheet-panel").bounding_box()
        t.ok(box and abs((box["y"] + box["height"]) - 844) <= 1.5, f"[mobile] 시트가 화면 아래에 붙음 (bottom {box['y'] + box['height'] if box else None})")
        t.ok(box and box["y"] > 200 and box["height"] <= 844 * 0.67, f"[mobile] 시트 높이 66vh 이하 (top {box['y']:.0f}, h {box['height']:.0f})")
        t.ok(page.locator("#sheet-title").inner_text() == "12월 23일 (수)", f"[mobile] 시트 제목 ({page.locator('#sheet-title').inner_text()})")
        t.ok(page.locator("#sheet-count").inner_text() == "2건", "[mobile] 시트 건수 2건")
        t.ok(page.locator("#sheet-cards .card").count() == 2, f"[mobile] 23일 축제 카드 2건 ({page.locator('#sheet-cards .card').count()})")
        stext = page.locator("#sheet-cards").inner_text()
        t.ok("로컬푸드" in stext and "크리스마스케익" in stext, "[mobile] 시트 카드 내용")
        t.ok("축제·체험" in stext, "[mobile] 시트 카드 분류 배지")
        t.ok(page.locator("#sheet-cards .card .meta").first.inner_text().strip() != "", "[mobile] 시트 카드 시간/장소 줄")
        page.screenshot(path=os.path.join(PREVIEW, "local_mobile_sheet.png"))

        # ✕ 닫기 → 시트만 닫히고 스크롤 유지
        page.click("#sheet-close")
        t.ok(wait_sheet_closed(page), "[mobile] ✕로 바텀시트 닫힘")
        t.ok(page.evaluate("window.scrollY") == scroll_before, f"[mobile] ✕ 닫기 후 스크롤 위치 유지 ({page.evaluate('window.scrollY')} == {scroll_before})")
        t.ok(page.locator("#modal").is_hidden(), "[mobile] 바텀시트만 닫힘(모달 아님)")
        t.ok(page.locator(".cell.selected").count() == 0, "[mobile] 닫으면 선택 강조 해제")

        # 다시 다른 날짜 → 단번에 열림 (연달아 비교)
        page.click('button.cell[data-date="2026-12-12"]')
        page.wait_for_timeout(420)
        t.ok(sheet_visible(page), "[mobile] 닫은 뒤 다른 날짜 바로 클릭 → 다시 열림")
        t.ok(page.locator("#sheet-title").inner_text() == "12월 12일 (토)", f"[mobile] 12일 시트 제목 ({page.locator('#sheet-title').inner_text()})")
        card12 = page.locator("#sheet-cards .card").first
        t.ok(card12.count() == 1, "[mobile] 12일 카드 1건")
        c12 = card12.inner_text()
        t.ok("진안 겨울동화축제" in c12, "[mobile] 12일 카드 제목")
        t.ok("원문 확인 필요" in c12, "[mobile] 12일 카드 원문 확인 필요 배지")
        t.ok("축제·체험" in c12, "[mobile] 12일 카드 분류 배지")
        t.ok(page.locator("#sheet-cards .card .meta .place").count() >= 1, "[mobile] 12일 카드 장소 줄")

        # 시트 카드 클릭 → 기존 상세 모달
        card12.click()
        page.wait_for_selector("#modal:not([hidden])")
        page.wait_for_timeout(200)
        mtext = page.locator("#modal").inner_text()
        t.ok(page.locator("#modal-title").inner_text() == "진안 겨울동화축제", "[mobile] 모달 제목")
        t.ok("원문 확인 필요" in page.locator("#modal-badges").inner_text(), "[mobile] 모달 원문 확인 필요 배지")
        t.ok("축제·체험" in page.locator("#modal-badges").inner_text(), "[mobile] 모달 분류 배지")
        t.ok("12월 12일" in page.locator("#modal-when").inner_text(), "[mobile] 모달 일시")
        t.ok("마이산" in mtext, "[mobile] 모달 장소")
        t.ok("진안군청" in mtext, "[mobile] 모달 기관명")
        href = page.locator("#modal-src").get_attribute("href")
        t.ok(href.startswith("https://www.jinan.go.kr/board/view.jinan"), f"[mobile] 원문 보기 링크 ({href[:50]}…)")
        t.ok(page.locator("#modal-src").inner_text().strip().startswith("원문 보기"), "[mobile] 원문 보기 버튼 문구")
        t.ok(page.locator("#modal-share").is_visible(), "[mobile] 링크 공유 버튼")
        page.screenshot(path=os.path.join(PREVIEW, "local_mobile_modal.png"))
        # 공유 버튼 → 토스트
        page.click("#modal-share")
        page.wait_for_timeout(300)
        t.ok(page.locator("#toast").is_visible() and "복사" in page.locator("#toast").inner_text(), "[mobile] 공유 시 링크 복사 안내")
        # ESC 1번 → 모달만 닫히고 시트 유지
        page.keyboard.press("Escape")
        page.wait_for_timeout(150)
        t.ok(page.locator("#modal").is_hidden(), "[mobile] ESC로 모달 닫힘")
        t.ok(sheet_visible(page) and page.locator("#day-sheet.is-open").count() == 1, "[mobile] 모달 닫아도 바텀시트는 그대로")
        t.ok(page.locator("#sheet-cards .card").count() == 1, "[mobile] 시트 카드 유지")
        # ESC 2번 → 시트만 닫힘, 스크롤 유지
        page.keyboard.press("Escape")
        t.ok(wait_sheet_closed(page), "[mobile] ESC로 바텀시트 닫힘")
        t.ok(page.evaluate("window.scrollY") == scroll_before, "[mobile] ESC 닫기 후 스크롤 위치 유지")

        # 바깥 딤 영역 클릭 → 닫힘
        page.click('button.cell[data-date="2026-12-23"]')
        page.wait_for_timeout(420)
        t.ok(sheet_visible(page), "[mobile] 23일 다시 열림")
        page.mouse.click(195, 30)
        t.ok(wait_sheet_closed(page), "[mobile] 바깥 딤 클릭으로 바텀시트 닫힘")
        t.ok(page.evaluate("window.scrollY") == scroll_before, "[mobile] 딤 닫기 후 스크롤 위치 유지")

        # 0건 날짜 → 안내 + 다가오는 일정 보기
        page.click('button.cell[data-date="2026-12-24"]')
        page.wait_for_timeout(420)
        t.ok(sheet_visible(page), "[mobile] 0건 날짜에도 바텀시트 열림")
        t.ok(page.locator("#sheet-title").inner_text() == "12월 24일 (목)", f"[mobile] 0건 날짜 제목 ({page.locator('#sheet-title').inner_text()})")
        t.ok("이날 등록된 일정이 없어요." in page.locator("#sheet-cards").inner_text(), "[mobile] 0건 안내 문구")
        up_btn = page.locator("#sheet-upcoming")
        t.ok(up_btn.is_visible() and up_btn.inner_text() == "다가오는 일정 보기", "[mobile] 다가오는 일정 보기 버튼")
        page.screenshot(path=os.path.join(PREVIEW, "local_mobile_sheet_empty.png"))
        up_btn.click()
        page.wait_for_timeout(700)
        t.ok(page.locator("#day-sheet").is_hidden(), "[mobile] 다가오는 일정 보기 → 시트 닫힘")
        t.ok(page.locator("#panel-title").inner_text() == "다가오는 일정", "[mobile] 하단 패널 다가오는 일정")
        pbox = page.locator("#day-panel").bounding_box()
        t.ok(pbox and pbox["y"] < 220, f"[mobile] 패널로 스크롤됨 (panel y {pbox['y'] if pbox else None})")
        t.ok(page.locator("#day-panel.flash").count() == 1, "[mobile] 패널 하이라이트")
        t.ok(page.locator("#day-cards .card").count() >= 1, "[mobile] 다가오는 일정 카드 표시")

        # 칩 필터 기준: 교육만 켠 상태에서 12/15 시트 · 교육만에서 축제 날짜는 0건
        page.evaluate("window.scrollTo(0, 0)")
        page.click('.tab[data-tab="education"]')   # 축제+교육
        page.wait_for_timeout(100)
        page.click('.tab[data-tab="festival"]')   # 축제 끄기 → 교육만
        page.wait_for_timeout(150)
        on = page.evaluate("[...document.querySelectorAll('.tab[aria-pressed=\"true\"]')].map(b => b.dataset.tab)")
        t.ok(on == ["education"], f"[mobile] 시트 검증 전 교육만 ON ({on})")
        page.click('button.cell[data-date="2026-12-15"]')
        page.wait_for_timeout(420)
        t.ok(page.locator("#sheet-title").inner_text() == "12월 15일 (화)", "[mobile] 교육만 15일 시트 제목")
        s15 = page.locator("#sheet-cards").inner_text()
        t.ok("2027년 새해농업인실용교육 교육생 모집" in s15, "[mobile] 15일 시트 카드 제목(연도 온전)")
        t.ok("교육·강연" in s15 and "원문 확인 필요" in s15, "[mobile] 15일 시트 배지")
        page.click("#sheet-close")
        wait_sheet_closed(page)
        page.click('button.cell[data-date="2026-12-23"]')
        page.wait_for_timeout(420)
        t.ok("이날 등록된 일정이 없어요." in page.locator("#sheet-cards").inner_text(), "[mobile] 교육만: 23일(축제)은 0건")
        page.click("#sheet-close")
        wait_sheet_closed(page)

        # 목록 보기 — 축제만으로 되돌림
        page.evaluate("window.scrollTo(0, 0)")
        page.click('.tab[data-tab="festival"]')
        page.wait_for_timeout(100)
        page.click('.tab[data-tab="education"]')
        page.wait_for_timeout(120)
        on = page.evaluate("[...document.querySelectorAll('.tab[aria-pressed=\"true\"]')].map(b => b.dataset.tab)")
        t.ok(on == ["festival"], f"[mobile] 목록 검증 전 축제만 ON ({on})")
        page.click('.seg button[data-view="list"]')
        page.wait_for_timeout(150)
        t.ok(page.locator("#list-view").is_visible() and page.locator("#calendar-view").is_hidden(), "[mobile] 목록 보기 전환")
        ltext = page.locator("#list-events").inner_text()
        t.ok("2026년 12월" in ltext and "2027년 1월" in ltext, "[mobile] 목록 월 묶음")
        t.ok("진안 겨울동화축제" in ltext and "주민자치 정책설명회" not in ltext, "[mobile] 목록도 탭 필터 적용(축제만)")
        t.ok(page.locator("#list-events .card").count() == 10, f"[mobile] 목록 카드 10건 ({page.locator('#list-events .card').count()})")
        page.screenshot(path=os.path.join(PREVIEW, "local_mobile_list.png"), full_page=True)

        # 월 이동(목록 → 달력으로 돌아와서)
        page.click('.seg button[data-view="calendar"]')
        page.wait_for_timeout(120)
        page.click("#next-month")
        page.wait_for_timeout(150)
        t.ok(page.locator("#month-label").inner_text() == "2027년 1월", "[mobile] 다음 달 → 2027년 1월")
        t.ok(page.locator('button.cell[data-date="2027-01-04"] .dots i').count() >= 1, "[mobile] 1월 4일 온수풀 점")
        page.click('button.cell[data-date="2027-01-04"]')
        page.wait_for_timeout(420)
        t.ok(sheet_visible(page) and "온수풀" in page.locator("#sheet-cards").inner_text(), "[mobile] 1/4 시트 카드 온수풀")
        t.ok(page.locator("#sheet-title").inner_text().startswith("2027년 1월 4일"), f"[mobile] 해 넘어가는 날짜는 연도 표시 ({page.locator('#sheet-title').inner_text()})")
        page.click("#sheet-close")
        wait_sheet_closed(page)
        page.click("#today-btn")
        page.wait_for_timeout(350)
        t.ok(page.locator("#month-label").inner_text() == "2026년 12월", "[mobile] 오늘 버튼 → 2026년 12월")

        # 신뢰도 섹션 — 6개 기관
        t.ok(page.locator("#sources li").count() == 6, f"[mobile] 수집 기관 6곳 표시 ({page.locator('#sources li').count()})")
        stext2 = page.locator("#sources").inner_text()
        t.ok("진안군가족센터" not in stext2 and "가족센터" not in stext2, "[mobile] 신뢰도 목록에 가족센터 없음")
        for nm in EXPECTED_SOURCES:
            t.ok(nm in stext2, f"[mobile] 신뢰도 목록에 '{nm}'")
        t.ok("접속 오류" not in stext2, "[mobile] 접속 오류 없음(오류 0곳)")
        t.ok(stext2.count("성공") == 6, f"[mobile] 6곳 모두 성공 표시 ({stext2.count('성공')})")
        t.ok("6곳" in page.locator(".trust .lead").inner_text(), "[mobile] 신뢰도 안내 '6곳'")
        t.ok("빠진 행사 제보" in page.locator(".trust").inner_text(), "[mobile] 제보 안내 문구")
        t.ok("마지막 확인" in page.locator("#checked-at").inner_text(), "[mobile] 마지막 확인 시각")

        # 서비스워커 · manifest
        sw_state = page.evaluate("navigator.serviceWorker.getRegistration().then(r => r ? (r.active ? r.active.state : 'no-active') : 'none')")
        page.wait_for_timeout(500)
        sw_state2 = page.evaluate("navigator.serviceWorker.ready.then(r => r.active ? r.active.state : 'none')")
        t.ok(sw_state2 == "activated", f"[mobile] 서비스워커 activated ({sw_state2})")
        man = page.evaluate("fetch('/manifest.json').then(r => r.json())")
        t.ok(man.get("name") == "진안 달력" and man.get("display") == "standalone", "[mobile] manifest 이름/표시")
        t.ok(len(man.get("icons", [])) == 3, "[mobile] manifest 아이콘 3종")
        icos = page.evaluate("Promise.all(['/icon-192.png','/icon-512.png','/icon-maskable-512.png','/apple-touch-icon.png','/favicon-32.png'].map(u => fetch(u).then(r => r.status)))")
        t.ok(all(s == 200 for s in icos), f"[mobile] 아이콘 5종 200 ({icos})")

        t.ok(len(errs) == 0, f"[mobile-light] 최종 콘솔 오류 0 ({errs[:2]})")
        ctx.close()

        # ── 390×844 다크 ───────────────────────────────
        print("== 3. 모바일 390×844 다크")
        ctx = new_context(browser, 390, 844, "dark")
        page, errs = check_page(ctx, "mobile-dark", "local_mobile_dark.png")
        bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
        ink = page.evaluate("getComputedStyle(document.body).color")
        t.ok(bg != "rgb(246, 239, 226)", f"[dark] 다크 배경 적용 ({bg}) / 글자 {ink}")
        page.click('button.cell[data-date="2026-12-12"]')
        page.wait_for_timeout(420)
        t.ok(sheet_visible(page), "[dark] 바텀시트 열림")
        sbg = page.locator("#day-sheet .sheet-panel").evaluate("el => getComputedStyle(el).backgroundColor")
        t.ok(sbg != "rgb(255, 253, 248)", f"[dark] 다크 시트 배경 ({sbg})")
        t.ok("진안 겨울동화축제" in page.locator("#sheet-cards").inner_text(), "[dark] 시트 카드 내용")
        page.screenshot(path=os.path.join(PREVIEW, "local_mobile_dark_sheet.png"))
        page.keyboard.press("Escape")
        t.ok(wait_sheet_closed(page), "[dark] ESC로 바텀시트 닫힘")
        t.ok(len(errs) == 0, f"[dark] 콘솔 오류 0 ({errs[:2]})")
        ctx.close()

        # ── 1280×800 ──────────────────────────────────
        print("== 4. PC 1280×800")
        ctx = new_context(browser, 1280, 800, "light")
        page, errs = check_page(ctx, "desktop", "local_desktop.png")
        names12 = page.locator('button.cell[data-date="2026-12-12"] .names .nm').count()
        t.ok(names12 >= 1, f"[desktop] 12일 짧은 이름 표시 ({names12})")
        t.ok(page.locator('button.cell[data-date="2026-12-12"] .names').is_visible(), "[desktop] PC는 이름줄 표시")
        t.ok("겨울동화축제" in page.locator('button.cell[data-date="2026-12-12"] .names').inner_text(), "[desktop] 이름 텍스트")
        t.ok(page.locator('button.cell[data-date="2026-12-23"] .names .nm').count() == 2, "[desktop] 23일 이름 2개")

        # 다중 선택: 축제·체험(기본) + 교육·강연 → 달력 이름·리스트 동시 변화
        page.click('.tab[data-tab="education"]')
        page.wait_for_timeout(150)
        on = page.evaluate("[...document.querySelectorAll('.tab[aria-pressed=\"true\"]')].map(b => b.dataset.tab)")
        t.ok(on == ["festival", "education"], f"[desktop] 축제+교육 ON ({on})")
        t.ok(page.locator('button.cell[data-date="2026-12-12"] .names .nm').count() >= 1, "[desktop] 축제+교육: 12일(축제) 이름 유지")
        em15 = page.locator('button.cell[data-date="2026-12-15"] .names .nm em').first.inner_text()
        t.ok(em15 == "2027년 새해농업인실용교육…", f"[desktop] 12/15 짧은 제목 연도 온전 ({em15!r})")
        t.ok(not em15.startswith("년 "), "[desktop] 12/15 제목이 '년 새해…'로 잘리지 않음")
        t.ok(page.locator('button.cell[data-date="2026-12-17"] .names .nm').count() >= 1, "[desktop] 축제+교육: 17일(교육) 이름 표시")
        t.ok("지방소멸과 로컬창업" in page.locator("#day-cards").inner_text()
             and "진안 겨울동화축제" in page.locator("#day-cards").inner_text(), "[desktop] 축제+교육: 리스트에도 두 분류")
        page.screenshot(path=os.path.join(PREVIEW, "local_desktop_1215.png"), full_page=True)

        # 축제를 끄면 교육만
        page.click('.tab[data-tab="festival"]')
        page.wait_for_timeout(150)
        on = page.evaluate("[...document.querySelectorAll('.tab[aria-pressed=\"true\"]')].map(b => b.dataset.tab)")
        t.ok(on == ["education"], f"[desktop] 축제 끄면 교육만 ON ({on})")
        t.ok(page.locator('button.cell[data-date="2026-12-12"] .names .nm').count() == 0, "[desktop] 교육만: 12일(축제) 이름 없음")
        t.ok("지방소멸과 로컬창업" in page.locator("#day-cards").inner_text(), "[desktop] 교육만: 리스트도 함께 필터")

        # 주민참여 켜기 → 교육+주민참여
        page.click('.tab[data-tab="civic"]')
        page.wait_for_timeout(150)
        on = page.evaluate("[...document.querySelectorAll('.tab[aria-pressed=\"true\"]')].map(b => b.dataset.tab)")
        t.ok(on == ["education", "civic"], f"[desktop] 교육+주민참여 ON ({on})")
        t.ok(page.locator('button.cell[data-date="2026-12-22"] .names .nm').count() >= 1, "[desktop] 교육+주민참여: 22일 이름")
        t.ok(page.locator('button.cell[data-date="2026-12-23"] .names .nm').count() == 0, "[desktop] 교육+주민참여: 축제 23일 이름 없음")
        t.ok("주민자치 정책설명회" in page.locator("#day-cards").inner_text(), "[desktop] 주민참여 카드 리스트도 함께 필터")

        # PC 날짜 클릭 → 선택 강조 + 아래 패널로 스크롤·하이라이트
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_timeout(100)
        page.click('button.cell[data-date="2026-12-22"]')
        page.wait_for_timeout(700)
        t.ok(page.locator('button.cell[data-date="2026-12-22"]').evaluate("el => el.classList.contains('selected')"), "[desktop] 날짜 클릭 → 선택 강조")
        t.ok(page.locator("#day-sheet").is_hidden(), "[desktop] PC에서는 바텀시트 대신 아래 패널")
        t.ok(page.locator("#panel-title").inner_text() == "12월 22일 (화)", f"[desktop] 패널 제목 그날짜 ({page.locator('#panel-title').inner_text()})")
        t.ok(page.locator("#day-panel.flash").count() == 1, "[desktop] 패널 하이라이트 클래스")
        pbox = page.locator("#day-panel").bounding_box()
        t.ok(pbox and pbox["y"] < 240, f"[desktop] 아래 패널로 스크롤됨 (panel y {pbox['y'] if pbox else None})")
        t.ok(page.evaluate("window.scrollY") > 50, f"[desktop] 실제 스크롤 이동 ({page.evaluate('window.scrollY')})")
        page.screenshot(path=os.path.join(PREVIEW, "local_desktop_day_panel.png"))

        # PC 모달
        page.locator('#day-cards .card:has-text("주민자치 정책설명회")').first.click()
        page.wait_for_selector("#modal:not([hidden])")
        t.ok(page.locator("#modal-title").inner_text() == "주민자치 정책설명회", "[desktop] 모달 제목")
        t.ok("진안 문화의 집" in page.locator("#modal").inner_text(), "[desktop] 모달 장소")
        page.screenshot(path=os.path.join(PREVIEW, "local_desktop_modal.png"))
        page.keyboard.press("Escape")
        page.wait_for_timeout(100)
        t.ok(page.locator("#modal").is_hidden(), "[desktop] ESC로 모달 닫힘")

        # 3개 전부 ON (= 실질적 전체) → 달력·목록 모두에 모든 분류, 스크린샷
        page.evaluate("window.scrollTo(0, 0)")
        page.click('.tab[data-tab="festival"]')
        page.wait_for_timeout(150)
        on = page.evaluate("[...document.querySelectorAll('.tab[aria-pressed=\"true\"]')].map(b => b.dataset.tab)")
        t.ok(on == ["festival", "education", "civic"], f"[desktop] 3개 전부 ON ({on})")
        t.ok(page.locator('button.cell[data-date="2026-12-23"] .names .nm').count() == 2, "[desktop] 3개 ON: 23일 이름 2개")
        em15_all = page.locator('button.cell[data-date="2026-12-15"] .names .nm em').first.inner_text()
        t.ok(em15_all.startswith("2027년 새해농업인실용교육"), f"[desktop] 3개 ON 12/15 제목 ({em15_all!r})")
        page.screenshot(path=os.path.join(PREVIEW, "local_desktop_all_tab.png"), full_page=True)

        # PC 마지막 1개 보호: 하나씩 끄다 마지막 하나는 못 끔
        page.click('.tab[data-tab="education"]'); page.wait_for_timeout(100)
        page.click('.tab[data-tab="civic"]'); page.wait_for_timeout(100)
        page.click('.tab[data-tab="festival"]'); page.wait_for_timeout(120)
        t.ok(page.locator(".tab[aria-pressed='true']").count() == 1
             and page.locator('.tab[data-tab="festival"]').get_attribute("aria-pressed") == "true",
             "[desktop] 마지막 1개 보호: 축제 칩 꺼지지 않음")
        t.ok(page.locator("#toast").is_visible() and "최소 1개" in page.locator("#toast").inner_text(),
             "[desktop] 마지막 1개 보호 토스트")
        t.ok(len(errs) == 0, f"[desktop] 최종 콘솔 오류 0 ({errs[:2]})")
        ctx.close()

        check_design(browser)
        check_hosts(browser)

        browser.close()
    srv.shutdown()

    print("-" * 60)
    print(f"진안 달력 로컬 검증: {t.passed} PASS / {t.failed} FAIL")
    if t.fails:
        for f in t.fails:
            print("  -", f)
    return 0 if t.failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
