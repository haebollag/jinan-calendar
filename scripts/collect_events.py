#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
진안 달력(calendar.jin-an.kr) 자동 수집기 — 비용 0원 순수 Python.

진안 곳곳 6개 기관의 공개 게시판을 하루 1회 읽어
  - data/events.json   : 다가오는(이번 달 포함) 행사 목록
  - data/sources.json  : 기관별 성공/실패·건수·마지막 확인 시각
을 만든다.

원칙
  * 가짜·예시 데이터 금지: 실제로 지금 긁힌 글만 담는다.
  * 본문에 일시가 없으면(포스터만 있는 글) needs_check=true 로 표시하고 게시일을 기준일로 쓴다.
  * 한 기관이 실패해도 전체가 죽지 않는다(try/except). 실패는 sources.json 에 그대로 남긴다.
  * 0건이거나 오류 기관이 너무 많으면 exit 1 (GitHub Actions 실패 → 관리자 알림).

라이브러리: requests, beautifulsoup4 (둘 다 경량·무료).
"""
from __future__ import annotations

import json
import re
import sys
import time
import difflib
import traceback
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

# --------------------------------------------------------------------------- #
# 기준 시각 · 경로
# --------------------------------------------------------------------------- #
KST = timezone(timedelta(hours=9))
NOW = datetime.now(KST)
TODAY = NOW.date()
# 달력에 담는 범위: 이번 달 1일 ~ 지금부터 6개월 뒤
WINDOW_START = TODAY.replace(day=1)
WINDOW_END = TODAY + timedelta(days=183)

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
EVENTS_PATH = DATA_DIR / "events.json"
SOURCES_PATH = DATA_DIR / "sources.json"

USER_AGENT = "JinanCalendarBot/1.0 (+https://calendar.jin-an.kr; Jinan event calendar collector)"
HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8",
}
TIMEOUT = 25
ERROR_THRESHOLD = 3  # 오류 기관이 이 수 이상이면 '많다'고 판단해 실패 처리

# --------------------------------------------------------------------------- #
# 수집 대상 6곳
# --------------------------------------------------------------------------- #
SOURCES = [
    {
        "id": "jinan_gov",
        "name": "진안군청 공지사항",
        "short": "진안군청",
        "org": "진안군청",
        "url": "https://www.jinan.go.kr/board/list.jinan?boardId=BBS_0000026&menuCd=DOM_000000107001001000",
        "priority": 1,
    },
    {
        "id": "jinan_farm",
        "name": "진안군 농업기술센터",
        "short": "농업기술센터",
        "org": "진안군 농업기술센터",
        "url": "https://www.jinan.go.kr/jinanfarm/board/list.jinan?boardId=BBS_0000094&menuCd=DOM_000000705001000000",
        "priority": 2,
    },
    {
        "id": "jinan_youth",
        "name": "진안군 청년센터 월랑",
        "short": "청년센터 월랑",
        "org": "진안군 청년센터 월랑",
        "url": "https://www.jinanyouth.kr/program/center",
        "priority": 3,
    },
    {
        "id": "jinan_munhwa",
        "name": "진안문화원",
        "short": "진안문화원",
        "org": "진안문화원",
        "url": "https://www.jinanmunhwa.or.kr/bbs/board.php?bo_table=cen_notice",
        "priority": 4,
    },
    {
        "id": "jinan_bandabi",
        "name": "진안 반다비 체육센터",
        "short": "반다비 체육센터",
        "org": "진안 반다비 체육센터",
        "url": "https://jinanbandabi.kr/notice",
        "priority": 5,
    },
    {
        "id": "jinan_sooperang",
        "name": "국립진안고원산림치유원",
        "short": "산림치유원",
        "org": "국립진안고원산림치유원",
        "url": "https://www.sooperang.go.kr/pot/bbs/selectNticBbrssList.do?bbsId=BBSMSTR_000000000221&hmpgId=FT00012",
        "priority": 6,
    },
]
SOURCE_BY_ID = {s["id"]: s for s in SOURCES}

# --------------------------------------------------------------------------- #
# 키워드 규칙 (일반 행정 공지 제외 · 3분류)
# --------------------------------------------------------------------------- #
# 행사·축제·공연·장터·전시·교육·강연·설명회·공청회·간담회·초청·개최·한마당 …
EVENT_POSITIVE = re.compile(
    r"축제|공연|콘서트|장터|마켓|전시|체험|한마당|개최|개장식|개막|포럼|특강|강연|설명회|공청회|간담회|토론회|"
    r"워크숍|아카데미|캠프|행사|페스티벌|문화가 있는 날|문화의 날|만들기|클래스|나들이|탐방|개방|온데이|"
    r"ON\s*[-]?\s*DAY|교육|대회|축하|음악회|영화관람|견학"
)
# 입찰·채용 공모, 수요조사, 단순 행정 안내(통제·휴관·법령) 등 행사가 아닌 글
EVENT_NEGATIVE = re.compile(
    r"채용|공개채용|모집\s*공고|모집공고|지정\s*모집|선정\s*공모|보조사업자|입주자|입주기업|입점|신입생|선발|"
    r"수요조사|설문|선호도|통제|휴관|휴장|교통|가이드라인|협조\s*요청|알림서비스|상품권|사업\s*종료|"
    r"시행\s*안내|절차\s*안내|생산실적|영업자|급수공사|실태조사|지역환류|장학|심사결과|안전지킴이|스마트팜|"
    r"농지거래|명칭|공유사무실|사무장|참여팀|사업장|기간제|근로자|입찰|견적|폭염|한파|미세먼지|예방수칙|"
    r"주의\s*당부|가게\s*주인|기부|물품\s*기부|프로그램\s*홍보$|홍보\s*및\s*안내$|캠페인.*홍보"
)

# 3분류 키워드 — 앞의 것부터 우선 적용
CIVIC_RE = re.compile(r"공청회|주민설명회|정책설명회|간담회|토론회|포럼|주민참여|협의체|위원\s*모집|위원\s*추가|소통\s*토크|토크")
EDU_RE = re.compile(
    r"특강|강연|워크숍|아카데미|교육|학교|배움|클래스|설명회|강의|글쓰기|영상제작|스마트폰|AI|크리에이터|필라테스"
)


def classify(title: str, body: str) -> str | None:
    """행사면 'festival' | 'education' | 'civic', 행사가 아니면 None."""
    if CIVIC_RE.search(title) or re.search(r"공청회|주민설명회|정책설명회|간담회|토론회|포럼", title + "\n" + body[:1500]):
        return "civic"
    if EDU_RE.search(title) or re.search(r"특강|강연|워크숍|아카데미|교육\s*생|수강생|부모\s*교육", body[:1500]):
        return "education"
    if EVENT_POSITIVE.search(title) or EVENT_POSITIVE.search(body):
        return "festival"
    return None


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #
def http_get(url: str, timeout: int = TIMEOUT) -> requests.Response:
    """GET 한 번, 연결이 불안정해 실패하면 2초 뒤 한 번 더 시도한다."""
    last = None
    for attempt in range(2):
        try:
            return requests.get(url, headers=HEADERS, timeout=timeout)
        except requests.RequestException as e:  # 타임아웃·연결 끊김은 한 번 재시도
            last = e
            if attempt == 0:
                time.sleep(2)
    raise last


def fetch_soup(url: str, timeout: int = TIMEOUT) -> BeautifulSoup:
    r = http_get(url, timeout)
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}")
    if not r.encoding or r.encoding.lower() in ("iso-8859-1", "ascii"):
        r.encoding = r.apparent_encoding or "utf-8"
    return BeautifulSoup(r.text, "html.parser")


# --------------------------------------------------------------------------- #
# 날짜 파싱
# --------------------------------------------------------------------------- #
WD_INDEX = {"월": 0, "화": 1, "수": 2, "목": 3, "금": 4, "토": 5, "일": 6}

DATE_RE = re.compile(
    r"(?:(?P<year>20\d{2})\s*(?:년|[./])\s*)?"
    r"(?P<month>\d{1,2})\s*(?:월|[./])\s*"
    r"(?P<day>\d{1,2})\s*(?:일|[.])?"
    r"\s*(?:\((?P<wd>[월화수목금토일])\))?"
)

LABEL_RE = re.compile(
    r"(접수\s*기간|신청\s*기간|모집\s*기간|원서\s*접수|접수\s*일시|신청\s*일시|사업\s*공고|공고\s*기간|조사\s*기간|"
    r"접수\s*마감|접수|신청|모집|원서|조사|공고기간|"
    r"행\s*사\s*일\s*시|행\s*사\s*기\s*간|교\s*육\s*일\s*시|교\s*육\s*일\s*정|공\s*연\s*일\s*시|축\s*제\s*기\s*간|운\s*영\s*기\s*간|운\s*영\s*시\s*간|행\s*사\s*일\s*정|"
    r"기\s*간|일\s*시|일\s*정|행\s*사|운\s*영|개\s*최|진\s*행|초\s*청|기\s*념)"
)
APPLY_WORDS = ("접수", "신청", "모집", "원서", "사업공고", "공고기간", "조사")

TIME_RE = re.compile(
    r"(?:(?:오전|오후)\s*)?\d{1,2}:\d{2}(?:\s*(?:~|-|–|—)\s*(?:(?:오전|오후)\s*)?\d{1,2}:\d{2})?"
    r"|(?:오전|오후)\s*\d{1,2}\s*시(?:\s*\d{1,2}\s*분)?(?:\s*(?:~|-|–|—)\s*(?:(?:오전|오후)\s*)?\d{1,2}\s*시(?:\s*\d{1,2}\s*분)?)?"
)


def _segments(text: str) -> list[str]:
    """본문을 줄 단위로 나누고 공백을 정리한다."""
    out = []
    for line in text.splitlines():
        s = re.sub(r"[ \t\u00a0\u200b]+", " ", line).strip()
        if s:
            out.append(s)
    return out


def _make_date(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _resolve_date(m: re.Match, posted: date) -> tuple[date | None, str | None]:
    """매치 하나를 날짜로. 반환: (날짜, 보정 메모 or None)."""
    y_raw = m.group("year")
    mo = int(m.group("month"))
    da = int(m.group("day"))
    wd = m.group("wd")
    note = None

    if y_raw:
        year = int(y_raw)
        cand = _make_date(year, mo, da)
        if cand is None:
            return None, None
        # 연도 오기 보정: 지난해 연도로 적힌 글이 게시 시점 ±80일 안이면 올해로 본다
        if year < posted.year:
            same_day = _make_date(posted.year, mo, da)
            if same_day and abs((same_day - posted).days) <= 80:
                fixed = _weekday_fix(same_day, wd)
                if fixed:
                    return fixed, "본문 날짜를 요일 기준으로 보정"
                return same_day, "본문 연도 보정"
    else:
        cand = _make_date(posted.year, mo, da)
        if cand is None:
            return None, None
        # 게시일보다 두 달 넘게 앞선 날짜면 내년 일정으로 본다
        if cand < posted - timedelta(days=60):
            cand = _make_date(posted.year + 1, mo, da)
            if cand is None:
                return None, None
        if wd and cand.weekday() != WD_INDEX[wd]:
            fixed = _weekday_fix(cand, wd)
            if fixed:
                return fixed, "요일 표기에 맞춰 날짜 보정"
        return cand, None

    if wd and cand.weekday() != WD_INDEX[wd]:
        fixed = _weekday_fix(cand, wd)
        if fixed:
            return fixed, "요일 표기에 맞춰 날짜 보정"
    return cand, note


def _weekday_fix(cand: date | None, wd: str | None) -> date | None:
    """같은 달 안에서 요일이 맞는 가장 가까운 날(±2일)을 찾는다."""
    if not cand or not wd:
        return None
    want = WD_INDEX[wd]
    for delta in (1, -1, 2, -2, 3, -3):
        d2 = cand + timedelta(days=delta)
        if d2.month == cand.month and d2.weekday() == want:
            return d2
    return None


def _label_kind(prefix: str) -> str:
    """날짜 앞 문맥이 접수/신청/모집 기간인지 행사 일시인지."""
    matches = list(LABEL_RE.finditer(prefix))
    if not matches:
        return "unknown"
    word = matches[-1].group(0).replace(" ", "")
    for w in APPLY_WORDS:
        if w in word:
            return "apply"
    if word == "시간":
        return "time"
    return "event"


def extract_schedule(body: str, posted: date) -> dict:
    """본문에서 (시작일, 종료일, 시간표기, needs_check, 메모)를 뽑는다.

    1차: '일시·기간·행사' 같은 라벨이 붙은 날짜
    2차: 라벨이 없어도 본문에 있는 날짜(라벨 붙은 날짜가 없을 때만)
    '접수·신청·모집 기간'으로 읽히는 날짜는 행사일에서 뺀다.
    """
    segs = _segments(body)
    labeled: list[dict] = []
    unlabeled: list[dict] = []
    apply_dates: list[dict] = []

    for i, seg in enumerate(segs):
        ms = list(DATE_RE.finditer(seg))
        if not ms:
            continue
        # 윗줄이 짧은 머리말(예: '일시', '[ 접수마감은')이면 문맥으로 이어 읽는다
        ctx_base = ""
        if i > 0:
            prev = segs[i - 1]
            pure_label = LABEL_RE.fullmatch(prev.strip(" []()<>「」·-–—")) is not None
            ends_head = prev.rstrip().endswith((":", "：", "은", "는", "?"))
            if len(prev) <= 14 and not re.search(r"[.!?]$", prev) and LABEL_RE.search(prev) and (pure_label or ends_head):
                ctx_base = prev + " "
        # 줄 안에서 '~' 로 이어진 날짜를 묶는다
        groups: list[list[re.Match]] = [[ms[0]]]
        for prev_m, cur in zip(ms, ms[1:]):
            between = seg[prev_m.end():cur.start()]
            if re.fullmatch(r"\s*(?:~|-|–|—|부터|에서|,|및)\s*", between) or "~" in between:
                groups[-1].append(cur)
            else:
                groups.append([cur])

        for grp in groups:
            first = grp[0]
            prefix = seg[max(0, first.start() - 28):first.start()]
            ctx = (ctx_base + prefix)[-44:]
            kind = _label_kind(ctx)
            d0, note0 = _resolve_date(first, posted)
            if d0 is None:
                continue
            d1 = d0
            note = note0
            for nxt in grp[1:]:
                dn, nn = _resolve_date(nxt, posted)
                if dn is None:
                    continue
                if nxt.group("year") is None and dn < d0:
                    dn = _make_date(dn.year + 1, dn.month, dn.day) or dn
                d1 = max(d1, dn)
                note = note or nn
            tail = seg[first.end(): (grp[-1].end() + 28) if len(grp) > 1 else (first.end() + 28)]
            tm = TIME_RE.search(seg[first.end(): first.end() + 40]) or TIME_RE.search(tail)
            time_str = tm.group(0).strip() if tm else None
            item = {"start": d0, "end": d1, "time": time_str, "note": note}
            if kind == "apply":
                apply_dates.append(item)
            elif kind == "event":
                labeled.append(item)
            elif kind == "unknown":
                unlabeled.append(item)
            # kind == 'time' (운영 시간 등) 은 날짜로 안 쓴다

    chosen = labeled or unlabeled
    if chosen:
        chosen.sort(key=lambda x: x["start"])
        start = chosen[0]["start"]
        end = max(d["end"] for d in chosen)
        time_str = next((d["time"] for d in chosen if d["time"]), None)
        notes = [d["note"] for d in chosen if d["note"]]
        return {
            "start": start,
            "end": end,
            "time": time_str,
            "needs_check": bool(notes),
            "note": notes[0] if notes else None,
            "has_apply_dates": bool(apply_dates),
        }
    if apply_dates:
        return {"start": None, "end": None, "time": None, "needs_check": False,
                "note": None, "has_apply_dates": True, "apply_only": True}

    # 본문에 날짜가 아예 없다 → 포스터만 있는 글
    return {"start": posted, "end": posted, "time": None, "needs_check": True,
            "note": "본문에 일시가 없어 게시일 기준으로 표시", "has_apply_dates": False}


# --------------------------------------------------------------------------- #
# 본문에서 곁들임 정보 뽑기 (장소·대상·비용·행사명)
# --------------------------------------------------------------------------- #
PLACE_RE = re.compile(
    r"(?:행사\s*장소|운영\s*장소|진행\s*장소|교육\s*장소|행사장소|모임\s*장소|장\s*소)\s*[:：]\s*([^\n]+)"
)
PLACE_ASK_RE = re.compile(r"어디서\s*[?：:]\s*([^\n]+)")
TARGET_RE = re.compile(
    r"(?:이용\s*대상|관람\s*대상|모집\s*대상|활동\s*대상|참여\s*대상|참가\s*대상|대\s*상)\s*[:：]\s*([^\n]+)"
)
FEE_RE = re.compile(
    r"(?:참\s*가\s*비|입\s*장\s*료|관\s*람\s*료|교\s*육\s*비|이용\s*요금)\s*[:：]\s*([^\n]+)"
)
NAME_RE = re.compile(
    r"(?:행\s*사\s*명|축\s*제\s*명|공\s*연\s*명|행사\s*이름|대\s*회\s*명|특\s*강\s*명)\s*[?:：]?\s*([^\n]+)"
)
EMOJI_RE = re.compile(
    "["
    "\U0001F000-\U0001FAFF"
    "\u2600-\u27BF"
    "\uFE0F\u200D"
    "]+"
)


def _clean_val(v: str, limit: int = 60) -> str | None:
    v = v.strip(" \t·•-–—:|")
    v = re.sub(r"\s+", " ", v)
    # 다음 항목 기호가 나오면 거기서 자른다
    v = re.split(r"\s*(?:■|○|※|\||/)\s*", v)[0].strip()
    if not v or len(v) < 1:
        return None
    return v[:limit].strip()


def extract_place(body: str) -> str | None:
    for rx in (PLACE_RE, PLACE_ASK_RE):
        m = rx.search(body)
        if m:
            v = _clean_val(m.group(1))
            if v and len(v) >= 2:
                return v
    return None


def extract_target(body: str) -> str | None:
    m = TARGET_RE.search(body)
    if m:
        v = _clean_val(m.group(1), 60)
        if v and len(v) >= 2:
            return v
    return None


def extract_fee(body: str) -> str | None:
    m = FEE_RE.search(body)
    if m:
        v = _clean_val(m.group(1), 40)
        if v and len(v) >= 1:
            return v
    return None


def extract_event_name(body: str) -> str | None:
    m = NAME_RE.search(body)
    if not m:
        return None
    v = _clean_val(m.group(1), 60)
    if v and 3 <= len(v) <= 60:
        return v
    return None


def tidy_title(title: str) -> str:
    """공지 제목을 행사 카드에 바로 쓸 수 있게 다듬는다."""
    t = EMOJI_RE.sub("", title).strip()
    # '내가 진짜 동네 주인이 되는 시간! 주민자치 정책설명회 초청장' 처럼 앞에 홍보 문구가 붙으면 뒤쪽만 쓴다
    if "!" in t:
        tail = t.rsplit("!", 1)[-1].strip()
        if len(tail) >= 6:
            t = tail
    t = re.sub(r"\s+", " ", t).strip(" \t-–—:|·")
    # '… 안내(보충설명)' 처럼 괄호 설명이 붙으면 잘라낸다
    t = re.sub(r"안내\s*\([^)]*\)\s*$", "안내", t)
    for _ in range(2):
        t2 = re.sub(r"\s*(?:초청장|안내|공고|개최)\s*$", "", t).strip()
        if t2 == t or len(t2) < 6:
            break
        t = t2
    return t or title


def make_summary(body: str, limit: int = 120) -> str:
    text = re.sub(r"\s+", " ", body).strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "…"


# --------------------------------------------------------------------------- #
# 수집기 1·2 — 진안군청 공지사항 / 농업기술센터 (같은 게시판 엔진)
# --------------------------------------------------------------------------- #
def _collect_jinan_board(base: str, board_id: str, menu_cd: str, pages: int) -> list[dict]:
    items: list[dict] = []
    list_base = f"{base}/board/list.jinan?boardId={board_id}&menuCd={menu_cd}"
    for page in range(1, pages + 1):
        url = f"{list_base}&paging=ok&startPage={page}"
        soup = fetch_soup(url)
        rows = []
        for a in soup.find_all("a", href=True):
            if "dataSid=" not in a["href"] or f"boardId={board_id}" not in a["href"]:
                continue
            li = a.find_parent("li")
            if not li:
                continue
            strong = li.find("strong")
            title = (strong.get_text(strip=True) if strong else a.get_text(strip=True)).strip()
            em = li.find("em", class_="info")
            info = em.get_text(" ", strip=True) if em else ""
            md = re.search(r"등록일자\s*:\s*(\d{4}-\d{2}-\d{2})", info)
            posted = md.group(1) if md else None
            href = a["href"].replace("&&", "&")
            link = urljoin("https://www.jinan.go.kr", href)
            if title and posted and (link, title) not in [(r["url"], r["title"]) for r in rows]:
                rows.append({"title": title, "posted": posted, "url": link})
        if not rows:
            break
        for row in rows:
            items.append(row)
        time.sleep(0.15)
    return items


def collect_jinan_gov() -> tuple[list[dict], dict]:
    src = SOURCE_BY_ID["jinan_gov"]
    rows = _collect_jinan_board("https://www.jinan.go.kr", "BBS_0000026", "DOM_000000107001001000", pages=5)
    found = []
    for row in rows:
        if EVENT_NEGATIVE.search(row["title"]):
            continue
        detail = fetch_detail_jinan(row["url"])
        body = detail["body"]
        if not body:
            continue
        title = detail.get("full_title") or row["title"]
        if not (EVENT_POSITIVE.search(title) or EVENT_POSITIVE.search(row["title"]) or EVENT_POSITIVE.search(body)):
            continue
        cat = classify(title, body)
        if not cat:
            continue
        ev = build_event(src, title, row["url"], row["posted"], body, cat, detail)
        if ev:
            found.append(ev)
    return found, {"scanned": len(rows)}


def fetch_detail_jinan(url: str) -> dict:
    soup = fetch_soup(url)
    con = soup.select_one(".conText")
    body = con.get_text("\n", strip=True) if con else ""
    h4 = soup.select_one(".titleField h4")
    full_title = h4.get_text(" ", strip=True).strip() if h4 else ""
    dept = ""
    li = soup.select_one(".titleField li.t-3")
    if li:
        m = re.search(r"담당부서\s*[:：]\s*(.+)", collapse(li.get_text(" ", strip=True)))
        if m:
            dept = m.group(1).strip()
    return {"body": body, "full_title": full_title, "dept": dept}


def collect_jinan_farm() -> tuple[list[dict], dict]:
    src = SOURCE_BY_ID["jinan_farm"]
    rows = _collect_jinan_board("https://www.jinan.go.kr/jinanfarm", "BBS_0000094", "DOM_000000705001000000", pages=3)
    found = []
    for row in rows:
        if EVENT_NEGATIVE.search(row["title"]):
            continue
        detail = fetch_detail_jinan(row["url"])
        body = detail["body"]
        if not body:
            continue
        title = detail.get("full_title") or row["title"]
        if not (EVENT_POSITIVE.search(title) or EVENT_POSITIVE.search(row["title"]) or EVENT_POSITIVE.search(body)):
            continue
        cat = classify(title, body)
        if not cat:
            continue
        ev = build_event(src, title, row["url"], row["posted"], body, cat, detail)
        if ev:
            found.append(ev)
    return found, {"scanned": len(rows)}


# --------------------------------------------------------------------------- #
# 수집기 3 — 진안군 청년센터 월랑 (정형 데이터)
# --------------------------------------------------------------------------- #
YOUTH_STATUS = {"recruiting": "신청중", "closed": "마감", "ended": "종료"}


def collect_jinan_youth() -> tuple[list[dict], dict]:
    src = SOURCE_BY_ID["jinan_youth"]
    items: list[dict] = []
    cards_seen = 0
    for page in (0, 1):
        url = "https://www.jinanyouth.kr/program/center" + ("" if page == 0 else f"?page={page}")
        soup = fetch_soup(url)
        cards = soup.select(".program-card")
        if not cards:
            break
        for card in cards:
            cards_seen += 1
            title_el = card.select_one(".card-title")
            title = title_el.get_text(" ", strip=True) if title_el else ""
            badge = card.select_one(".status-badge")
            status = badge.get_text(strip=True) if badge else ""
            info = {}
            for li in card.select(".card-info li"):
                lab = li.select_one(".info-label")
                val = li.select_one(".info-value")
                if lab and val:
                    info[lab.get_text(strip=True)] = val.get_text(strip=True)
            link_el = card.select_one("a.btn-apply")
            link = urljoin("https://www.jinanyouth.kr", link_el["href"]) if link_el else None
            if not link:
                onclick = card.get("onclick", "")
                m = re.search(r"['\"]([^'\"]+)['\"]", onclick)
                if m:
                    link = urljoin("https://www.jinanyouth.kr", m.group(1))
            items.append({"title": title, "status": status, "info": info, "url": link})
        time.sleep(0.15)

    found: list[dict] = []
    src = SOURCE_BY_ID["jinan_youth"]
    for it in items:
        title = it["title"]
        info = dict(it["info"])
        status = it["status"]
        if EVENT_NEGATIVE.search(title):
            continue

        # 상세 페이지: 정형 필드(교육일시·접수기간·장소·대상…)와 '프로그램 안내' 본문
        detail_fields: dict[str, str] = {}
        detail_body = ""
        if it["url"]:
            try:
                d = fetch_soup(it["url"])
                sec = d.select_one("section.detail-section") or d.select_one("main")
                txt = sec.get_text("\n", strip=True) if sec else ""
                for lab, val in re.findall(
                    r"^(교육일시|교육시간|교육장소|교육비|접수기간|참여인원|문의처)\n(.+)$", txt, flags=re.M
                ):
                    detail_fields[lab] = val.strip()
                idx = txt.find("프로그램 안내")
                if idx >= 0:
                    detail_body = txt[idx + len("프로그램 안내"):].strip()
                    detail_body = re.split(r"\n목록으로", detail_body)[0].strip()
            except Exception:
                pass
            time.sleep(0.1)

        for k, v in detail_fields.items():
            info[k] = v  # 상세 쪽이 더 정확 (예: 접수기간 전체)

        parsed_apply = _parse_period(info.get("접수기간", ""))
        edu_date = _parse_korean_date(info.get("교육일시", ""))

        if edu_date:
            start = end = edu_date
            note = None
        elif parsed_apply:
            start, end = parsed_apply
            note = "접수기간 기준"
        else:
            continue
        needs = False

        # 이번 달 이후 + 아직 안 끝난 것만
        if end < WINDOW_START or start > WINDOW_END:
            continue
        if status == "종료" and end < TODAY:
            continue

        cat = classify(title, detail_body)
        if not cat:
            cat = "festival"
        if "협의체" in title or "위원" in title:
            cat = "civic"

        tm = info.get("교육시간") or None
        if tm:
            tm = re.sub(r"\s*~\s*", " ~ ", tm.strip())
        place = info.get("교육장소") or extract_place(detail_body) or "진안군 청년센터 월랑"
        target = extract_target(detail_body) or None
        if not target:
            m = re.search(r"^모집인원\s*[:：]\s*(.+)$", detail_body, flags=re.M)
            if m:
                target = _clean_val(m.group(1), 60)
        host_info = extract_host(tidy_title(title), detail_body, "", src)
        ev = {
            "id": f"jinan_youth-{abs(hash((title, str(start)))) % 10 ** 8}",
            "title": tidy_title(title),
            "notice_title": title,
            "category": cat,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "time": tm,
            "place": place,
            "target": target,
            "fee": info.get("교육비") or None,
            "org": src["org"],
            "dept": "",
            "host": host_info["host"],
            "host_basis": host_info["host_basis"],
            "source_via": src["name"],
            "source_via_kind": "curation",
            "source_id": src["id"],
            "source_name": src["name"],
            "url": it["url"] or src["url"],
            "posted": None,
            "needs_check": needs,
            "note": note,
            "summary": make_summary(re.sub(r"\s+", " ", detail_body)) if detail_body else title,
            "status": status,
        }
        found.append(ev)
    return found, {"scanned": cards_seen}


def _parse_korean_date(s: str) -> date | None:
    s = s.strip()
    m = re.search(r"(\d{4})\s*[.년/-]\s*(\d{1,2})\s*[.월/-]\s*(\d{1,2})", s)
    if not m:
        return None
    return _make_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))


def _parse_period(s: str) -> tuple[date, date] | None:
    if not s:
        return None
    toks = re.findall(r"(?:(\d{4})\s*[.]\s*)?(\d{1,2})\s*[.]\s*(\d{1,2})", s)
    if not toks:
        return None
    dates = []
    for y, mo, da in toks:
        if y:
            d = _make_date(int(y), int(mo), int(da))
        else:
            d = _make_date(TODAY.year, int(mo), int(da))
            if d and d < TODAY - timedelta(days=60):
                d = _make_date(TODAY.year + 1, int(mo), int(da))
        if d:
            dates.append(d)
    if not dates:
        return None
    if len(dates) == 1:
        # "~2027.01.31" 처럼 끝만 적힌 경우: 시작은 오늘로 본다
        return (min(TODAY, dates[0]), dates[0])
    return (min(dates), max(dates))


# --------------------------------------------------------------------------- #
# 수집기 4 — 진안문화원 (gnuboard)
# --------------------------------------------------------------------------- #
def collect_jinan_munhwa() -> tuple[list[dict], dict]:
    src = SOURCE_BY_ID["jinan_munhwa"]
    list_url = src["url"]
    soup = fetch_soup(list_url)
    rows = []
    for tr in soup.select("table.board-list tr"):
        a = tr.find("a", href=True)
        if not a or "wr_id=" not in a["href"]:
            continue
        title = a.get_text(" ", strip=True)
        tds = tr.find_all("td")
        posted = None
        for td in tds:
            mt = re.search(r"(\d{4}-\d{2}-\d{2})", td.get_text(strip=True))
            if mt:
                posted = mt.group(1)
        if title and posted:
            rows.append({"title": title, "posted": posted, "url": urljoin(list_url, a["href"])})

    found = []
    for row in rows:
        # 너무 오래된 글(게시 100일 초과)은 상세를 받지 않는다
        try:
            pd = date.fromisoformat(row["posted"])
        except ValueError:
            continue
        if pd < TODAY - timedelta(days=100):
            continue
        if EVENT_NEGATIVE.search(row["title"]):
            continue
        detail = fetch_soup(row["url"])
        con = detail.select_one(".boardview-content")
        body = con.get_text("\n", strip=True) if con else ""
        if body.startswith(row["title"]):
            body = body[len(row["title"]):].strip()
        if not body:
            continue
        if not (EVENT_POSITIVE.search(row["title"]) or EVENT_POSITIVE.search(body)):
            continue
        cat = classify(row["title"], body)
        if not cat:
            continue
        ev = build_event(src, row["title"], row["url"], row["posted"], body, cat, {"full_title": row["title"]})
        if ev:
            found.append(ev)
    return found, {"scanned": len(rows)}


# --------------------------------------------------------------------------- #
# 수집기 5 — 진안 반다비 체육센터 (아임웹 게시판)
# --------------------------------------------------------------------------- #
def collect_jinan_bandabi() -> tuple[list[dict], dict]:
    src = SOURCE_BY_ID["jinan_bandabi"]
    list_url = src["url"]
    soup = fetch_soup(list_url)
    rows = []
    for ul in soup.select("ul.li_body.holder"):
        a = ul.select_one("li.tit a.list_text_title") or ul.select_one("li.tit a[href]")
        if not a:
            continue
        title = a.get_text(" ", strip=True)
        href = a.get("href") or ""
        if "bmode=view" not in href:
            continue
        time_li = ul.select_one("li.time")
        posted = None
        if time_li:
            mt = re.search(r"(\d{4}-\d{2}-\d{2})", time_li.get("title", "") or time_li.get_text(strip=True))
            if mt:
                posted = mt.group(1)
        if title and posted:
            rows.append({"title": title, "posted": posted, "url": urljoin("https://jinanbandabi.kr", href)})

    found = []
    for row in rows:
        try:
            pd = date.fromisoformat(row["posted"])
        except ValueError:
            continue
        if pd < TODAY - timedelta(days=120):
            continue
        if EVENT_NEGATIVE.search(row["title"]):
            continue
        detail = fetch_soup(row["url"])
        area = detail.select_one(".board_txt_area")
        body = area.get_text("\n", strip=True) if area else ""
        if not body:
            continue
        if not (EVENT_POSITIVE.search(row["title"]) or EVENT_POSITIVE.search(body)):
            continue
        cat = classify(row["title"], body)
        if not cat:
            continue
        ev = build_event(src, row["title"], row["url"], row["posted"], body, cat, {})
        if ev:
            found.append(ev)
    return found, {"scanned": len(rows)}


# --------------------------------------------------------------------------- #
# 수집기 6 — 국립진안고원산림치유원
# --------------------------------------------------------------------------- #
def collect_jinan_sooperang() -> tuple[list[dict], dict]:
    src = SOURCE_BY_ID["jinan_sooperang"]
    list_url = src["url"]
    soup = fetch_soup(list_url)
    rows = []
    for a in soup.find_all("a", onclick=True):
        m = re.search(r"fn_detail\('(\d+)'\)", a.get("onclick", ""))
        if not m:
            continue
        ntt_id = m.group(1)
        title = a.get_text(" ", strip=True)
        tr = a.find_parent("tr") or a.find_parent("li")
        posted = None
        if tr:
            mt = re.search(r"(20\d{2}-\d{2}-\d{2})", tr.get_text(" ", strip=True))
            if mt:
                posted = mt.group(1)
        if title and posted:
            url = (
                "https://www.sooperang.go.kr/pot/bbs/selectNticBbrssDetail.do"
                f"?bbsId=BBSMSTR_000000000221&nttId={ntt_id}&hmpgId=FT00012"
            )
            rows.append({"title": title, "posted": posted, "url": url})

    found = []
    for row in rows:
        try:
            pd = date.fromisoformat(row["posted"])
        except ValueError:
            continue
        if pd < TODAY - timedelta(days=120):
            continue
        if EVENT_NEGATIVE.search(row["title"]):
            continue
        detail = fetch_soup(row["url"])
        area = detail.select_one(".b_content")
        body = area.get_text("\n", strip=True) if area else ""
        if not body:
            continue
        if not (EVENT_POSITIVE.search(row["title"]) or EVENT_POSITIVE.search(body)):
            continue
        cat = classify(row["title"], body)
        if not cat:
            continue
        ev = build_event(src, row["title"], row["url"], row["posted"], body, cat, {})
        if ev:
            found.append(ev)
    return found, {"scanned": len(rows)}


# --------------------------------------------------------------------------- #
# 공통: 본문 → 행사 dict
# --------------------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
# 주최·운영 기관 (게시판 기관 · 수집 경로와 구분)
# --------------------------------------------------------------------------- #
HOST_LABEL_RE = re.compile(r"(?:주\s*최|주\s*관)\s*[:：]\s*([가-힣A-Za-z0-9()㈜·\s]{2,30})")
HOST_PAREN_RE = re.compile(r"([가-힣A-Za-z0-9()㈜·\s]{2,30}?)\s*\(\s*(주최|주관)\s*\)")
HOST_FROM_RE = re.compile(
    r"([가-힣A-Za-z()㈜]{2,20}(?:가족센터|지원센터|문화원|체육센터|치유원|재단|진흥원|체육회|협회|협의회|학교|공사|공단|의료원|위원회|마음회|진안군|진안군청))에서"
)
HOST_TAIL_RE = re.compile(r"(?:개최|모집|운영|진행|열립니다|열려요|초대|함께|준비)")
HOST_TITLE_RE = re.compile(r"^(진안군\s?가족센터|진안군가족센터|진안문화원|진안\s?반다비\s?체육센터|진안반다비체육센터|진안사회적경제지원센터|진안군\s?청년센터|진안군청년센터)")
HOST_NAME_FIX = {
    "진안군청년센터": "진안군 청년센터 월랑",
    "진안군 청년센터": "진안군 청년센터 월랑",
    "진안군 가족센터": "진안군가족센터",
    "진안군청": "진안군청",
}


def collapse(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip()


def _clean_host_name(s: str) -> str:
    s = collapse(s)
    s = re.split(r"\s*(?:,|·|■|○|※|\|)\s*", s)[0]
    s = re.split(r"\s(?:공연내용|공연명|일\s*시|장\s*소|문의|주관|주최|대상|기간|내용|행사|접수|프로그램)", s)[0]
    toks = s.split()
    name = s
    if len(toks) > 1:
        name = toks[0]
        for tk in toks:
            if re.search(r"(?:센터|재단|진흥원|문화원|체육회|협회|협의회|학교|공사|공단|의료원|위원회|마음회|진안군|진안군청)$", tk):
                name = tk
                break
    name = name.strip(" ·-–—:,")
    name = name.rstrip("([") if name.count("(") != name.count(")") and name.endswith("(") else name
    if name.startswith("사)"):
        name = "(사)" + name[2:]
    return name


def extract_host(title: str, body: str, dept: str, src: dict) -> dict:
    """행사 주최·운영 기관을 원문에서 읽는다. 못 찾으면 게시판 기관을 그대로 둔다."""
    t = collapse(title or "")
    b = collapse(body or "")
    # 1) 본문의 '주최: ○○' / '주관: ○○'
    m = HOST_LABEL_RE.search(b)
    if m:
        name = _clean_host_name(m.group(1))
        name = HOST_NAME_FIX.get(name, name)
        if 2 <= len(name) <= 30:
            return {"host": name, "host_basis": f"원문 본문 주최·주관: {name}"}
    # 2) '○○(주최)' / '○○(주관)'
    m = HOST_PAREN_RE.search(b)
    if m:
        name = _clean_host_name(m.group(1))
        name = HOST_NAME_FIX.get(name, name)
        if 2 <= len(name) <= 30:
            return {"host": name, "host_basis": f"원문 본문 {m.group(2)}: {name}"}
    # 3) '<기관>에서 … 개최/모집/운영'
    for m in HOST_FROM_RE.finditer(b):
        name = _clean_host_name(m.group(1))
        name = HOST_NAME_FIX.get(name, name)
        after = b[m.end(): m.end() + 60]
        if 2 <= len(name) <= 24 and HOST_TAIL_RE.search(after):
            return {"host": name, "host_basis": f"원문 본문: {name}에서"}
    # 4) 담당부서가 농업기술센터 소속이면
    if dept.startswith("농업기술센터"):
        return {"host": "진안군 농업기술센터", "host_basis": f"원문 담당부서: {dept}"}
    # 5) 제목이 기관명으로 시작
    m = HOST_TITLE_RE.match(t)
    if m:
        name = HOST_NAME_FIX.get(collapse(m.group(1)), collapse(m.group(1)))
        return {"host": name, "host_basis": f"원문 제목: {name}"}
    # 6) 기본 — 게시판 기관
    return {"host": src.get("org") or "", "host_basis": "게시판 기관"}


def build_event(src: dict, title: str, url: str, posted: str, body: str, category: str, detail: dict) -> dict | None:
    try:
        pd = date.fromisoformat(posted)
    except (ValueError, TypeError):
        pd = TODAY
    sched = extract_schedule(body, pd)

    if sched.get("apply_only"):
        # 접수·모집 기간만 있는 글 = 행사가 아닌 모집 공고로 본다
        return None

    start: date = sched["start"]
    end: date = sched["end"]
    needs = sched["needs_check"]
    note = sched["note"]

    if end < WINDOW_START or start > WINDOW_END:
        return None

    # 본문에 행사명·축제명·공연명이 적혀 있으면 그걸 행사 이름으로 쓴다 (공지 제목은 notice_title에 남김)
    name = extract_event_name(body)
    final_title = name if name else tidy_title(title)

    place = extract_place(body)
    target = extract_target(body)
    fee = extract_fee(body)
    dept = (detail or {}).get("dept", "")
    host_info = extract_host(final_title if final_title else title, body, dept, src)

    ev = {
        "id": f"{src['id']}-{abs(hash((url, title))) % 10 ** 8}",
        "title": final_title,
        "notice_title": title,
        "category": category,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "time": sched.get("time"),
        "place": place,
        "target": target,
        "fee": fee,
        "org": src["org"],
        "dept": dept,
        "host": host_info["host"],
        "host_basis": host_info["host_basis"],
        "source_via": src["name"],
        "source_via_kind": "curation" if src["id"] == "jinan_youth" else "direct",
        "source_id": src["id"],
        "source_name": src["name"],
        "url": url,
        "posted": posted,
        "needs_check": needs,
        "note": note,
        "summary": make_summary(body),
    }
    return ev


# --------------------------------------------------------------------------- #
# 중복 제거
# --------------------------------------------------------------------------- #
def _norm_title(t: str) -> str:
    t = re.sub(r"[^가-힣a-zA-Z0-9]", "", t).lower()
    return t


def dedupe(events: list[dict]) -> list[dict]:
    """같은 행사가 여러 기관에 올라오면 하나만 남긴다 (제목 유사도 + 날짜)."""
    def sort_key(e):
        return (
            SOURCE_BY_ID.get(e["source_id"], {}).get("priority", 99),
            e.get("needs_check", False),
            e.get("start", ""),
        )

    ordered = sorted(events, key=sort_key)
    kept: list[dict] = []
    for ev in ordered:
        nt = _norm_title(ev["title"])
        dup = False
        for k in kept:
            if _norm_title(k["title"]) == nt or _norm_title(k.get("notice_title", "")) == nt:
                dup = True
                break
            ratio = difflib.SequenceMatcher(None, nt, _norm_title(k["title"])).ratio()
            near_date = abs((date.fromisoformat(ev["start"]) - date.fromisoformat(k["start"])).days) <= 3
            if ratio >= 0.72 and near_date:
                dup = True
                break
        if not dup:
            kept.append(ev)
        else:
            # 합친 사실을 남긴다 (앞선 항목에 중복 출처 추가)
            for k in kept:
                if difflib.SequenceMatcher(None, nt, _norm_title(k["title"])).ratio() >= 0.72:
                    k.setdefault("also_at", [])
                    if ev["source_name"] not in k["also_at"] and ev["source_name"] != k["source_name"]:
                        k["also_at"].append(ev["source_name"])
                    break
    kept.sort(key=lambda e: (e["start"], e["end"], e["title"]))
    return kept


# --------------------------------------------------------------------------- #
# 메인
# --------------------------------------------------------------------------- #
COLLECTORS = {
    "jinan_gov": collect_jinan_gov,
    "jinan_farm": collect_jinan_farm,
    "jinan_youth": collect_jinan_youth,
    "jinan_munhwa": collect_jinan_munhwa,
    "jinan_bandabi": collect_jinan_bandabi,
    "jinan_sooperang": collect_jinan_sooperang,
}


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    all_events: list[dict] = []
    source_rows = []

    for src in SOURCES:
        checked_at = datetime.now(KST).isoformat(timespec="seconds")
        row = {
            "id": src["id"],
            "name": src["name"],
            "short": src["short"],
            "url": src["url"],
            "status": "ok",
            "count": 0,
            "scanned": 0,
            "checked_at": checked_at,
            "error": None,
        }
        try:
            events, meta = COLLECTORS[src["id"]]()
            row["count"] = len(events)
            row["scanned"] = meta.get("scanned", 0)
            if meta.get("note"):
                row["note"] = meta["note"]
            all_events.extend(events)
            print(f"  ✓ {src['short']}: {len(events)}건 (목록 {row['scanned']}건 확인)")
        except Exception as e:  # 기관 하나가 실패해도 계속
            row["status"] = "error"
            msg = str(e) if isinstance(e, RuntimeError) else f"{type(e).__name__}: {e}"
            row["error"] = msg[:200]
            print(f"  ✗ {src['short']}: {row['error']}")
            traceback.print_exc(limit=2)
        source_rows.append(row)

    events = dedupe(all_events)
    # 주최·수집 경로 메타 보강 (혹시 빠진 항목 대비)
    for ev in events:
        src = SOURCE_BY_ID.get(ev.get("source_id"), {})
        if not ev.get("host"):
            ev["host"] = src.get("org") or ev.get("org") or ""
        if not ev.get("host_basis"):
            ev["host_basis"] = "게시판 기관"
        if not ev.get("source_via"):
            ev["source_via"] = src.get("name", ev.get("source_name", ""))
        if not ev.get("source_via_kind"):
            ev["source_via_kind"] = "curation" if ev.get("source_id") == "jinan_youth" else "direct"
    # 중복으로 합쳐진 항목도 기관별 count에는 그대로 둔다(그 기관이 올린 행사 수).
    for row in source_rows:
        row["included"] = sum(1 for e in events if e["source_id"] == row["id"])

    finished = datetime.now(KST)
    payload = {
        "generated_at": finished.isoformat(timespec="seconds"),
        "generated_at_utc": finished.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "today": TODAY.isoformat(),
        "window": {"start": WINDOW_START.isoformat(), "end": WINDOW_END.isoformat()},
        "total": len(events),
        "events": events,
    }
    sources_payload = {
        "generated_at": finished.isoformat(timespec="seconds"),
        "generated_at_utc": payload["generated_at_utc"],
        "total_sources": len(source_rows),
        "ok_sources": sum(1 for r in source_rows if r["status"] == "ok"),
        "error_sources": sum(1 for r in source_rows if r["status"] == "error"),
        "sources": source_rows,
    }

    EVENTS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    SOURCES_PATH.write_text(json.dumps(sources_payload, ensure_ascii=False, indent=1), encoding="utf-8")

    print("-" * 60)
    print(f"진안 달력 수집 완료 · {finished.strftime('%Y-%m-%d %H:%M')} KST")
    print(f"행사 {len(events)}건 · 성공 {sources_payload['ok_sources']}곳 / 오류 {sources_payload['error_sources']}곳")
    for e in events:
        flag = " ⚠원문확인" if e["needs_check"] else ""
        print(f"  [{e['category'][:4]:4}] {e['start']}~{e['end']} {e['title'][:44]}{flag}")

    # 고장 감시: 0건이거나 오류 기관이 많으면 실패
    if len(events) == 0:
        print("ERROR: 수집된 행사가 0건입니다.", file=sys.stderr)
        return 1
    if sources_payload["error_sources"] >= ERROR_THRESHOLD:
        print(
            f"ERROR: 오류 기관이 {sources_payload['error_sources']}곳(기준 {ERROR_THRESHOLD}곳 이상)입니다.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
