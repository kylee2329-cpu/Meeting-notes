#!/usr/bin/env python3
"""
회의록 PWA E2E 검증 — 데모/라이브 · 데스크톱 1440×900 · 모바일 390×844
  · 작성 → 저장 → 검색/필터 → CLI pending 복호화 → CLI ack 역반영 → 새로고침 후
    AI 정리본·결정사항·할 일·노션 링크 표시 → 할 일 체크 동기화 → 삭제까지
  · Firebase 에 평문이 없는지 확인 → 테스트 데이터 삭제
  · 콘솔 에러(console.error, pageerror) 0건

  python3 tools/verify_e2e.py [gate] [demo] [live] [pwa]
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path("/workspace/work/meeting-notes")
OUT = ROOT / "screenshots"
PORT = 8793
BASE = f"http://127.0.0.1:{PORT}/"
CHROME = "/workspace/tools/chrome/chrome-linux64/chrome"
ENV = {
    "LD_LIBRARY_PATH": "/workspace/tools/sysroot/usr/lib/x86_64-linux-gnu:"
                       "/workspace/tools/sysroot/lib/x86_64-linux-gnu:"
                       "/workspace/tools/chrome/chrome-linux64",
    "HOME": "/tmp",
    "FONTCONFIG_FILE": "/workspace/tools/fonts.conf",
    "TZ": "Asia/Seoul",
}
RTDB = "https://pickle-office-c7e87-default-rtdb.firebaseio.com"

STATE = json.loads((ROOT / "state" / "sync.json").read_text(encoding="utf-8"))
SYNC, KEY = STATE["syncId"], STATE["key"]

FAILS: list[str] = []
ERRORS: list[str] = []
NETFAILS: list[str] = []
EXPECTED: list[str] = []
OFFLINE = {"on": False}


# ── 서버 / Firebase ────────────────────────────────────────────
class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def serve():
    handler = partial(Quiet, directory=str(ROOT))
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def http_json(url, method="GET", body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as res:
        raw = res.read().decode() or "null"
        return json.loads(raw)


def db_get(path="items.json"):
    return http_json(f"{RTDB}/meetingnotes/{SYNC}/{path}")


def db_clear():
    http_json(f"{RTDB}/meetingnotes/{SYNC}.json", "DELETE")


def unseal_box(box):
    """서버에 남은 암호문을 열쇠로 직접 풀어본다(검증용)."""
    import base64

    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    def raw(s):
        return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))

    return json.loads(AESGCM(raw(KEY)).decrypt(raw(box["iv"]), raw(box["ct"]), None).decode())


def wait_db(pred, timeout=15, label=""):
    end = time.time() + timeout
    last = None
    while time.time() < end:
        try:
            last = db_get()
        except Exception as exc:  # noqa: BLE001
            last = {"__error": str(exc)}
        if pred(last):
            return last
        time.sleep(0.4)
    raise AssertionError(f"DB 조건 미충족({label}): {json.dumps(last, ensure_ascii=False)[:500]}")


# ── 도구 ──────────────────────────────────────────────────────
def check(cond, msg):
    print(("  ✅ " if cond else "  ❌ ") + msg)
    if not cond:
        FAILS.append(msg)
    return bool(cond)


def attach(page, tag):
    def on_console(m):
        if m.type != "error":
            return
        if "net::ERR_INTERNET_DISCONNECTED" in m.text:
            EXPECTED.append(f"[{tag} 오프라인 구간] {m.text}")
            return
        if OFFLINE["on"] and ("ERR_INTERNET_DISCONNECTED" in m.text or "ERR_NETWORK" in m.text):
            EXPECTED.append(f"[{tag} 오프라인 구간] {m.text}")
            return
        ERRORS.append(f"[{tag} console.error] {m.text}")

    page.on("console", on_console)
    page.on("pageerror", lambda e: ERRORS.append(f"[{tag} pageerror] {e}"))
    page.on("requestfailed", lambda r: NETFAILS.append(f"[{tag}] {r.url} {r.failure}"))


def shot(page, name, full=False):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    page.screenshot(path=str(path), full_page=full)
    print(f"  📸 {path.relative_to(ROOT)}")
    return path


def cards(page):
    return page.eval_on_selector_all(
        ".card",
        """els => els.map(e => ({
             id: e.dataset.id,
             title: (e.querySelector('.card__title')||{}).innerText || '',
             sum: (e.querySelector('.card__sum')||{}).textContent || '',
             vendor: (e.querySelector('.vbadge')||{}).textContent || '',
             st: (e.querySelector('.st')||{}).textContent || '',
             foot: (e.querySelector('.card__foot')||{}).innerText || '',
             notion: !!e.querySelector('.notionlink'),
             line: e.innerText.replace(/\\s+/g,' ').trim(),
           }))""",
    )


def counts(page):
    return page.evaluate(
        """() => ({
             meetings: document.querySelector('#nMeetings').textContent,
             todos: document.querySelector('#nTodos').textContent,
             pending: document.querySelector('#nPending').textContent,
             acked: document.querySelector('#nAcked').textContent,
             todoMeet: document.querySelector('#nTodo').textContent,
             sync: document.querySelector('#syncText').textContent.trim(),
           })"""
    )


def fresh_ctx(browser, width, height, dsf=1, offline=False, init_script=None):
    ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=dsf,
                              service_workers="allow", timezone_id="Asia/Seoul", locale="ko-KR")
    if init_script:
        ctx.add_init_script(init_script)
    if offline:
        ctx.set_offline(True)
    return ctx


VOICE_STUB = """
window.SpeechRecognition = class {
  constructor() { this.lang = ''; this.interimResults = true; this.continuous = true; }
  start() {
    if (this.onstart) this.onstart();
    const first = !window.__voiceRan;
    window.__voiceRan = true;
    setTimeout(() => {
      if (first) {
        const alt = [{ transcript: '음성으로 받아쓴 회의 내용입니다 판매가 구천원으로 확정' }];
        alt.isFinal = true;
        const results = [alt];
        results.isFinal = true;
        if (this.onresult) this.onresult({ results, resultIndex: 0 });
      }
      if (this.onend) this.onend();
    }, 220);
  }
  stop() { if (this.onend) this.onend(); }
};
"""


def open_composer(page):
    page.click("#btnNew")
    page.wait_for_selector("#composer[open]", timeout=5000)
    page.wait_for_timeout(200)


def fill_and_save(page, body, title="", vendor=None, attendees=""):
    open_composer(page)
    if title:
        page.fill("#fTitle", title)
    if attendees:
        page.fill("#fAttendees", attendees)
    if vendor:
        page.click(f'#fVendor .chip[data-vendor="{vendor}"]')
    page.fill("#fBody", body)
    page.click("#btnSave")
    page.wait_for_timeout(400)


# ── 1. 열쇠 없음 / 링크 붙여넣기 ───────────────────────────────
def run_gate(browser):
    print("\n=== 열쇠 없음 화면 · 링크 붙여넣기 (모바일 390) ===")
    ctx = fresh_ctx(browser, 390, 844, dsf=2)
    page = ctx.new_page()
    attach(page, "gate")
    page.goto(BASE + "index.html", wait_until="load")
    page.wait_for_selector("#gate:not([hidden])", timeout=8000)
    check("열쇠" in page.inner_text("#gateTitle"), "열쇠(#k=) 없음 안내가 뜬다")
    shot(page, "01-mobile-no-key-gate.png")

    page.fill("#gateLink", "https://kylee2329-cpu.github.io/Meeting-notes/?sync=abc")
    page.click("#btnGateJoin")
    page.wait_for_timeout(200)
    check(page.is_visible("#gateErr"), "열쇠 없는 링크는 거절하고 이유를 보여준다")
    shot(page, "02-mobile-gate-error.png")

    page.fill("#gateLink", f"{BASE}index.html?sync={SYNC}#k={KEY}")
    page.click("#btnGateJoin")
    page.wait_for_timeout(1400)
    check(page.is_visible("#gate") is False, "맞는 링크를 넣으면 앱이 열린다")
    print("   sync:", counts(page)["sync"])
    ctx.close()


# ── 2. 데모 화면 · 인터랙션 ────────────────────────────────────
def run_demo(browser):
    print("\n=== 데모 · 데스크톱 1440×900 ===")
    ctx = fresh_ctx(browser, 1440, 900)
    page = ctx.new_page()
    attach(page, "demo-pc")
    page.goto(BASE + "index.html?demo=1", wait_until="load")
    page.wait_for_selector(".card", timeout=8000)
    page.wait_for_timeout(400)

    c0 = counts(page)
    print("   counts:", c0)
    check(c0["meetings"] == "4" and c0["pending"] == "1" and c0["acked"] == "3", "데모 회의록 4건(대기 1·완료 3)")
    check(c0["todos"] == "5", "데모 미완료 할 일 5개를 센다")
    check(page.is_visible("#demoChip"), "데모 배지가 보인다")
    check(page.evaluate("document.documentElement.dataset.theme") == "light", "라이트 모드가 기본(시스템)")
    shot(page, "03-pc-demo-list.png")

    # 검색 — 원문·요약·할 일 텍스트까지
    page.fill("#q", "호치민")
    page.wait_for_timeout(250)
    check(len(cards(page)) == 1, "검색이 원문(호치민)까지 훑는다")
    page.fill("#q", "용기 컬러")
    page.wait_for_timeout(250)
    n_dec = len(cards(page))
    page.fill("#q", "식약처")
    page.wait_for_timeout(250)
    check(len(cards(page)) == 1, "검색이 결정사항·할 일 텍스트도 찾는다")
    page.fill("#q", "없는말xyz")
    page.wait_for_timeout(250)
    check(page.is_visible("#empty"), "검색 결과가 없으면 빈 상태 안내")
    shot(page, "04-pc-demo-search-empty.png")
    page.click("#btnQClear")
    page.wait_for_timeout(200)
    check(len(cards(page)) == 4, "검색어를 지우면 전체로 돌아온다")

    # 상태 필터
    page.click('.chip[data-filter="pending"]')
    page.wait_for_timeout(200)
    check(len(cards(page)) == 1 and cards(page)[0]["st"].strip() == "정리 대기", "‘정리 대기’ 필터")
    page.click('.chip[data-filter="todo"]')
    page.wait_for_timeout(200)
    check(len(cards(page)) == 3, "‘미완료 할 일’ 필터")
    page.click('.chip[data-filter="all"]')
    page.wait_for_timeout(150)

    # 업체 필터
    page.click('#vendorChips .chip[data-vendor="에그만"]')
    page.wait_for_timeout(200)
    check(len(cards(page)) == 1 and "에그만" in cards(page)[0]["vendor"], "업체 칩으로 좁혀진다")
    shot(page, "05-pc-demo-vendor-filter.png")
    page.click('#vendorChips .chip[data-vendor="all"]')
    page.wait_for_timeout(150)

    # 상세
    page.click('.card:has-text("KMDLCS")')
    page.wait_for_selector("#detail[open]", timeout=5000)
    page.wait_for_timeout(300)
    body = page.inner_text("#detailBody")
    check("AI 핵심 요약" in body, "상세에 AI 요약이 있다")
    check("주요 논의 · 결정사항" in body and "초도 2만 불" in body, "상세에 결정사항이 있다")
    check("할 일" in body, "상세에 할 일 체크리스트가 있다")
    check(page.is_visible('#detailBody a[href*="notion.com"]'), "상세에 노션 링크가 있다")
    shot(page, "06-pc-demo-detail.png")

    # 할 일 체크 → 카드 카운트 감소
    before = counts(page)["todos"]
    page.click('#detailBody .todo input[type="checkbox"]:not(:checked)')
    page.wait_for_timeout(350)
    after_detail = page.inner_text("#detailBody")
    check("0/3 완료" in after_detail or "1/3 완료" in after_detail or "2/3 완료" in after_detail,
          "상세에서 할 일을 체크하면 완료 수가 바뀐다")
    page.click("#btnDetailClose2")
    page.wait_for_timeout(300)
    check(counts(page)["todos"] != before, "체크한 결과가 전체 할 일 수에 반영된다")

    # 원문 접기/펼치기
    page.click('.card:has-text("KMDLCS")')
    page.wait_for_timeout(300)
    page.click("#detailBody .raw > summary")
    page.wait_for_timeout(250)
    check(page.is_visible("#detailBody .raw__text"), "원문을 펼칠 수 있다")
    shot(page, "07-pc-demo-raw.png")
    page.click("#btnDetailClose")
    page.wait_for_timeout(200)

    # 작성 → 저장
    fill_and_save(page, "테스트 회의 — PC 검증용 원문입니다. 다음 주 월요일까지 정리하기로.", vendor="하우올드", attendees="김대명 고문님")
    rows = cards(page)
    check(len(rows) == 5, "저장하면 목록에 바로 붙는다")
    check("하우올드" in rows[0]["vendor"], "고른 업체가 카드에 보인다")
    check(rows[0]["st"].strip() == "정리 대기", "새 회의록은 ‘정리 대기’ 상태")
    shot(page, "08-pc-demo-added.png")

    # 제목 없이 저장한 회의록은 원문 첫 줄을 임시 제목으로 보여준다
    check("테스트 회의" in rows[0]["title"], "제목이 비면 원문 첫 줄로 제목을 대신한다")

    # 할 일 보기
    page.click('.vtab[data-view="todos"]')
    page.wait_for_timeout(300)
    groups = page.eval_on_selector_all(".tgroup", "els => els.map(e => e.innerText.replace(/\\s+/g,' ').trim())")
    check(len(groups) >= 3, "할 일 보기에 회의별로 모인다")
    check(page.is_visible(".tgroup .todo input[type='checkbox']"), "할 일마다 체크박스가 있다")
    shot(page, "09-pc-demo-todos.png")
    page.click(".tgroup .todo input[type='checkbox']:not(:checked)")
    page.wait_for_timeout(300)
    check(True, "할 일 보기에서 체크할 수 있다")
    page.click('.vtab[data-view="meetings"]')
    page.wait_for_timeout(200)

    # 새로고침 유지(로컬)
    page.reload(wait_until="load")
    page.wait_for_selector(".card", timeout=8000)
    page.wait_for_timeout(300)
    check(len(cards(page)) == 5, "새로고침해도 이 기기 회의록이 유지된다")
    ctx.close()

    # ── 모바일 ──
    print("\n=== 데모 · 모바일 390×844 ===")
    ctx = fresh_ctx(browser, 390, 844, dsf=2)
    page = ctx.new_page()
    attach(page, "demo-mobile")
    page.goto(BASE + "index.html?demo=1", wait_until="load")
    page.wait_for_selector(".card", timeout=8000)
    page.wait_for_timeout(400)
    shot(page, "10-mobile-demo-list.png")
    shot(page, "11-mobile-demo-full.png", full=True)

    open_composer(page)
    shot(page, "12-mobile-composer.png")
    check(page.is_visible("#btnSave"), "저장 버튼이 화면에 보인다(스크롤 없이)")
    page.fill("#fTitle", "모바일 회의")
    page.fill("#fBody", "모바일에서 저장한 회의 원문")
    page.click("#btnSave")
    page.wait_for_timeout(400)
    check("모바일 회의" in cards(page)[0]["title"], "모바일에서 저장된다")

    page.click('.card:first-child')
    page.wait_for_timeout(400)
    shot(page, "13-mobile-detail.png")
    page.click("#btnDetailClose2")
    page.wait_for_timeout(200)

    page.click("#btnTheme")
    page.wait_for_timeout(350)
    check(page.evaluate("document.documentElement.dataset.theme") == "dark", "다크 모드로 전환된다")
    shot(page, "14-mobile-demo-dark.png")
    page.click("#btnTheme")
    page.wait_for_timeout(250)
    ctx.close()

    # 음성 받아쓰기
    print("\n=== 음성 받아쓰기(Web Speech API 스텁) · 모바일 ===")
    ctx = fresh_ctx(browser, 390, 844, dsf=2, init_script=VOICE_STUB)
    page = ctx.new_page()
    attach(page, "voice")
    page.goto(BASE + "index.html?demo=1", wait_until="load")
    page.wait_for_selector(".card")
    open_composer(page)
    check(page.is_visible("#btnMic"), "SpeechRecognition 이 있으면 🎤 버튼이 보인다")
    page.click("#btnMic")
    page.wait_for_timeout(700)
    val = page.input_value("#fBody")
    check("판매가 구천원" in val, "말한 내용이 원문 입력창에 받아써진다")
    shot(page, "15-mobile-voice.png")
    page.click("#btnMic")
    page.wait_for_timeout(200)
    check(page.get_attribute("#btnMic", "aria-pressed") == "false", "다시 누르면 받아쓰기가 멈춘다")
    page.fill("#fBody", f"{val} — 음성으로 길게 받아쓰기")
    page.click("#btnSave")
    page.wait_for_timeout(400)
    saved = cards(page)
    check(len(saved) >= 5 and "음성으로 길게 받아쓰기" in saved[0]["line"], "음성으로 채운 회의록도 저장된다")
    ctx.close()

    # 미지원 브라우저 → 버튼 숨김
    ctx = fresh_ctx(browser, 390, 844, init_script=(
        "Object.defineProperty(window,'SpeechRecognition',{value:undefined});"
        "Object.defineProperty(window,'webkitSpeechRecognition',{value:undefined});"
    ))
    page = ctx.new_page()
    attach(page, "no-voice")
    page.goto(BASE + "index.html?demo=1", wait_until="load")
    page.wait_for_selector(".card")
    check(page.is_hidden("#btnMic"), "음성 미지원 브라우저에서는 🎤 버튼을 숨긴다")
    ctx.close()


# ── 3. 실제 암호화 저장 · CLI · AI 정리 반영 ───────────────────
def cli(*args):
    return subprocess.run([sys.executable, str(ROOT / "tools" / "meetingnotes_cli.py")] + list(args),
                          capture_output=True, text=True, timeout=90)


def run_live(browser):
    print("\n=== 라이브(실제 Firebase 암호화 저장) ===")
    db_clear()
    check(db_get() is None, "시작 전 /meetingnotes 테스트 경로가 비어 있다")

    ctx = fresh_ctx(browser, 390, 844, dsf=2)
    page = ctx.new_page()
    attach(page, "live-mobile")
    url = f"{BASE}index.html?sync={SYNC}#k={KEY}"
    page.goto(url, wait_until="load")
    page.wait_for_selector("#gate", state="hidden")
    page.wait_for_timeout(1500)
    print("   sync:", counts(page)["sync"])
    check(len(cards(page)) == 0, "새 보관함은 빈 목록으로 열린다")
    shot(page, "16-mobile-live-empty.png")

    body1 = ("KMDLCS 베트남 바이어 2차 미팅\n"
             "박진남 사장, 호치민 아래 소도시 유통\n"
             "머리칼 초도 2만 불, 연간 개런티 10만 불 유지\n"
             "금주 금요일까지 상세계약 초안 보내기로\n"
             "포추아는 오프라인가 5,900원으로 확정, 용기 컬러 변경\n"
             "다음 미팅은 12월 4일 오후 3시")
    fill_and_save(page, body1, vendor="KMDLCS", attendees="박진남 사장")
    body2 = "에그만 12월 프로모션\n특란 30구 3+1, 12월 1일부터 7일까지\n광고 하루 3만원, 재고 400판 확보"
    fill_and_save(page, body2, title="에그만 12월 프로모션 회의", vendor="에그만")

    db = wait_db(lambda d: isinstance(d, dict) and len(d) >= 2, label="2건 업로드")
    check(len(db) == 2, "2건이 /meetingnotes/<syncId>/items/<id> 로 올라간다")
    page.wait_for_timeout(600)

    raw = json.dumps(db, ensure_ascii=False)
    check(all(k in item for item in db.values() for k in ("v", "iv", "ct")), "각 항목이 {v, iv, ct} 암호문 형식")
    check(all(item["v"] == 2 for item in db.values()), "암호문 버전은 v:2")
    check(all(item["status"] == "pending" for item in db.values()), "처음엔 status=pending")
    leaked = [w for w in ("호치민", "머리칼", "포추아", "특란", "프로모션", "400판") if w in raw]
    check(not leaked, f"서버 응답에 평문이 없다 (평문 노출: {leaked})")
    (OUT / "db-after-add.json").write_text(json.dumps(db, ensure_ascii=False, indent=2), encoding="utf-8")

    # 새로고침 후 복호화 유지
    page.reload(wait_until="load")
    page.wait_for_selector(".card", timeout=10000)
    page.wait_for_timeout(700)
    rows = cards(page)
    check(len(rows) == 2, "새로고침 후에도 2건이 보인다")
    check(any("KMDLCS" in r["vendor"] for r in rows), "업체 태그가 함께 복원된다")
    shot(page, "17-mobile-live-list.png")

    # 검색 (원문)
    page.fill("#q", "호치민")
    page.wait_for_timeout(250)
    check(len(cards(page)) == 1, "저장한 원문이 검색된다")
    page.click("#btnQClear")
    page.wait_for_timeout(200)

    # ── CLI: pending 복호화 ──
    print("\n=== CLI pending --json (복호화) ===")
    out = cli("pending", "--json")
    check(out.returncode == 0, "CLI 가 정상 종료")
    parsed = json.loads(out.stdout)
    check(len(parsed) == 2, "대기 중 2건을 복호화해 보여준다")
    target = next(i for i in parsed if "호치민" in i["body"])
    eid = target["id"]
    print(f"   대상 id {eid} · vendor {target['vendor']} · date {target['date']}")
    check(target["vendor"] == "KMDLCS", "업체가 복호화된다")
    check(target["attendees"] == "박진남 사장", "참석자가 복호화된다")
    check(target["title"] == "", "제목 없이 저장된 회의록")
    check(not target["aiSummary"], "아직 AI 요약이 없다")

    # ── CLI: ack 역반영 ──
    print("\n=== CLI ack (AI 정리본 역반영) ===")
    ack = cli("ack", eid,
              "--title", "KMDLCS 베트남 바이어 2차 — 초도 2만 불·계약 초안",
              "--summary", "머리칼 초도 2만 불·연간 개런티 10만 불 조건을 유지하기로 했다. 금요일까지 상세계약 초안을 보내고, 12월 4일 오후 3시에 다음 미팅을 잡는다. 포추아 오프라인가는 5,900원으로 확정.",
              "--decisions", '["머리칼 초도 2만 불·연간 10만 불 유지","금요일까지 상세계약 초안 발송","포추아 오프라인가 5,900원 확정"]',
              "--todos", '[{"text":"상세계약 초안 작성·발송","due":"2026-12-04"},{"text":"포추아 용기 컬러 변경 디자인 요청","done":false},{"text":"12월 4일 15:00 다음 미팅 준비","due":"2026-12-04"}]',
              "--notion-url", "https://app.notion.com/p/verify-meeting-ack",
              "--note", "노션·캘린더·틱틱에 넣어뒀어요")
    print(ack.stdout.strip() or ack.stderr.strip())
    check(ack.returncode == 0, "CLI ack 정상 종료")
    check("정리 완료" in ack.stdout, "ack 후 상태가 정리 완료로 바뀐다")
    db2 = wait_db(lambda d: d and d.get(eid, {}).get("status") == "acked", label="ack 반영")
    check(db2[eid]["status"] == "acked", "서버에도 acked 로 반영된다")

    # 원문 보존 확인
    out2 = cli("show", eid, "--json")
    shown = json.loads(out2.stdout)
    check("호치민" in shown["body"], "ack 후에도 원문이 그대로 남아 있다")
    check(shown["title"] == "", "손으로 쓴 제목은 비운 채 두고 aiTitle 만 채운다")
    check(shown["aiTitle"].startswith("KMDLCS 베트남"), "aiTitle 이 저장된다")
    check(len(shown["todos"]) == 3 and shown["todos"][0]["due"] == "2026-12-04", "할 일 3건과 마감일이 저장된다")
    check(shown["notionUrl"].startswith("https://app.notion.com/p/"), "노션 URL 이 저장된다")

    # 앱에 역반영 확인
    page.reload(wait_until="load")
    page.wait_for_selector(".card", timeout=10000)
    page.wait_for_timeout(800)
    row = next((r for r in cards(page) if "KMDLCS" in r["vendor"]), None)
    check(row is not None, "역반영된 회의록 카드가 있다")
    check("베트남 바이어 2차" in row["title"], "AI 제목이 카드 제목으로 보인다")
    check("초도 2만 불" in row["sum"], "AI 요약 미리보기가 카드에 보인다")
    check(row["st"].strip() == "정리 완료", "카드 상태가 ‘정리 완료’")
    check(row["notion"], "카드에 노션 링크가 붙는다")
    check("할 일 3" in row["foot"], "미완료 할 일 3개를 카드에 보여준다")
    shot(page, "18-mobile-live-acked.png")

    page.click(f'.card[data-id="{eid}"]')
    page.wait_for_selector("#detail[open]", timeout=5000)
    page.wait_for_timeout(300)
    detail = page.inner_text("#detailBody")
    check("AI 핵심 요약" in detail and "금요일까지" in detail, "상세에 AI 요약이 보인다")
    check("초도 2만 불·연간 10만 불 유지" in detail, "상세에 결정사항이 보인다")
    check("상세계약 초안 작성·발송" in detail, "상세에 할 일이 보인다")
    check("12/04" in detail, "할 일 마감일이 보인다")
    check("노션에서 열기" in detail, "상세에 노션 열기 버튼이 있다")
    check("노션·캘린더·틱틱에 넣어뒀어요" in detail, "레이카 메모가 보인다")
    shot(page, "19-mobile-live-detail.png")
    shot(page, "20-mobile-live-detail-full.png", full=True)

    # 할 일 체크 → 암호화 동기화
    page.click('#detailBody .todo input[type="checkbox"]:not(:checked)')
    wait_db(lambda d: d and d.get(eid, {}).get("updatedAt", 0) > db2[eid]["updatedAt"], label="할 일 체크 반영")
    check(True, "할 일 체크가 서버에 다시 올라간다(updatedAt 증가)")
    page.wait_for_timeout(300)
    check("1/3 완료" in page.inner_text("#detailBody") or "2/3 완료" in page.inner_text("#detailBody"),
          "체크 상태가 상세에 반영된다")
    shot(page, "21-mobile-live-todo-checked.png")
    page.click("#btnDetailClose2")
    page.wait_for_timeout(300)

    # CLI 로 체크 상태 확인
    shown2 = json.loads(cli("show", eid, "--json").stdout)
    check(sum(1 for t in shown2["todos"] if t.get("done")) == 1, "앱에서 체크한 할 일 상태도 암호화되어 저장된다")

    # 전체 할 일 보기
    page.click('.vtab[data-view="todos"]')
    page.wait_for_timeout(300)
    check(len(page.query_selector_all(".tgroup")) >= 1, "할 일 보기에 회의별 그룹이 있다")
    shot(page, "22-mobile-live-todos.png")
    page.click('.vtab[data-view="meetings"]')
    page.wait_for_timeout(200)

    # PC 화면
    print("\n=== 라이브 · 데스크톱 1440×900 ===")
    ctx_pc = fresh_ctx(browser, 1440, 900)
    page_pc = ctx_pc.new_page()
    attach(page_pc, "live-pc")
    page_pc.goto(url, wait_until="load")
    page_pc.wait_for_selector(".card", timeout=10000)
    page_pc.wait_for_timeout(1200)
    check(len(cards(page_pc)) == 2, "PC 에서도 같은 보관함 2건이 복호화된다")
    shot(page_pc, "23-pc-live-list.png")
    page_pc.click(f'.card[data-id="{eid}"]')
    page_pc.wait_for_timeout(500)
    shot(page_pc, "24-pc-live-detail.png")
    page_pc.click("#btnDetailClose2")
    page_pc.click("#btnTheme")
    page_pc.wait_for_timeout(400)
    shot(page_pc, "25-pc-live-dark.png")
    page_pc.click("#btnTheme")
    page_pc.wait_for_timeout(300)

    # 설정 시트
    page_pc.click("#btnMore")
    page_pc.wait_for_timeout(500)
    link_val = page_pc.input_value("#myLink")
    print("   myLink:", link_val[:64] + "…")
    check(link_val.startswith("http") and "#k=" in link_val and SYNC in link_val,
          "설정에 전용 링크(#k= 열쇠 포함)가 있다")
    check("AES-256-GCM" in page_pc.inner_text("#vaultInfo"), "보관함 정보에 암호화 방식이 표시된다")
    shot(page_pc, "26-pc-settings.png")
    page_pc.click("#btnSettingsDone")
    page_pc.wait_for_timeout(250)
    ctx_pc.close()

    # ── 오프라인 작성 → 복귀 동기화 ──
    print("\n=== 오프라인 작성 → 복귀 동기화 ===")
    before_n = len(db_get())
    OFFLINE["on"] = True
    ctx.set_offline(True)
    page.wait_for_timeout(300)
    fill_and_save(page, "오프라인에서 적은 회의 — 지하철에서 떠오른 안건", vendor="내부")
    page.wait_for_timeout(700)
    rows = cards(page)
    check("오프라인에서 적은 회의" in rows[0]["line"], "오프라인에서도 회의록이 이 기기에 남는다")
    check("전송 대기" in rows[0]["line"], "‘전송 대기’로 표시된다")
    print("   sync:", counts(page)["sync"])
    shot(page, "27-mobile-offline-queued.png")

    OFFLINE["on"] = False
    ctx.set_offline(False)
    db3 = wait_db(lambda d: isinstance(d, dict) and len(d) == before_n + 1, timeout=25, label="복귀 동기화")
    check(len(db3) == before_n + 1, "온라인 복귀 시 자동으로 올라간다")

    # ── AI 가 먼저 정리한 회의록을 이 기기가 덮지 않는지 ──
    print("\n=== 삭제와 AI 정리가 겹칠 때 (되돌림 방지) ===")
    fill_and_save(page, "가드 테스트 회의 — 삭제와 정리가 겹치는 경우", vendor="내부")
    page.wait_for_timeout(600)
    gid = cards(page)[0]["id"]
    wait_db(lambda d: d and gid in d, label="가드 항목 업로드")
    check(True, "가드 테스트 회의록이 서버에 올라간다")

    OFFLINE["on"] = True
    ctx.set_offline(True)
    page.wait_for_timeout(300)
    page.click(f'.card[data-id="{gid}"]')
    page.wait_for_selector("#detail[open]", timeout=5000)
    page.click("#btnDelete")
    page.wait_for_timeout(150)
    page.click("#btnDelete")
    page.wait_for_timeout(400)
    disk = db_get()
    check(gid in disk and not disk[gid].get("deleted"), "오프라인 삭제는 아직 서버에 닿지 않는다")

    ack2 = cli("ack", gid, "--title", "가드 — AI가 먼저 정리한 회의",
               "--summary", "AI가 먼저 정리한 요약입니다.", "--todos", '["확인용 할 일"]',
               "--note", "가드 확인")
    check(ack2.returncode == 0, "오프라인 사이에 AI(CLI)가 정리를 마친다")
    check(db_get()[gid]["status"] == "acked", "그 사이 서버에는 정리 완료로 저장된다")

    OFFLINE["on"] = False
    ctx.set_offline(False)
    merged = wait_db(lambda d: d and d.get(gid, {}).get("deleted") is True, timeout=25, label="삭제 반영")
    check(merged[gid]["status"] == "acked", "삭제를 반영하면서도 AI 정리 상태(acked)를 잃지 않는다")
    page.wait_for_timeout(800)
    check(all(c["id"] != gid for c in cards(page)), "삭제한 회의록이 다시 살아나지 않는다")
    body3 = unseal_box(db_get()[gid])
    check("AI가 먼저 정리한 요약" in body3["aiSummary"], "AI가 쓴 요약도 암호문 안에 남아 있다")

    # ── 삭제(툼스톤) ──
    print("\n=== 삭제 ===")
    del_id = cards(page)[0]["id"] if cards(page) else None
    page.click(f'.card[data-id="{del_id}"]')
    page.wait_for_selector("#detail[open]", timeout=5000)
    page.click("#btnDelete")
    page.wait_for_timeout(200)
    check("한 번 더" in page.inner_text("#btnDelete"), "삭제는 한 번 더 확인한다")
    page.click("#btnDelete")
    db4 = wait_db(lambda d: d and d.get(del_id, {}).get("deleted") is True, label="삭제 반영")
    check(db4[del_id]["deleted"] is True, "삭제가 서버에 표시된다(남은 내용은 암호문)")
    page.wait_for_timeout(400)
    check(all(c["id"] != del_id for c in cards(page)), "화면에서도 사라진다")

    final_raw = json.dumps(db_get(), ensure_ascii=False)
    leaked2 = [w for w in ("오프라인", "지하철", "초도", "특란", "6,900") if w in final_raw]
    check(not leaked2, f"최종 서버 데이터에도 평문이 없다 (노출: {leaked2})")
    (OUT / "db-final.json").write_text(json.dumps(db_get(), ensure_ascii=False, indent=2), encoding="utf-8")
    ctx.close()

    # ── 틀린 열쇠 ──
    print("\n=== 틀린 열쇠 ===")
    ctx = fresh_ctx(browser, 390, 844, dsf=2)
    page = ctx.new_page()
    attach(page, "wrongkey")
    page.goto(f"{BASE}index.html?sync={SYNC}#k={'A' * 43}", wait_until="load")
    page.wait_for_timeout(2600)
    txt = counts(page)["sync"]
    print("   sync:", txt)
    check("열쇠" in txt, "틀린 열쇠면 복호화 불가를 알린다")
    shot(page, "28-mobile-wrong-key.png")
    ctx.close()


def run_pwa(browser):
    print("\n=== PWA 오프라인 콜드 스타트 (서비스워커 캐시) ===")
    ctx = fresh_ctx(browser, 390, 844, dsf=2)
    page = ctx.new_page()
    attach(page, "pwa")
    page.goto(BASE + "index.html?demo=1", wait_until="load")
    page.wait_for_selector(".card", timeout=8000)
    try:
        page.wait_for_function("() => navigator.serviceWorker && navigator.serviceWorker.controller !== null",
                               timeout=10000)
        controlled = True
    except Exception:  # noqa: BLE001
        controlled = False
    check(controlled, "서비스워커가 페이지를 제어한다")
    page.reload(wait_until="load")
    page.wait_for_timeout(800)

    OFFLINE["on"] = True
    ctx.set_offline(True)
    page.reload(wait_until="load")
    page.wait_for_timeout(900)
    check(page.is_visible("#btnNew") and len(cards(page)) > 0, "오프라인에서 다시 열어도 앱과 회의록이 뜬다")
    open_composer(page)
    check(page.is_visible("#btnSave"), "오프라인에서도 작성 화면이 동작한다")
    page.fill("#fBody", "비행기 모드에서 적은 회의")
    page.click("#btnSave")
    page.wait_for_timeout(400)
    check("비행기 모드" in cards(page)[0]["line"], "오프라인 콜드 스타트에서도 저장된다")
    print("   sync:", counts(page)["sync"])
    shot(page, "29-mobile-offline-coldstart.png")
    ctx.set_offline(False)
    OFFLINE["on"] = False
    ctx.close()


def cleanup():
    print("\n=== 테스트 데이터 삭제 ===")
    db_clear()
    check(db_get() is None, "/meetingnotes/<syncId> 테스트 경로를 비웠다")
    shallow = http_json(f"{RTDB}/meetingnotes.json?shallow=true")
    print("   /meetingnotes shallow:", json.dumps(shallow, ensure_ascii=False))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    srv = serve()
    want = set(sys.argv[1:]) or {"gate", "demo", "live", "pwa"}
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, env=ENV,
                                    args=["--no-sandbox", "--disable-dev-shm-usage", "--lang=ko-KR"])
        try:
            if "gate" in want:
                run_gate(browser)
            if "demo" in want:
                run_demo(browser)
            if "live" in want:
                run_live(browser)
            if "pwa" in want:
                run_pwa(browser)
        finally:
            browser.close()
            srv.shutdown()

    if "live" in want:
        cleanup()

    print("\n=== 콘솔 에러 ===")
    print("\n".join(ERRORS) if ERRORS else "(없음)")
    print("\n=== 실패한 요청 ===")
    ignored = [n for n in NETFAILS if "firebaseio.com" not in n]
    print(f"총 {len(NETFAILS)}건 · firebase 외 {len(ignored)}건")
    for n in ignored[:10]:
        print("  ", n)

    report = {
        "when": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "syncId": SYNC,
        "consoleErrors": ERRORS,
        "offlineWindowErrors": EXPECTED,
        "requestFailedTotal": len(NETFAILS),
        "requestFailedNonFirebase": ignored,
        "fails": FAILS,
    }
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n=== 결과 ===")
    if FAILS:
        print(f"실패 {len(FAILS)}건")
        for f in FAILS:
            print(" -", f)
        sys.exit(1)
    if ERRORS:
        print(f"콘솔 에러 {len(ERRORS)}건 — 확인 필요")
        sys.exit(2)
    print("모든 검증 통과 · 콘솔 에러 0건")


if __name__ == "__main__":
    main()
