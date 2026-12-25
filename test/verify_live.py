#!/usr/bin/env python3
"""진안 달력 라이브 검증 — https://calendar.jin-an.kr

검증: HTTP 200 · https 리다이렉트 · 보안 헤더 · 인증서 · data/events.json 로드 ·
      390×844 모바일 / 1280×800 데스크톱 · 기본 탭 축제·체험 · 탭 전환 동시 필터 ·
      상세 모달 · 신뢰도 섹션 · manifest · 서비스워커 ·
      스크린샷 3장(live_cal_mobile.png · live_cal_desktop.png · live_cal_all_tab.png)
"""
import json
import os
import ssl
import socket
import urllib.request
from datetime import datetime

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PREVIEW = os.path.join(ROOT, "preview")
os.makedirs(PREVIEW, exist_ok=True)

BASE = "https://calendar.jin-an.kr"
HOST = "calendar.jin-an.kr"


class T:
    def __init__(self):
        self.p = 0
        self.f = 0
        self.fails = []

    def ok(self, cond, msg):
        if cond:
            self.p += 1
        else:
            self.f += 1
            self.fails.append(msg)
            print("  FAIL:", msg)


t = T()


def http(url, method="GET", timeout=25):
    req = urllib.request.Request(url, method=method, headers={"User-Agent": "JinanCalendarVerify/1.0"})
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def check_http():
    print("== 1. HTTP · 헤더 · 인증서")
    op = urllib.request.build_opener(NoRedirect)
    try:
        op.open(urllib.request.Request(f"http://{HOST}/"), timeout=20)
        code, hdrs = 200, {}
    except urllib.error.HTTPError as e:
        code, hdrs = e.code, dict(e.headers)
    t.ok(code == 301 and "https://" in hdrs.get("Location", ""), f"http:// → 301 https ({code} {hdrs.get('Location')})")

    st, h, body = http(f"{BASE}/")
    t.ok(st == 200, f"https / → 200 ({st})")
    html = body.decode("utf-8", "ignore")
    t.ok("진안 달력" in html and 'id="cal-grid"' in html, "index.html 본문(진안 달력 · 달력 그리드)")
    t.ok(os.path.getsize(os.path.join(ROOT, "index.html")) == len(body), "라이브 index.html = 로컬 index.html 크기 일치")

    hl = {k.lower(): v for k, v in h.items()}
    csp = hl.get("content-security-policy", "")
    t.ok("default-src 'self'" in csp and "frame-ancestors 'none'" in csp, "CSP 헤더")
    t.ok("max-age=" in hl.get("strict-transport-security", ""), "HSTS 헤더")
    t.ok(hl.get("x-content-type-options") == "nosniff", "X-Content-Type-Options nosniff")
    t.ok(hl.get("x-frame-options") == "DENY", "X-Frame-Options DENY")
    t.ok("no-cache" in hl.get("cache-control", ""), f"index 캐시 no-cache ({hl.get('cache-control')})")

    st, h2, ev = http(f"{BASE}/data/events.json")
    t.ok(st == 200, "data/events.json 200")
    hl2 = {k.lower(): v for k, v in h2.items()}
    t.ok("no-store" in hl2.get("cache-control", ""), f"data/events.json no-store ({hl2.get('cache-control')})")
    data = json.loads(ev.decode("utf-8"))
    t.ok(data.get("total", 0) > 0 and len(data.get("events", [])) == data["total"], f"events.json total {data.get('total')}")
    cats = sorted({e["category"] for e in data["events"]})
    t.ok(cats == ["civic", "education", "festival"], f"3분류 존재 {cats}")
    local = json.load(open(os.path.join(ROOT, "data", "events.json"), encoding="utf-8"))
    t.ok(local.get("generated_at") == data.get("generated_at"), f"라이브 데이터 = 최신 수집본 ({data.get('generated_at')})")

    st, _, src = http(f"{BASE}/data/sources.json")
    t.ok(st == 200, "data/sources.json 200")
    sj = json.loads(src.decode("utf-8"))
    t.ok(len(sj.get("sources", [])) == 7, "sources.json 7곳")
    t.ok(sj.get("error_sources", 0) >= 1 and any(s["status"] == "error" for s in sj["sources"]),
         "실패 기관 정직 표기")

    st, h3, sw = http(f"{BASE}/sw.js")
    t.ok(st == 200 and b"jinan-calendar" in sw, "sw.js 200")
    t.ok("no-store" in {k.lower(): v for k, v in h3.items()}.get("cache-control", ""), "sw.js no-store")

    st, _, man = http(f"{BASE}/manifest.json")
    mj = json.loads(man.decode("utf-8"))
    t.ok(st == 200 and mj.get("name") == "진안 달력" and mj.get("display") == "standalone", "manifest.json")

    for p in ["/icon-192.png", "/icon-512.png", "/icon-maskable-512.png", "/apple-touch-icon.png", "/favicon-32.png"]:
        s, hh, b = http(f"{BASE}{p}")
        t.ok(s == 200 and b[:8] == b"\x89PNG\r\n\x1a\n", f"{p} 200 PNG")

    # 인증서 (TLS)
    ctx = ssl.create_default_context()
    with socket.create_connection((HOST, 443), timeout=20) as sock:
        with ctx.wrap_socket(sock, server_hostname=HOST) as ss:
            cert = ss.getpeercert()
    subj = dict(x[0] for x in cert["subject"])
    issuer = dict(x[0] for x in cert["issuer"])
    t.ok(subj.get("commonName") == HOST, f"인증서 CN={subj.get('commonName')}")
    t.ok("DigiCert" in issuer.get("organizationName", "") or "GeoTrust" in issuer.get("commonName", ""),
         f"인증서 발급자 {issuer}")
    not_after = datetime.strptime(cert["notAfter"], "%b %d %H:%M:%S %Y %Z")
    t.ok(not_after.year >= 2027, f"인증서 만료 {cert['notAfter']}")
    sans = cert.get("subjectAltName", ())
    t.ok(any(v == HOST for _, v in sans), f"SAN 에 {HOST} 포함 {sans}")


