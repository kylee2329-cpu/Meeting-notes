#!/usr/bin/env python3
"""
회의록 사진 첨부 검증 — 실제 보관함은 건드리지 않는다.

  · 별도 테스트 보관함(state/test-photo.json, 새 syncId·열쇠)으로만 돌린다
  · 사진 첨부 → 압축(긴 변 1280px·WebP) → 저장 → 목록 📷 배지 → 상세 썸네일 →
    라이트박스 크게 보기 → 사진 지우기 → 다른 기기(새 브라우저)에서 다시 보기
  · 서버에는 암호문만 있는지, 사진이 암호문 안에 있는지 직접 복호화해 확인
  · CLI: pending --json 이 base64 로 도배되지 않는지 / --save-photos 로 파일이 나오는지 /
    ack 가 사진을 지우지 않는지
  · 사진 없던 예전 회의록(하위 호환)이 그대로 보이는지
  · 끝나면 테스트 보관함만 지운다

  python3 tools/verify_photos.py
"""
from __future__ import annotations

import base64
import json
import os
import struct
import subprocess
import sys
import threading
import time
import urllib.request
import zlib
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from playwright.sync_api import sync_playwright

ROOT = Path("/workspace/work/meeting-notes")
OUT = ROOT / "screenshots"
TMP = ROOT / "verify"
PORT = 8794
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

STATE_FILE = ROOT / "state" / "test-photo.json"
FAILS: list[str] = []
ERRORS: list[str] = []

# 저장 공간 부족을 흉내 낸다 — 첫 저장만 실패하고, 사진을 덜어내면 다시 성공한다
QUOTA_STUB = """
(() => {
  const orig = Storage.prototype.setItem;
  window.__quotaLeft = 0;
  Storage.prototype.setItem = function (key, value) {
    if (window.__quotaLeft > 0 && String(key).indexOf('items') >= 0) {
      window.__quotaLeft -= 1;
      throw new DOMException('quota exceeded', 'QuotaExceededError');
    }
    return orig.call(this, key, value);
  };
})();
"""


# ── 테스트 보관함 ──────────────────────────────────────────────
def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def new_state() -> dict:
    st = {
        "syncId": "mn" + b64u(os.urandom(8)).lower()[:14].replace("-", "x").replace("_", "y"),
        "key": b64u(os.urandom(32)),
        "baseUrl": BASE,
        "note": "사진 첨부 검증용 임시 보관함 (검증 끝나면 지운다)",
    }
    st["link"] = f"{BASE}index.html?sync={st['syncId']}#k={st['key']}"
    STATE_FILE.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
    return st


def unseal_box(state: dict, box: dict) -> dict:
    def raw(s: str) -> bytes:
        return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))

    key = raw(state["key"])
    return json.loads(AESGCM(key).decrypt(raw(box["iv"]), raw(box["ct"]), None).decode())


def db_get(state: dict):
    url = f"{RTDB}/meetingnotes/{state['syncId']}/items.json"
    with urllib.request.urlopen(url, timeout=15) as res:
        body = res.read().decode()
        return json.loads(body) if body else None


def db_clear(state: dict):
    req = urllib.request.Request(f"{RTDB}/meetingnotes/{state['syncId']}.json", method="DELETE")
    with urllib.request.urlopen(req, timeout=15):
        pass


# ── 테스트 사진 ────────────────────────────────────────────────
def make_png(path: Path, w: int, h: int, noise: bool = False) -> Path:
    rows = []
    rnd = 12345
    for y in range(h):
        row = bytearray([0])
        for x in range(w):
            if noise:  # 사진처럼 압축이 잘 안 되는 그림
                rnd = (rnd * 1103515245 + 12345) & 0x7FFFFFFF
                row += bytes((rnd & 0xFF, (rnd >> 8) & 0xFF, (rnd >> 16) & 0xFF))
            else:
                row += bytes(((x * 255) // w, (y * 255) // h, ((x + y) * 255) // (w + h)))
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 6))
    png += chunk(b"IEND", b"")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)
    return path


# ── 서버 / 도구 ────────────────────────────────────────────────
class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def serve():
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), partial(Quiet, directory=str(ROOT)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def check(cond, msg):
    print(("  ✅ " if cond else "  ❌ ") + msg)
    if not cond:
        FAILS.append(msg)
    return bool(cond)


def attach(page, tag):
    def on_console(m):
        if m.type == "error":
            ERRORS.append(f"[{tag}] {m.text}")

    page.on("console", on_console)
    page.on("pageerror", lambda e: ERRORS.append(f"[{tag} pageerror] {e}"))


def shot(page, name, full=False):
    OUT.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(OUT / name), full_page=full)
    print(f"  📸 screenshots/{name}")


