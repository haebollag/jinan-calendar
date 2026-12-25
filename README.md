# 진안 달력 — calendar.jin-an.kr

진안 곳곳에 흩어진 **축제·체험 / 교육·강연 / 주민참여** 일정을 한 달력에 모아 주민이 놓치지 않고 찾게 하는 웹앱(PWA)입니다.
비용 0원(무료 GitHub 저장소 · GitHub Actions · Azure Static Web Apps Free)으로 돌아갑니다.

- 주소: <https://calendar.jin-an.kr>
- 저장소: <https://github.com/haebollag/jinan-calendar>
- 만든 곳: 지역청년문화 사회적협동조합 해볼락

## 신뢰도 3원칙

1. **수집 범위 정직 공개** — 수집 중인 6개 기관과 마지막 확인 시각, 기관별 성공/오류를 화면 아래에 그대로 보여 줍니다.
2. **수집기 고장 감시** — 매일 06:00(KST) 자동 수집이 0건이거나 오류 기관이 3곳 이상이면 Actions가 실패(exit 1)해 관리자가 알 수 있습니다.
3. **주민 제보 창구** — 인스타그램 전용·동네 소식은 포스터 사진 1장 제보로 보완합니다.

## 구조

```
index.html               단일 페이지 앱 (인라인 CSS/JS, 외부 의존성 0)
manifest.json · sw.js    PWA (네트워크 우선, data/*.json 은 no-store)
staticwebapp.config.json CSP · HSTS · nosniff · X-Frame-Options DENY · 캐시 규칙
icons (5종)              scripts/make_icons.py 로 Pillow 직접 렌더링
data/events.json         수집된 행사 (수집기가 생성·매일 갱신)
data/sources.json        기관별 성공/실패 · 건수 · 마지막 확인 시각
scripts/collect_events.py  자동 수집기 (requests + beautifulsoup4)
scripts/make_icons.py    아이콘 렌더링
test/test_verify.py      로컬 HTTP + Playwright 검증 (211 PASS)
test/verify_live.py      라이브 주소 검증
preview/                 검증 스크린샷
```

## 수집 대상 6곳

| 기관 | 목록 주소 | 비고 |
|---|---|---|
| 진안군청 공지사항 | `jinan.go.kr/board/list.jinan?boardId=BBS_0000026&…` | 최근 5페이지(50건) 훑기, 키워드 필터 (본문에 올라온 가족센터 행사 글도 그대로 포함) |
| 진안군 농업기술센터 | `jinan.go.kr/jinanfarm/board/list.jinan?boardId=BBS_0000094&…` | 최근 3페이지 |
| 진안군 청년센터 월랑 | `jinanyouth.kr/program/center` | 정형 일정 데이터(교육일시·접수기간·장소·비용) |
| 진안문화원 | `jinanmunhwa.or.kr/bbs/board.php?bo_table=cen_notice` | 최근 100일 게시 글 |
| 진안 반다비 체육센터 | `jinanbandabi.kr/notice` | 아임웹 게시판 |
| 국립진안고원산림치유원 | `sooperang.go.kr/pot/bbs/selectNticBbrssList.do?bbsId=…0221` | 최근 120일 게시 글 |

> 진안군가족센터(`jinan.familynet.or.kr`)는 2026-12-25 기준 HTTP 400 Request Blocked로 수집되지 않아 수집 대상에서 뺐습니다(사용자 확정). 가족센터 행사 중 진안군청 공지사항에 올라온 글은 계속 달력에 보입니다.

## 분류 기준

핵심 질문: **“일반 주민이 그날 직접 가서 참여·관람할 수 있나?”**

- `festival` **축제·체험** — 축제·공연·전시·마켓·체험·아이랑·대회
- `education` **교육·강연** — 특강·워크숍·아카데미·교육·설명회
- `civic` **주민참여** — 공청회·주민설명회(정책설명회)·간담회·토론회·포럼
- 제외: 내부 회의, 입찰·채용·모집 공고, 단순 행정 안내(통제·휴관·법령), 설문·수요조사