def check_browser(pw):
    print("== 2. 모바일 390×844 (라이브)")
    browser = pw.chromium.launch(headless=True)
    errs = []
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
    page = ctx.new_page()
    page.on("console", lambda m: errs.append("console: " + m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
    page.goto(BASE + "/", wait_until="networkidle")
    page.wait_for_selector("#app:not([hidden])")
    page.wait_for_timeout(400)

    t.ok(page.locator(".tab[aria-selected='true']").get_attribute("data-tab") == "festival", "기본 탭 = 축제·체험")
    t.ok(page.locator("#month-label").inner_text() == "2026년 12월", "첫 화면 2026년 12월")
    t.ok(page.locator('button.cell[data-date="2026-12-12"] .dots i').count() >= 1, "12일 축제 점 표시")
    sw = page.evaluate("document.documentElement.scrollWidth")
    cw = page.evaluate("document.documentElement.clientWidth")
    t.ok(sw <= cw, f"가로 넘침 0 ({sw} <= {cw})")
    t.ok("다가오는 일정" in page.locator("#panel-title").inner_text(), "하단 패널 제목")
    page.screenshot(path=os.path.join(PREVIEW, "live_cal_mobile.png"), full_page=False)

    # 탭 전환 → 점·카드 동시 필터
    page.click('.tab[data-tab="education"]')
    page.wait_for_timeout(200)
    t.ok(page.locator('button.cell[data-date="2026-12-17"] .dots i').count() >= 1, "교육 탭: 17일 점")
    t.ok(page.locator('button.cell[data-date="2026-12-13"] .dots i').count() == 0, "교육 탭: 13일(축제만) 점 없음")
    t.ok("지방소멸과 로컬창업" in page.locator("#day-cards").inner_text(), "교육 탭: 카드 동시 필터")

    page.click('.tab[data-tab="civic"]')
    page.wait_for_timeout(200)
    t.ok(page.locator('button.cell[data-date="2026-12-22"] .dots i').count() >= 1, "주민참여 탭: 22일 점")
    t.ok("주민자치 정책설명회" in page.locator("#day-cards").inner_text(), "주민참여 탭: 정책설명회 카드")

    page.click('.tab[data-tab="festival"]')
    page.wait_for_timeout(200)
    page.click('button.cell[data-date="2026-12-12"]')
    page.wait_for_timeout(200)
    t.ok("진안 겨울동화축제" in page.locator("#day-cards").inner_text(), "12일 날짜 탭 → 겨울동화축제 카드")
    page.locator("#day-cards .card").first.click()
    page.wait_for_selector("#modal:not([hidden])")
    page.wait_for_timeout(300)
    t.ok(page.locator("#modal-title").inner_text() == "진안 겨울동화축제", "모달 제목")
    t.ok("원문 확인 필요" in page.locator("#modal-badges").inner_text(), "모달 원문 확인 필요 배지")
    src_href = page.locator("#modal-src").get_attribute("href")
    t.ok(src_href.startswith("https://www.jinan.go.kr/board/view.jinan"), f"원문 보기 링크 {src_href[:60]}")
    t.ok(page.locator("#modal-share").is_visible(), "링크 공유 버튼")
    page.keyboard.press("Escape")

    t.ok(page.locator("#sources li").count() == 7, "수집 기관 7곳 표시")
    stext = page.locator("#sources").inner_text()
    t.ok("접속 오류" in stext and "성공" in stext, "성공/오류 정직 표시")
    t.ok("빠진 행사 제보" in page.locator(".trust").inner_text(), "제보 안내")
    sw_state = page.evaluate("navigator.serviceWorker.ready.then(r => r.active ? r.active.state : 'none')")
    t.ok(sw_state == "activated", f"서비스워커 activated ({sw_state})")
    t.ok(len(errs) == 0, f"모바일 콘솔/페이지 오류 0 ({errs[:2]})")
    ctx.close()

    print("== 3. PC 1280×800 (라이브)")
    errs2 = []
    ctx = browser.new_context(viewport={"width": 1280, "height": 800}, device_scale_factor=1)
    page = ctx.new_page()
    page.on("console", lambda m: errs2.append("console: " + m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errs2.append("pageerror: " + str(e)))
    page.goto(BASE + "/", wait_until="networkidle")
    page.wait_for_selector("#app:not([hidden])")
    page.wait_for_timeout(400)
    t.ok(page.locator(".tab[aria-selected='true']").get_attribute("data-tab") == "festival", "PC 기본 탭 = 축제·체험")
    t.ok(page.locator('button.cell[data-date="2026-12-12"] .names').is_visible(), "PC 12일 짧은 이름 표시")
    t.ok("겨울동화축제" in page.locator('button.cell[data-date="2026-12-12"] .names').inner_text(), "PC 이름 텍스트")
    sw = page.evaluate("document.documentElement.scrollWidth")
    cw = page.evaluate("document.documentElement.clientWidth")
    t.ok(sw <= cw, f"PC 가로 넘침 0 ({sw} <= {cw})")
    page.screenshot(path=os.path.join(PREVIEW, "live_cal_desktop.png"), full_page=False)

    # 전체 탭 + 목록까지 보이는 스크린샷
    page.click('.tab[data-tab="all"]')
    page.wait_for_timeout(250)
    t.ok(page.locator('button.cell[data-date="2026-12-23"] .names .nm').count() >= 2, "전체 탭: 23일 이름 2개 이상")
    page.screenshot(path=os.path.join(PREVIEW, "live_cal_all_tab.png"), full_page=False)

    # 목록 보기
    page.click('.seg button[data-view="list"]')
    page.wait_for_timeout(200)
    ltext = page.locator("#list-events").inner_text()
    t.ok("2026년 12월" in ltext and "2027년 1월" in ltext, "전체 탭 목록: 12월·1월 묶음")
    t.ok(page.locator("#list-events .card").count() == 17, f"전체 목록 17건 ({page.locator('#list-events .card').count()})")
    t.ok(len(errs2) == 0, f"PC 콘솔/페이지 오류 0 ({errs2[:2]})")
    ctx.close()

    browser.close()


def main():
    check_http()
    with sync_playwright() as pw:
        check_browser(pw)
    print("-" * 60)
    print(f"진안 달력 라이브 검증: {t.p} PASS / {t.f} FAIL")
    if t.fails:
        for f in t.fails:
            print("  -", f)
    return 0 if t.f == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