def cli(state: dict, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(ROOT / "tools" / "meetingnotes_cli.py"),
         "--state", str(state), *args],
        capture_output=True, text=True, cwd=str(ROOT), timeout=120,
    )


# ── 브라우저 ───────────────────────────────────────────────────
def photos_js(scope: str = ".photos--grid"):
    return """(sel) => Array.from(document.querySelectorAll(sel + ' .photo')).map(p => {
        const img = p.querySelector('img');
        return { src: (img && img.getAttribute('src') || '').slice(0, 30),
                 nw: img ? img.naturalWidth : 0, nh: img ? img.naturalHeight : 0,
                 size: (p.querySelector('.photo__size') || {}).textContent || '' };
    })"""


def run(state: dict, imgs: list[Path]):
    ctx = None
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, env=ENV,
                                    args=["--no-sandbox", "--disable-dev-shm-usage", "--lang=ko-KR"])
        try:
            ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                                      service_workers="block", timezone_id="Asia/Seoul", locale="ko-KR")
            page = ctx.new_page()
            attach(page, "photo")
            page.goto(state["link"], wait_until="load")
            page.wait_for_timeout(1200)

            # ── 1. 작성 화면에서 사진 첨부 ──
            print("\n=== 작성 화면 · 사진 첨부 ===")
            page.click("#btnNew")
            page.wait_for_selector("#composer[open]")
            page.fill("#fTitle", "포추아 용기 시안 — 3차 회의")
            page.fill("#fAttendees", "김영진 대표님, 디자인팀")
            page.click('#fVendor .chip[data-vendor="포추아"]')
            page.fill("#fBody", "용기 5,000개 전체 충전 여부는 다음 주 화요일까지 확정.\n"
                                "컬러는 무광 화이트 + 골드 라인으로. 시안 사진 두 장 첨부.")
            before = page.eval_on_selector_all("#fPhotos .photo", "els => els.length")
            check(before == 0, "처음엔 사진 줄이 비어 있다")
            check(page.is_visible("#btnPhotoCam"), "회의 원문 칸에 카메라 버튼이 바로 보인다")
            shot(page, "31-mobile-composer-photo-empty.png")

            page.set_input_files("#fPhotoInput", [str(x) for x in imgs])
            page.wait_for_function("() => document.querySelectorAll('#fPhotos .photo').length === 2", timeout=20000)
            page.wait_for_timeout(400)
            got = page.evaluate(photos_js(), "#fPhotos")
            print("  첨부:", [(g["src"], g["nw"], g["nh"], g["size"]) for g in got])
            check(len(got) == 2, "사진 2장이 작성 화면에 붙는다")
            check(all(g["src"].startswith("data:image/webp") for g in got),
                  "브라우저에서 WebP 로 압축된다")
            check(all(max(g["nw"], g["nh"]) <= 1280 for g in got),
                  f"긴 변이 1280px 이하로 줄어든다 (실제 {[(g['nw'], g['nh']) for g in got]})")
            hint = page.inner_text("#photoHint")
            check("2/6" in hint, f"장수 안내가 바뀐다 ({hint})")
            sizes = page.evaluate("() => Array.from(document.querySelectorAll('#fPhotos .photo__size')).map(e => e.textContent)")
            print("  사진 크기:", sizes)
            page.eval_on_selector("#fPhotos", "e => e.scrollIntoView({block:'center'})")
            page.wait_for_timeout(400)
            shot(page, "32-mobile-composer-photo-2.png")
            page.eval_on_selector("#fBody", "e => e.scrollIntoView({block:'center'})")
            page.wait_for_timeout(200)

            # 한 장 빼기 → 다시 넣기
            page.click("#fPhotos .photo__x")
            page.wait_for_timeout(250)
            check(page.eval_on_selector_all("#fPhotos .photo", "els => els.length") == 1,
                  "사진 한 장을 뺄 수 있다")
            page.set_input_files("#fPhotoInput", [str(imgs[1])])
            page.wait_for_function("() => document.querySelectorAll('#fPhotos .photo').length === 2", timeout=20000)
            page.wait_for_timeout(300)

            page.click("#btnSave")
            page.wait_for_selector("#composer[open]", state="detached", timeout=5000)
            page.wait_for_timeout(1500)

            # ── 2. 목록 카드 · 동기화 ──
            print("\n=== 저장 → 목록 카드 ===")
            card = page.eval_on_selector(".card", """e => ({
                text: e.innerText.replace(/\\s+/g,' '), id: e.dataset.id })""")
            print("  카드:", card["text"][:110])
            check("📷 2" in card["text"], "카드에 사진 2장 배지가 붙는다")
            shot(page, "33-mobile-list-photo-badge.png")

            item_id = card["id"]
            end = time.time() + 20
            row = None
            while time.time() < end:
                disk = db_get(state) or {}
                if item_id in disk and disk[item_id].get("status"):
                    row = disk[item_id]
                    break
                time.sleep(0.5)
            check(row is not None, "사진이 붙은 회의록이 서버에 올라간다")
            body = unseal_box(state, row)
            raw_item = json.dumps(disk, ensure_ascii=False)
            live = [x for x in body.get("photos", []) if not x.get("deleted")]
            check(len(live) == 2, f"암호문 안에 사진 2장이 함께 들어 있다 (실제 {len(live)})")
            check(all(len(x.get("data", "")) > 1000 for x in live), "사진 데이터가 base64 로 담겨 있다")
            check(all((x.get("w") or 0) <= 1280 and (x.get("h") or 0) <= 1280 for x in live),
                  "저장된 사진도 1280px 이하")
            check("data:image" not in raw_item and "iVBORw0KGgo" not in raw_item,
                  "서버에는 사진 평문·data URL 이 없다(암호문만)")
            each_kb = [len(x["data"]) * 3 // 4 // 1024 for x in live]
            total_kb = sum(each_kb)
            print(f"  사진 장당: {each_kb}KB · 합계 약 {total_kb}KB · 항목 페이로드 {len(row['ct'])}자")
            check(all(k <= 220 for k in each_kb), f"사진 한 장이 220KB 이하 ({each_kb})")
            check(total_kb < 700, f"사진 2장 합계가 가볍다 ({total_kb}KB)")

            # ── 3. 상세 · 썸네일 · 라이트박스 ──
            print("\n=== 상세 · 크게 보기 ===")
            page.click(f'.card[data-id="{item_id}"]')
            page.wait_for_selector("#detail[open]")
            page.wait_for_timeout(500)
            grid = page.evaluate(photos_js(), ".photos--grid")
            check(len(grid) == 2, "상세에 썸네일 2장이 보인다")
            check(page.is_visible(".block--photos"), "상세에 사진 칸이 있다")
            shot(page, "34-mobile-detail-photos.png")

            page.click(".photos--grid .photo__open")
            page.wait_for_selector("#lightbox[open]", timeout=4000)
            page.wait_for_timeout(400)
            dims = page.eval_on_selector("#lightImg", "i => ({nw: i.naturalWidth, nh: i.naturalHeight, src: i.src.slice(0, 30)})")
            check(dims["nw"] > 0 and dims["src"].startswith("data:image/webp"), "사진이 크게 열린다")
            check("1 / 2" in page.inner_text("#lightCount"), "몇 번째 사진인지 보인다")
            shot(page, "35-mobile-lightbox.png")
            page.click("#lightNext")
            page.wait_for_timeout(300)
            check("2 / 2" in page.inner_text("#lightCount"), "다음 사진으로 넘어간다")
            page.click("#lightClose")
            page.wait_for_timeout(300)
            check(not page.eval_on_selector("#lightbox", "e => e.open"), "라이트박스가 닫힌다")

            # ── 4. 상세에서 사진 더 붙이기 ──
            print("\n=== 상세에서 사진 추가 ===")
            page.set_input_files("#dPhotoInput", [str(imgs[0])])
            page.wait_for_function(
                "() => document.querySelectorAll('.photos--grid .photo').length === 3", timeout=20000)
            page.wait_for_timeout(1200)
            check(len(page.evaluate(photos_js(), ".photos--grid")) == 3, "회의록을 연 뒤에도 사진을 더 붙일 수 있다")
            shot(page, "36-mobile-detail-photos-3.png")

            # ── 5. 사진 하나 지우기 ──
            print("\n=== 사진 지우기 ===")
            page.click(".photos--grid .photo__x")
            page.wait_for_timeout(200)
            check("지움?" in page.inner_text(".photos--grid .photo__x"),
                  "사진 삭제는 한 번 더 확인한다")
            page.click(".photos--grid .photo__x")
            page.wait_for_timeout(600)
            check(len(page.evaluate(photos_js(), ".photos--grid")) == 2, "사진이 화면에서 사라진다")
            end = time.time() + 20
            body2 = None
            while time.time() < end:
                disk = db_get(state) or {}
                if item_id in disk:
                    body2 = unseal_box(state, disk[item_id])
                    live2 = [x for x in body2.get("photos", []) if not x.get("deleted")]
                    if len(live2) == 2:
                        break
                time.sleep(0.5)
            check(body2 is not None and len([x for x in body2.get("photos", []) if not x.get("deleted")]) == 2,
                  "지운 사진이 다른 기기에도 반영된다(암호문 안에서 deleted)")
            check(len([x for x in body2.get("photos", []) if x.get("deleted")]) == 1,
                  "지운 사진은 표시만 남고 데이터는 비운다")

            ctx.close()
            ctx = None

            # ── 6. 다른 기기에서 열기 ──
            print("\n=== 다른 기기(새 브라우저)에서 열기 ===")
            ctx = browser.new_context(viewport={"width": 1280, "height": 900},
                                      service_workers="block", timezone_id="Asia/Seoul", locale="ko-KR")
            page2 = ctx.new_page()
            attach(page2, "photo-pc")
            page2.goto(state["link"], wait_until="load")
            page2.wait_for_timeout(1800)
            check(page2.eval_on_selector_all(".card", "e => e.length") >= 1, "다른 기기에 회의록이 보인다")
            page2.click(f'.card[data-id="{item_id}"]')
            page2.wait_for_selector("#detail[open]")
            page2.wait_for_timeout(700)
            check(len(page2.evaluate(photos_js(), ".photos--grid")) == 2, "다른 기기에도 사진 2장이 보인다")
            shot(page2, "37-pc-detail-photos.png")
            page2.keyboard.press("Escape")
            page2.wait_for_timeout(300)

            # 다크 모드 한 장
            page2.click("#btnTheme")
            page2.wait_for_timeout(300)
            page2.click(f'.card[data-id="{item_id}"]')
            page2.wait_for_selector("#detail[open]")
            page2.wait_for_timeout(500)
            shot(page2, "38-pc-detail-photos-dark.png")
            ctx.close()
            ctx = None

            # ── 7. 하위 호환 — 사진 없는 예전 회의록 ──
            print("\n=== CLI (사진이 붙은 채로 정리 대기일 때) ===")
            run_cli(state, item_id)

            print("\n=== 예전 회의록(사진 없음) 하위 호환 ===")
            state_path = str(STATE_FILE)
            ack = cli(state_path, "ack", item_id, "--title", "포추아 용기 시안 3차 — 사진 유지 확인",
                      "--summary", "CLI 가 정리본을 되돌려 써도 사진이 그대로 남는지 확인.",
                      "--decisions", '["무광 화이트 + 골드 라인으로 확정"]',
                      "--todos", '[{"text":"용기 5,000개 충전 확정","due":"2026-12-08"}]',
                      "--note", "사진 확인")
            check(ack.returncode == 0, f"CLI ack 가 성공한다 ({ack.stderr.strip()[:80]})")
            body3 = unseal_box(state, db_get(state)[item_id])
            live3 = [x for x in body3.get("photos", []) if not x.get("deleted")]
            check(len(live3) == 2, "ack 후에도 사진 2장이 그대로 남는다")
            check(body3["aiTitle"].startswith("포추아 용기 시안 3차"),
                  "ack 의 제목이 사진과 함께 저장된다")
            check(db_get(state)[item_id]["status"] == "acked", "ack 로 정리 완료가 된다")

            # 사진 없는 회의록을 CLI 없이 화면에서 만들고 확인 (하위 호환)
            page3 = browser.new_context(viewport={"width": 390, "height": 844},
                                        service_workers="block").new_page()
            attach(page3, "photo-compat")
            page3.goto(state["link"], wait_until="load")
            page3.wait_for_timeout(1600)
            page3.click("#btnNew")
            page3.wait_for_selector("#composer[open]")
            page3.fill("#fBody", "사진 없이 적은 회의 — 하위 호환 확인")
            page3.click("#btnSave")
            page3.wait_for_timeout(1400)
            no_photo = page3.eval_on_selector(".card", "e => e.innerText.replace(/\\s+/g,' ')")
            check("📷" not in no_photo, "사진 없는 회의록에는 사진 배지가 없다")
            page3.click(".card")
            page3.wait_for_selector("#detail[open]")
            page3.wait_for_timeout(400)
            check(page3.is_visible(".block--photos"), "사진 칸은 늘 있고 ‘없음’으로 보인다")
            check("없음" in page3.inner_text(".block--photos .block__title"),
                  "사진이 없으면 ‘없음’으로 표시한다")
            page3.close()

            # ── 8. 이 기기 저장 공간이 모자를 때 — 사진 원본은 서버에 남는다 ──
            print("\n=== 저장 공간이 모자를 때 (사진 원본은 서버에) ===")
            qctx = browser.new_context(viewport={"width": 390, "height": 844},
                                       service_workers="block", locale="ko-KR")
            qctx.add_init_script(QUOTA_STUB)
            qp = qctx.new_page()
            attach(qp, "quota")
            puts: list[str] = []
            qp.on("request", lambda r: puts.append(f"{r.method} {r.url}") if r.method in ("PUT", "PATCH", "DELETE") else None)
            qp.goto(state["link"], wait_until="load")
            qp.wait_for_timeout(1600)
            qp.click("#btnNew")
            qp.wait_for_selector("#composer[open]")
            qp.fill("#fTitle", "공간 테스트 — 사진 있는 회의 A")
            qp.fill("#fBody", "A 회의 원문")
            qp.set_input_files("#fPhotoInput", [str(imgs[1])])
            qp.wait_for_function("() => document.querySelectorAll('#fPhotos .photo').length === 1", timeout=20000)
            qp.click("#btnSave")
            qp.wait_for_timeout(2500)
            a_id = qp.eval_on_selector(".card", "e => e.dataset.id")
            wait = time.time() + 20
            while time.time() < wait:
                disk = db_get(state) or {}
                if a_id in disk:
                    break
                time.sleep(0.4)
            check(a_id in (db_get(state) or {}), "사진 있는 회의 A 가 서버에 올라간다")

            qp.evaluate("window.__quotaOn = true")
            stored_before = qp.evaluate("() => JSON.parse(localStorage.getItem('mn.items.v1') || '{}')")
            cand = [x for x in stored_before.get("items", [])
                    if not x.get("queued") and any(not p.get("deleted") and p.get("data") for p in x.get("photos") or [])]
            cand.sort(key=lambda x: x.get("updatedAt") or 0)
            old_id = cand[0]["id"] if cand else None
            check(old_id is not None, "공간을 비울 오래된 사진 회의록이 있다")
            qp.evaluate("window.__quotaLeft = 1")
            qp.click("#btnNew")
            qp.wait_for_selector("#composer[open]")
            qp.fill("#fTitle", "공간 테스트 — 사진 있는 회의 B")
            qp.fill("#fBody", "B 회의 원문")
            qp.set_input_files("#fPhotoInput", [str(imgs[0])])
            qp.wait_for_function("() => document.querySelectorAll('#fPhotos .photo').length === 1", timeout=20000)
            qp.click("#btnSave")
            qp.wait_for_timeout(1500)
            toast_txt = qp.inner_text("#toast")
            print("  토스트:", toast_txt)
            check("공간" in toast_txt, "공간이 모자라면 조용히 실패하지 않고 알린다")
            stored = qp.evaluate("() => JSON.parse(localStorage.getItem('mn.items.v1') || '{}')")
            a_row = next((x for x in stored.get("items", []) if x["id"] == a_id), None)
            old_row = next((x for x in stored.get("items", []) if x["id"] == old_id), None)
            if check(a_row is not None, "회의 A 가 이 기기에 남아 있다"):
                check(all((p.get("data") or "") for p in a_row.get("photos", []) if not p.get("deleted")),
                      "방금 만든 회의의 사진은 그대로 저장된다")
            if check(old_row is not None, "오래된 회의록도 이 기기에 남아 있다"):
                check(old_row.get("photosOffline") is True, "오래된 회의록의 사진 원본만 이 기기에서 비웠다")
                check(all(not (p.get("data") or "") for p in old_row.get("photos", []) if not p.get("deleted")),
                      "그 사진 데이터만 비워졌다")
            a_server = unseal_box(state, db_get(state)[old_id])
            check(len([p for p in a_server.get("photos", []) if not p.get("deleted") and p.get("data")]) >= 1,
                  "공간이 모자라도 서버의 사진은 그대로다")

            qp.evaluate("window.__quotaOn = false")
            qp.eval_on_selector(f'.card[data-id="{old_id}"]', "e => e.click()")
            qp.wait_for_selector("#detail[open]")
            qp.wait_for_function(
                "() => document.querySelectorAll('.photos--grid .photo__img').length >= 1", timeout=15000)
            check(len(qp.evaluate(photos_js(), ".photos--grid")) >= 1,
                  "다시 열면 서버에서 사진을 받아 원래대로 보여 준다")
            check(not puts or all(old_id not in u for u in puts),
                  f"사진을 비운 상태로 서버를 덮어쓰지 않는다 ({puts})")
            a_server2 = unseal_box(state, db_get(state)[old_id])
            check(len([p for p in a_server2.get("photos", []) if not p.get("deleted") and p.get("data")]) >= 1,
                  "되받은 뒤에도 서버 사진은 지워지지 않는다")
            shot(qp, "39-mobile-quota-recovered.png")
            qctx.close()

        finally:
            if ctx:
                ctx.close()
            browser.close()


def run_cli(state: dict, item_id: str):
    print("\n=== CLI ===")
    r = cli(str(STATE_FILE), "pending", "--json")
    print("  pending --json 길이:", len(r.stdout), "자")
    check(r.returncode == 0, "pending --json 이 동작한다")
    try:
        data = json.loads(r.stdout)
    except json.JSONDecodeError:
        data = []
        check(False, "pending --json 이 JSON 이다")
    got = [x for x in data if x["id"] == item_id]
    check(bool(got), "대기 중 항목이 JSON 에 있다")
    if got:
        it = got[0]
        check(it.get("photoCount") == 2, f"사진 장수가 photoCount 로 온다 ({it.get('photoCount')})")
        check(all("data" not in p for p in it.get("photos", [])), "기본 JSON 에는 base64 원본이 없다")
        check(all(p.get("w") and p.get("h") and p.get("size") for p in it.get("photos", [])),
              "사진 메타(크기·바이트)가 온다")
        check(len(r.stdout) < 20000, f"출력이 base64 로 도배되지 않는다 ({len(r.stdout)}자)")

    r2 = cli(str(STATE_FILE), "list")
    check("사진: 2장" in r2.stdout, "목록 텍스트에 사진 장수가 나온다")

    outdir = TMP / "photos"
    if outdir.exists():
        for f in outdir.iterdir():
            f.unlink()
    r3 = cli(str(STATE_FILE), "show", item_id, "--json", "--save-photos", str(outdir))
    saved = sorted(outdir.glob("*")) if outdir.exists() else []
    print("  저장된 파일:", [f.name for f in saved])
    check(r3.returncode == 0 and len(saved) == 2, "show --save-photos 로 사진 2장이 파일로 나온다")
    check(all(f.read_bytes()[:4] == b"RIFF" or f.read_bytes()[:2] == b"\xff\xd8" for f in saved),
          "꺼낸 파일이 진짜 WebP/JPEG 이다")
    try:
        meta = json.loads(r3.stdout)
        check(all("file" in p for p in meta.get("photos", [])),
              "JSON 의 사진 항목에 저장 경로(file)가 붙는다")
    except json.JSONDecodeError:
        check(False, "show --json 이 JSON 이다")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    TMP.mkdir(parents=True, exist_ok=True)
    state = new_state()
    print("테스트 보관함:", state["syncId"])
    imgs = [make_png(TMP / "photo-a.png", 2600, 1950),
            make_png(TMP / "photo-b.png", 900, 1200, noise=True)]
    print("테스트 사진:", [(p.name, f"{p.stat().st_size // 1024}KB") for p in imgs])

    srv = serve()
    try:
        run(state, imgs)
    finally:
        srv.shutdown()
        print("\n=== 테스트 보관함 정리 ===")
        try:
            db_clear(state)
            check(db_get(state) is None, "테스트 보관함을 비웠다(실제 보관함은 건드리지 않음)")
        except Exception as exc:  # noqa: BLE001
            print("  정리 실패:", exc)
        STATE_FILE.unlink(missing_ok=True)

    print("\n=== 콘솔 에러 ===")
    print("\n".join(ERRORS) if ERRORS else "(없음)")
    print("\n=== 결과 ===")
    if FAILS:
        print(f"실패 {len(FAILS)}건")
        for f in FAILS:
            print(" -", f)
        sys.exit(1)
    print("모든 사진 첨부 검증 통과")


if __name__ == "__main__":
    main()
