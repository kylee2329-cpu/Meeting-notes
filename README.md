# 📝 회의록 · 미팅 노트

회의 중에 **편하게 적기만** 하면, 5분 안에 AI(레이카)가 **제목·핵심 요약·결정사항·할 일**로 정리해
노션 회의록 DB에 남기고, 그 할 일을 **구글 캘린더 · 틱틱 · 캘린더 투두 앱**까지 옮겨 담는 회의록 PWA입니다.

- **한 손으로 빠르게** — `+ 새 회의록` → 업체 칩 → 원문만 적고 `저장`. 제목은 비워도 됩니다(AI가 내용 보고 지어줍니다).
- **말로 받아쓰기** — 🎤 한 번 누르고 말하면 회의 원문에 그대로 쌓입니다(지원 브라우저에서만 버튼이 보입니다).
- **사진 첨부** — 작성 화면의 📷(또는 `사진 첨부`)로 화이트보드·시안·자료 사진을 최대 6장까지.
  고르면 브라우저에서 **긴 변 1280px 이하·WebP(약 160KB)** 로 줄여 암호문 안에 함께 담습니다.
  목록 카드에 `📷 3` 처럼 장수가 표시되고, 상세에서 썸네일을 누르면 크게 보기(좌우 넘김), ✕ 로 한 장씩 지우기. 회의록을 연 뒤에도 `＋ 사진` 으로 더 붙일 수 있습니다.
- **AI 정리** — 저장하면 `정리 대기` 상태로 올라가고, 5분 간격 자동화가 정리해 `정리 완료`로 되돌려 줍니다.
- **찾기 쉽게** — 제목·업체·참석자·원문·AI 요약·결정사항·할 일 전체를 한 번에 실시간 검색.
  `정리 대기 / 정리 완료 / 미완료 할 일` 과 업체별 필터, `할 일` 모아보기 탭.
- **노션 바로 열기** — AI가 만든 노션 페이지 링크가 카드와 상세에 붙습니다.
- **체크도 동기화** — 상세에서 할 일을 체크하면 암호화되어 다른 기기에도 반영됩니다.
- **종단간 암호화** — 내용은 이 기기에서 **AES-256-GCM** 으로 암호화된 뒤에만 서버에 올라갑니다.
  열쇠(256비트)는 링크의 `#k=` 에만 있고 서버에는 암호문(`{v:2, iv, ct}`)만 남습니다.
- **오프라인 PWA** — 인터넷이 없어도 이 기기에 저장되고, 다시 연결되면 자동으로 올라갑니다.

## 주소

| 무엇 | 값 |
| --- | --- |
| 앱 | https://kylee2329-cpu.github.io/Meeting-notes/ |
| 저장소 | https://github.com/kylee2329-cpu/Meeting-notes |
| 암호화 저장 위치 | `https://pickle-office-c7e87-default-rtdb.firebaseio.com/meetingnotes/<syncId>/items/<id>.json` |
| 노션 회의록 DB | data source `3c7542c9-7c18-8091-b951-000b3613e9d6` (속성: `이름` title · `날짜` date · `업체` multi_select) |

### 처음 배포할 때 (한 번만)

코드는 `main` 브랜치에 올라가 있습니다. 공개 주소를 쓰려면 저장소에서 Pages 를 켜주세요.

1. https://github.com/kylee2329-cpu/Meeting-notes/settings/pages
2. **Source**: `Deploy from a branch` → **Branch**: `main` / **`/ (root)`** → **Save**
3. 1~2분 뒤 https://kylee2329-cpu.github.io/Meeting-notes/ 가 열립니다.

파일 경로는 전부 상대 경로(`./js/app.js` 등)라 `/Meeting-notes/` 하위 경로에서 그대로 동작합니다.
JS/CSS 를 고쳐 올릴 때는 `sw.js` 의 `VERSION` 을 함께 올려 주세요(오프라인 캐시 갱신).

**회의록 링크(열쇠 포함)** 는 `state/sync.json` 의 `link` 에 있습니다. 이 링크를 아는 기기만 같은 보관함을 봅니다.
링크를 잃으면 내용을 되살릴 방법이 없으니, 폰과 PC의 즐겨찾기(또는 홈 화면 추가)에 저장해 두세요.

```
…/Meeting-notes/?sync=<syncId>#k=<256비트 열쇠>
```

## 자동 정리 (5분 간격)

`scheduled-actions/📝-회의록-노션-정리·투두-반영/`

1. `check.sh` 가 `status == "pending"` 인 항목이 있을 때만 실행을 엽니다(없으면 AI 호출 없이 종료).
   사진이 붙은 회의록은 한 건이 1MB 를 넘을 수 있어, `tools/check_pending.sh` 처럼
   `items.json?shallow=true` 로 id 목록만 받고 항목별 `status` 만 확인하는 방식이 안전합니다.
