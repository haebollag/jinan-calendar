#!/usr/bin/env python3
"""진안 달력 로컬 검증 — 로컬 HTTP 서버 + Playwright.

검증 항목
  · 데이터: events.json 3분류·원문 링크·needs_check, sources.json 6곳(전부 성공·오류 0곳)
  · 390×844 라이트/다크, 1280×800: 가로 넘침 0px, 콘솔/페이지 오류 0
  · 기본 탭 = 축제·체험 / 탭 전환 시 달력 점·이름과 카드 리스트 동시 필터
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

    # 기본 탭 = 축제·체험
    sel = page.evaluate("document.querySelector('.tab[aria-selected=\\\"true\\\"]').dataset.tab")
    t.ok(sel == "festival", f"[{label}] 기본 선택 탭 = 축제·체험 (실제 {sel})")
    t.ok(page.locator(".tab").count() == 4, f"[{label}] 탭 4개")
    t.ok(page.locator("#month-label").inner_text() == "2026년 12월", f"[{label}] 첫 화면 = 2026년 12월")

    page.screenshot(path=os.path.join(PREVIEW, shot), full_page=True)
    t.ok(len(errs) == 0, f"[{label}] 콘솔/페이지 오류 0 ({errs[:2]})")
    return page, errs


def sheet_visible(page):
    return page.locator("#day-sheet").is_visible()


def wait_sheet_closed(page):
    page.wait_for_timeout(420)
    return page.locator("#day-sheet").is_hidden()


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

        # 12월 22일: 기본(축제·체험) 탭에는 없어야 함
        t.ok(page.locator('button.cell[data-date="2026-12-22"] .dots i').count() == 0,
             "[mobile] 축제 탭에서 22일(주민참여)은 점 없음")

        # 탭 전환: 교육·강연
        page.click('.tab[data-tab="education"]')
        page.wait_for_timeout(150)
        t.ok(page.locator('button.cell[data-date="2026-12-17"] .dots i').count() >= 1, "[mobile] 교육 탭: 17일 점 있음")
        t.ok(page.locator('button.cell[data-date="2026-12-13"] .dots i').count() == 0, "[mobile] 교육 탭: 13일(축제만) 점 없음")
        cards_edu = page.locator("#day-cards .card").count()
        t.ok(cards_edu >= 1, f"[mobile] 교육 탭 하단 카드 {cards_edu}건")
        t.ok("지방소멸과 로컬창업" in page.locator("#day-cards").inner_text(), "[mobile] 교육 탭 카드에 지방소멸 특강")
        t.ok("겨울동화축제" not in page.locator("#day-cards").inner_text(), "[mobile] 교육 탭 카드에 축제 없음")

        # 주민참여 탭
        page.click('.tab[data-tab="civic"]')
        page.wait_for_timeout(150)
        t.ok(page.locator('button.cell[data-date="2026-12-22"] .dots i').count() >= 1, "[mobile] 주민참여 탭: 22일 점")
        t.ok("주민자치 정책설명회" in page.locator("#day-cards").inner_text(), "[mobile] 주민참여 카드에 정책설명회")

        # 전체 탭
        page.click('.tab[data-tab="all"]')
        page.wait_for_timeout(150)
        t.ok(page.locator('button.cell[data-date="2026-12-23"] .dots i').count() >= 2, "[mobile] 전체 탭: 23일 점 2개 이상")
        t.ok(page.locator('button.cell[data-date="2026-12-15"] .dots .more, button.cell[data-date="2026-12-15"] .dots i').count() >= 1,
             "[mobile] 전체 탭: 15일(교육+필요시) 점")

        # ── 날짜 클릭 → 즉시 강조 + 바텀시트 ───────────────
        page.click('.tab[data-tab="festival"]')
        page.wait_for_timeout(120)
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

        # 현재 탭 필터 기준: 교육 탭 12/15 시트 · 교육 탭에서 축제 날짜는 0건
        page.evaluate("window.scrollTo(0, 0)")
        page.click('.tab[data-tab="education"]')
        page.wait_for_timeout(150)
        page.click('button.cell[data-date="2026-12-15"]')
        page.wait_for_timeout(420)
        t.ok(page.locator("#sheet-title").inner_text() == "12월 15일 (화)", "[mobile] 교육 탭 15일 시트 제목")
        s15 = page.locator("#sheet-cards").inner_text()
        t.ok("2027년 새해농업인실용교육 교육생 모집" in s15, "[mobile] 15일 시트 카드 제목(연도 온전)")
        t.ok("교육·강연" in s15 and "원문 확인 필요" in s15, "[mobile] 15일 시트 배지")
        page.click("#sheet-close")
        wait_sheet_closed(page)
        page.click('button.cell[data-date="2026-12-23"]')
        page.wait_for_timeout(420)
        t.ok("이날 등록된 일정이 없어요." in page.locator("#sheet-cards").inner_text(), "[mobile] 현재 탭 기준: 교육 탭에서 23일(축제)은 0건")
        page.click("#sheet-close")
        wait_sheet_closed(page)

        # 목록 보기
        page.click('.tab[data-tab="festival"]')
        page.wait_for_timeout(120)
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

        # 탭 전환 → 달력 이름·리스트 동시 변화
        page.click('.tab[data-tab="education"]')
        page.wait_for_timeout(150)
        em15 = page.locator('button.cell[data-date="2026-12-15"] .names .nm em').first.inner_text()
        t.ok(em15 == "2027년 새해농업인실용교육…", f"[desktop] 12/15 짧은 제목 연도 온전 ({em15!r})")
        t.ok(not em15.startswith("년 "), "[desktop] 12/15 제목이 '년 새해…'로 잘리지 않음")
        page.screenshot(path=os.path.join(PREVIEW, "local_desktop_1215.png"), full_page=True)

        page.click('.tab[data-tab="civic"]')
        page.wait_for_timeout(150)
        t.ok(page.locator('button.cell[data-date="2026-12-22"] .names .nm').count() >= 1, "[desktop] 주민참여 탭: 22일 이름")
        t.ok(page.locator('button.cell[data-date="2026-12-12"] .names .nm').count() == 0, "[desktop] 주민참여 탭: 12일 이름 없음")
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

        # 전체 탭 → 달력·목록 모두에 12/15 제목, 스크린샷
        page.evaluate("window.scrollTo(0, 0)")
        page.click('.tab[data-tab="all"]')
        page.wait_for_timeout(150)
        em15_all = page.locator('button.cell[data-date="2026-12-15"] .names .nm em').first.inner_text()
        t.ok(em15_all.startswith("2027년 새해농업인실용교육"), f"[desktop] 전체 탭 12/15 제목 ({em15_all!r})")
        page.screenshot(path=os.path.join(PREVIEW, "local_desktop_all_tab.png"), full_page=True)
        t.ok(len(errs) == 0, f"[desktop] 최종 콘솔 오류 0 ({errs[:2]})")
        ctx.close()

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