## 수집기가 지키는 것

- **가짜·예시 데이터 없음** — 실제로 그날 긁힌 글만 담습니다.
- **날짜 읽기** — 본문에서 `일시·기간·행사일정` 라벨이 붙은 날짜를 먼저 찾고, 없으면 본문의 날짜를 씁니다. `접수·신청·모집 기간`은 행사일에서 뺍니다(그런 날짜만 있으면 “모집 공고”로 보고 버립니다).
- **`needs_check: true`** — 본문에 일시가 없어(포스터만 있는 글) 게시일을 기준일로 쓴 경우, 또는 본문 날짜 표기가 어긋나 요일 기준으로 보정한 경우. 화면에 `원문 확인 필요` 배지가 붙고 원문 링크로 연결됩니다.
- **주최·운영 기관 vs 수집 경로** — `org`(게시판 기관)와 별도로 `host`(실제 주최·운영), `host_basis`(원문 제목·본문 주최·담당부서·게시판 기관), `source_via`·`source_via_kind`(`direct` / `curation`)를 기록합니다. 예: 진안군청 공지에 실린 가족센터 행사 → `host: 진안군가족센터`, `source_via: 진안군청 공지사항`. 청년센터 월랑 `청년센터프로그램(신청)`은 큐레이션 게시판(`curation`)이라 `월랑 경유`로 구분하고, 판별이 안 되면 게시판 기관을 그대로 둡니다.
- **중복 제거** — 제목 정규화 유사도(≥0.72) + 날짜 ±3일이면 같은 행사로 묶고, 우선순위 기관(군청 → 농업기술센터 → …) 항목을 남깁니다. 합쳐진 기관은 `also_at`에 기록.
- **보는 범위** — 이번 달 1일 ~ 오늘부터 6개월 뒤에 걸친 일정만 `events.json`에 담습니다(지난 달 이전은 자동 제외).
- **실패해도 안 죽음** — 기관별 try/except. 실패는 `sources.json`에 `status: "error"`와 사유를 남깁니다.

## 매일 자동 수집

`.github/workflows/collect.yml` — 매일 06:00 KST(`cron: '0 21 * * *'`) + 수동 실행(`workflow_dispatch`).

1. `pip install -r scripts/requirements.txt`
2. `python3 scripts/collect_events.py` → `data/events.json` · `data/sources.json` 갱신
3. 바뀐 데이터를 커밋·푸시(`git pull --rebase` 후)
4. 바뀐 것이 있으면 **Azure Static Web Apps에 바로 배포** (`Azure/static-web-apps-deploy@v1`)
   — Actions의 `GITHUB_TOKEN` 푸시는 다른 워크플로를 깨우지 않으므로, 배포 단계를 이 워크플로 안에 둡니다.
5. 수집기가 실패(0건 또는 오류 기관 3곳 이상)를 보고하면 워크플로도 실패 처리 → GitHub 알림

별도로 Azure가 추가한 `.github/workflows/azure-static-web-apps-purple-wave-04f9e2f10.yml` 은
`main` 브랜치에 코드가 푸시될 때마다(사람이 올린 커밋) 자동 배포합니다.

## 화면 (A안 · 산뜻한 화이트 미니멀)

- 헤더 1줄: 라운드 아이콘 + **진안 달력** + `축제·교육·모임` + 오른쪽 `오늘` 칩(누르면 이번 달로). 맨 위 왼쪽에 `‹ 진안 포털` 슬림 링크(높이 26px, `https://jin-an.kr`로 현재 창 이동)
- 상단 고정 탭 4개: `전체` | **`축제·체험`(기본 선택)** | `교육·강연` | `주민참여` — 선택 탭은 `#191F28` 솔리드 + 흰 글씨(다크 `#F2F4F7` + `#101216`), 각 탭에 분류 색 점
  - 탭을 바꾸면 달력의 색 점 ●(PC는 짧은 이름)과 아래 카드 리스트가 **동시에** 걸러집니다.