2. `meetingnotes_cli.py pending --json` 으로 복호화 → 회의 내용을 읽고 정리.
3. 노션 회의록 DB에 페이지 생성 (`- [ ]` 체크박스 투두리스트 + 원문 토글).
4. 각 할 일을 구글 캘린더 · 틱틱 · 캘린더 투두 앱에 등록.
5. `meetingnotes_cli.py ack` 로 정리본·투두·노션 URL 을 앱에 되돌려 쓰고 `정리 완료` 로 바꿉니다.

## 구조

```
index.html            화면
css/styles.css        라이트/다크 테마, 카드·검색·필터·시트
js/app.js             작성·저장·검색·필터·상세·할 일·음성·동기화 흐름
js/crypto.js          AES-256-GCM 봉인/해제 ({v:2, iv, ct})
js/store.js           이 기기 저장소(localStorage) · 오프라인 큐
js/sync.js            Firebase RTDB REST 동기화 (항목별 PUT)
sw.js                 앱 셸 오프라인 캐시 (Firebase 요청은 캐시하지 않음)
manifest.webmanifest  PWA 매니페스트
assets/               아이콘 (tools/make_icons.py 로 생성, '회의록' 라벨 포함)
tools/meetingnotes_cli.py  레이카용 조회·정리본 반영 CLI
tools/verify_e2e.py   Playwright E2E 검증 (스크린샷 포함)
tools/verify_photos.py 사진 첨부 전용 검증 (별도 테스트 보관함에서만 돌림)
state/sync.json       syncId·열쇠 (git 에 올리지 않음)
screenshots/          검증 스크린샷 (git 에 올리지 않음)
```

### 저장 형식

Firebase `/meetingnotes/<syncId>/items.json` 은 `id → 항목` 맵이고, 항목 한 건은 이렇게 생겼습니다.

```json
{
  "v": 2, "iv": "…", "ct": "…",
  "status": "pending",            // pending → acked (AI 정리 완료) / done
  "createdAt": 1764470000000,
  "updatedAt": 1764470300000,
  "deleted": false
}
```

`ct` 안(암호문)에 `title · date · vendor · attendees · body · aiTitle · aiSummary · decisions · todos · photos · notionUrl · reikaNote` 가 들어 있습니다.
`photos` 는 사진이 없던 예전 회의록에서는 빈 배열(`[]`)이라 그대로 호환됩니다.

```json
"photos": [
  { "id": "p_…", "type": "image/webp", "w": 1280, "h": 960, "size": 118342,
    "name": "KakaoTalk_20261202.jpg", "data": "UklGR…(base64)", "deleted": false }
]
```

- 사진은 원본이 아니라 **브라우저에서 줄인 사본**만 오릅니다(긴 변 1280px, 목표 165KB, 최대 6장).
- 지운 사진은 `deleted: true` 로 남기고 `data` 를 비웁니다 — 다른 기기와 합칠 때 "지움"이 확실히 전달됩니다.
- 이 기기 저장 공간(localStorage)이 모자라면 오래된 회의록의 사진 `data` 만 비우고 `photosOffline: true` 로 표시합니다(서버 사본은 그대로). 다시 열면 서버에서 받아 옵니다.

### CLI

```bash
python3 tools/meetingnotes_cli.py list --status pending
python3 tools/meetingnotes_cli.py pending --json
python3 tools/meetingnotes_cli.py pending --json --save-photos tmp/meeting-photos   # 사진은 메타만 + 파일로
python3 tools/meetingnotes_cli.py show <id> --save-photos tmp/meeting-photos
python3 tools/meetingnotes_cli.py ack <id> \
  --title "KMDLCS 월요회의 — 베트남 바이어" \
  --summary "…" \
  --decisions '["초도 2만 불 진행","금주 계약 초안"]' \
  --todos '[{"text":"계약 초안 작성","due":"2026-12-04"}]' \
  --notion-url "https://app.notion.com/p/…" \
  --note "노션·캘린더·틱틱에 넣어뒀어요"
python3 tools/meetingnotes_cli.py done <id>
```

사진이 붙은 회의록은 `--json` 출력이 base64 로 커지지 않도록 **기본으로 개수·메타만** 나옵니다
(`photoCount`, `photos[{id,type,w,h,size,name}]`). `--with-photos` 를 주면 `data`(base64)까지,
`--save-photos <dir>` 를 주면 실제 이미지 파일로 꺼내 주고 각 사진에 `file` 경로가 붙습니다.
`ack` 는 원문처럼 **사진도 그대로 보존**합니다.