- 툴바 1줄: `< 2026년 12월 >` + 오른쪽 `달력 | 목록` 세그먼트
- 팔레트: 라이트 배경 `#F7F8FA` · 카드 `#FFFFFF` · 테두리 `#E9ECF0` · 본문 `#191F28` · 보조 `#6B7684` / 다크 `#101216` · `#191C22` · `#272B33` · `#F2F4F7` · `#9AA1AC` / 분류 `축제·체험 #F05A28` · `교육·강연 #16A34A` · `주민참여 #2563EB`
- 월 달력: 오늘은 날짜 숫자만 30×30 연한 회색 원형 배지, 선택한 날짜는 요일과 무관하게 32×32 원형 솔리드 배지(라이트 `#191F28` + 흰 글씨, 다크 `#F2F4F7` + `#101216`)
  - 모바일(390px): 모든 날짜 칸 높이 동일, 숫자·점(6px) 정중앙 정렬. 날짜를 누르면 선택 강조 + **화면 아래에서 바텀시트가 올라와** 그날 일정 카드(현재 탭 기준)를 보여 줍니다. 0건이면 *"이날 등록된 일정이 없어요."* + `다가오는 일정 보기`. 시트 안 카드를 누르면 상세 모달, 닫기(✕ · 바깥 딤 · Escape) 한 번이면 시트만 닫히고 달력 스크롤 위치는 그대로.
  - PC(1280px): 색 점 + 짧은 이름 최대 3줄 + `+N개 더`. 날짜를 누르면 선택 강조 + 아래 패널로 부드럽게 스크롤하고 잠깐 하이라이트.
  - 짧은 이름은 앞 연도를 지우지 않고 16글자에서 말줄임(`2027년 새해농업인실용교육…`).
- 행사 상세 모달: 분류 배지 · 제목 · 일시 · **주최**(+ 판별 근거) · **수집 경로**(월랑 수집 글이면 `월랑 경유` 태그) · 장소(지도 링크) · 대상 · 비용 · 안내 · 요약 · `원문 보기 ↗` · `링크 공유` · `원문 확인 필요` 배지. 카드에는 주최가 게시판 기관과 다르거나 월랑 수집 글이면 `주최 ○○`(+ `월랑 경유`) 줄을 함께 보여 줍니다.
  - 모달 주소는 `#event=<id>` 로 공유할 수 있습니다.
- 하단 신뢰도 섹션: 기관별 `✓ 성공 N건` / `⚠ 접속 오류(사유)` + 마지막 확인 시각 + 제보 안내

## 로컬에서 돌려 보기

```bash
python3 -m http.server 8000          # 저장소 루트에서
# 브라우저에서 http://localhost:8000
```

수집기만 단독 실행:

```bash
pip install -r scripts/requirements.txt
python3 scripts/collect_events.py    # data/events.json · data/sources.json 생성
```

검증(로컬):

```bash
python3 test/test_verify.py          # Playwright · 211 PASS
python3 test/verify_live.py          # https://calendar.jin-an.kr 라이브 검증
```

## 배포

- GitHub `haebollag/jinan-calendar` (public, `main`) → Azure Static Web Apps `jinan-calendar` (Free, centralus)
- Azure가 추가한 워크플로 `.github/workflows/azure-static-web-apps-*.yml` 이 `main` 푸시마다 배포
- 가비아 DNS(`jin-an.kr`): `CNAME calendar → <azure-default-host>` 1건만 추가 (기존 `bus`·`pay`·apex 불변)
- Azure 사용자 지정 도메인 `calendar.jin-an.kr` + SSL 인증서 자동 발급
