#!/usr/bin/env python3
"""
meetingnotes_cli.py — 회의록 보관함을 레이카(셸)에서 읽고 정리본을 되돌려 쓰는 CLI.

  · 읽기: 복호화해서 대기 중(pending) 회의록을 본다
  · 쓰기: AI 정리본(제목·요약·결정사항·할 일·노션 URL)을 암호화해 되돌려 넣는다

사용 예)
  python3 tools/meetingnotes_cli.py list
  python3 tools/meetingnotes_cli.py pending --json
  python3 tools/meetingnotes_cli.py ack m_abc123 \
      --title "KMDLCS 월요회의 — 베트남 바이어" \
      --summary "…" \
      --decisions '["초도 2만 불 진행","금주 계약 초안"]' \
      --todos '[{"text":"계약 초안 작성","due":"2026-12-04"}]' \
      --notion-url "https://app.notion.com/p/…" \
      --note "노션·캘린더·틱틱에 넣어뒀어요"
  python3 tools/meetingnotes_cli.py done m_abc123

보관함 정보는 기본적으로 state/sync.json 에서 읽는다(--state 로 다른 파일 지정).
열쇠는 그 파일에만 있고 서버에는 암호문만 남는다.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError:  # pragma: no cover
    sys.exit("cryptography 패키지가 필요합니다:  pip install cryptography")

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STATE = ROOT / "state" / "sync.json"
RTDB = "https://pickle-office-c7e87-default-rtdb.firebaseio.com"
TIMEOUT = 15

STATUS_LABEL = {"pending": "정리 대기", "acked": "정리 완료", "done": "정리 완료"}
STATUS_MARK = {"pending": "○", "acked": "●", "done": "●"}


# ── 암호 ──────────────────────────────────────────────────────
def b64u_to_bytes(s: str) -> bytes:
    s = str(s).replace("-", "+").replace("_", "/")
    s += "=" * (-len(s) % 4)
    return base64.b64decode(s)


def bytes_to_b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def seal(key: bytes, value: dict) -> dict:
    iv = os.urandom(12)
    ct = AESGCM(key).encrypt(iv, json.dumps(value, ensure_ascii=False).encode(), None)
    return {"v": 2, "iv": bytes_to_b64u(iv), "ct": bytes_to_b64u(ct)}


def unseal(key: bytes, box: dict) -> dict | None:
    if not isinstance(box, dict) or box.get("v") != 2 or not box.get("iv") or not box.get("ct"):
        return None
    try:
        pt = AESGCM(key).decrypt(b64u_to_bytes(box["iv"]), b64u_to_bytes(box["ct"]), None)
        return json.loads(pt.decode())
    except Exception:
        return None


# ── 보관함 ────────────────────────────────────────────────────
def load_state(path: Path) -> dict:
    if not path.exists():
        sys.exit(f"보관함 정보가 없습니다: {path}")
    cfg = json.loads(path.read_text(encoding="utf-8"))
    if not cfg.get("syncId") or not cfg.get("key"):
        sys.exit(f"state 파일에 syncId/key 가 없습니다: {path}")
    return cfg


def items_url(cfg: dict, item_id: str | None = None) -> str:
    base = f"{RTDB}/meetingnotes/{cfg['syncId']}/items"
    if item_id is None:
        return f"{base}.json"
    return f"{base}/{urllib.request.quote(item_id, safe='')}.json"


def http(url: str, method: str = "GET", body=None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as res:
            raw = res.read().decode() or "null"
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        sys.exit(f"동기화 서버 오류 ({exc.code}) — {url}")
    except urllib.error.URLError as exc:
        sys.exit(f"서버에 닿지 않습니다: {exc.reason}")


def normalize_todo(t) -> dict | None:
    if isinstance(t, str):
        text, due = t, ""
        if "|" in t:
            text, due = [x.strip() for x in t.split("|", 1)]
        elif " @" in t:
            text, due = [x.strip() for x in t.rsplit(" @", 1)]
        text = text.strip()
    elif isinstance(t, dict):
        text = str(t.get("text", "")).strip()
        due = str(t.get("due", "")).strip()
    else:
        return None
    if not text:
        return None
    out = {"text": text[:300], "done": bool(t.get("done")) if isinstance(t, dict) else False}
    if due:
        out["due"] = due[:20]
    return out


def parse_list(raw: str | None) -> list | None:
    """'[{"a":1}]' 같은 JSON 배열 또는 줄바꿈 목록을 받는다."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return []
    if text.startswith("["):
        try:
            data = json.loads(text)
            return data if isinstance(data, list) else [data]
        except json.JSONDecodeError:
            pass
    out = []
    for line in text.splitlines():
        line = line.strip()
        for mark in ("- ", "* ", "☐ ", "□ ", "[ ] "):
            if line.startswith(mark):
                line = line[len(mark):].strip()
        line = line.lstrip("0123456789.)·").strip()
        if line:
            out.append(line)
    return out


def parse_todos(raw: str | None) -> list | None:
    data = parse_list(raw)
    if data is None:
        return None
    todos = []
    for item in data:
        todo = normalize_todo(item)
        if todo:
            todos.append(todo)
    return todos


def read_items(cfg: dict) -> tuple[dict, list[dict]]:
    """(원본 맵, 복호화된 목록) — 열쇠가 틀린 항목은 제외한다."""
    raw = http(items_url(cfg)) or {}
    key = b64u_to_bytes(cfg["key"])
    out, unreadable = [], 0
    for item_id, box in raw.items():
        body = unseal(key, box)
        if body is None:
            unreadable += 1
            continue
        item = {
            "id": item_id,
            "title": str(body.get("title", "")),
            "date": str(body.get("date", "")),
            "vendor": str(body.get("vendor", "")),
            "attendees": str(body.get("attendees", "")),
            "body": str(body.get("body", "")),
            "aiTitle": str(body.get("aiTitle", "")),
            "aiSummary": str(body.get("aiSummary", "")),
            "decisions": body.get("decisions") or [],
            "todos": body.get("todos") or [],
            "notionUrl": str(body.get("notionUrl", "")),
            "reikaNote": str(body.get("reikaNote", "")),
            "status": box.get("status", "pending"),
            "createdAt": int(box.get("createdAt") or 0),
            "updatedAt": int(box.get("updatedAt") or 0),
            "deleted": bool(box.get("deleted")),
        }
        out.append(item)
    if unreadable and not out:
        sys.exit("열쇠가 맞지 않습니다 — state/sync.json 의 key 를 확인하세요.")
    return raw, out


def pick(items: list[dict], ref: str) -> dict:
    """id 전체 또는 앞자리로 한 건을 고른다 (앞자리가 겹치면 후보를 보여준다)."""
    ref = str(ref)
    exact = [i for i in items if i["id"] == ref]
    if exact:
        return exact[0]
    cand = [i for i in items if i["id"].startswith(ref)]
    if len(cand) == 1:
        return cand[0]
    if not cand:
        sys.exit(f"그런 회의록이 없습니다: {ref}")
    print(f"'{ref}' 로 시작하는 회의록이 {len(cand)}개입니다. 더 길게 적어주세요:")
    for i in cand:
        print(f"  {i['id']}  {i['title'] or i['aiTitle'] or i['body'][:40]}")
    sys.exit(1)


def save_item(cfg: dict, item: dict, **patch) -> dict:
    """한 건만 다시 봉인해 items/<id> 에 올린다 — 다른 회의록은 건드리지 않는다."""
    key = b64u_to_bytes(cfg["key"])
    body = {
        "title": item["title"],
        "date": item["date"],
        "vendor": item["vendor"],
        "attendees": item["attendees"],
        "body": item["body"],
        "aiTitle": item["aiTitle"],
        "aiSummary": item["aiSummary"],
        "decisions": item["decisions"],
        "todos": item["todos"],
        "notionUrl": item["notionUrl"],
        "reikaNote": item["reikaNote"],
    }
    body.update({k: v for k, v in patch.items() if k in body})
    status = patch.get("status", item["status"])
    box = seal(key, body)
    box.update({
        "status": status,
        "createdAt": item["createdAt"],
        "updatedAt": int(time.time() * 1000),
        "deleted": bool(item.get("deleted")),
    })
    http(items_url(cfg, item["id"]), "PUT", box)
    return {**item, **body, "status": status, "updatedAt": box["updatedAt"]}


# ── 출력 ──────────────────────────────────────────────────────
def ago(ts_ms: int) -> str:
    if not ts_ms:
        return "?"
    diff = max(0, time.time() - ts_ms / 1000)
    m = int(diff // 60)
    if m < 1:
        return "방금"
    if m < 60:
        return f"{m}분 전"
    h = m // 60
    if h < 24:
        return f"{h}시간 전"
    d = h // 24
    if d == 1:
        return "어제"
    if d < 7:
        return f"{d}일 전"
    return time.strftime("%m/%d", time.localtime(ts_ms / 1000))


def print_item(it: dict, *, full: bool = False) -> None:
    title = it["title"] or it["aiTitle"] or "(제목 없음)"
    mark = STATUS_MARK.get(it["status"], "○")
    left = sum(1 for t in it["todos"] if not t.get("done"))
    print(f"{mark} [{it['vendor'] or '-'}] {it['date'] or '?'} · {title}")
    print(f"   {STATUS_LABEL.get(it['status'], it['status'])} · id {it['id']}"
          + (f" · 할 일 {left}개 남음" if it["todos"] else ""))
    if it["attendees"]:
        print(f"   참석: {it['attendees']}")
    if it["aiSummary"]:
        print(f"   요약: {it['aiSummary']}")
    if it["decisions"]:
        print("   결정사항:")
        for idx, dec in enumerate(it["decisions"], 1):
            print(f"     {idx}. {dec}")
    if it["todos"]:
        print("   할 일:")
        for t in it["todos"]:
            box = "x" if t.get("done") else " "
            due = f"  (~{t['due']})" if t.get("due") else ""
            print(f"     [{box}] {t['text']}{due}")
    if it["notionUrl"]:
        print(f"   노션: {it['notionUrl']}")
    if it["reikaNote"]:
        print(f"   └ 레이카: {it['reikaNote']}")
    if full:
        print("   ── 원문 ──")
        for line in (it["body"] or "").splitlines():
            print(f"   {line}")
    print()


def main() -> None:
    ap = argparse.ArgumentParser(description="회의록 보관함 CLI (읽기 · AI 정리본 반영 · 상태 변경)")
    ap.add_argument("--state", default=os.environ.get("MEETINGNOTES_STATE", str(DEFAULT_STATE)),
                    help="보관함 정보 파일 (기본 state/sync.json)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list", help="회의록 목록")
    p_list.add_argument("--status", default="all", choices=["all", "pending", "acked", "done"])
    p_list.add_argument("--vendor", default=None, help="업체 이름으로 거르기")
    p_list.add_argument("--limit", type=int, default=0)
    p_list.add_argument("--json", action="store_true", help="JSON 으로 출력")
    p_list.add_argument("--full", action="store_true", help="원문까지 출력")

    p_pending = sub.add_parser("pending", help="정리 대기(pending)만 (list --status pending)")
    p_pending.add_argument("--limit", type=int, default=0)
    p_pending.add_argument("--json", action="store_true")
    p_pending.add_argument("--full", action="store_true")

    p_show = sub.add_parser("show", help="한 건 자세히")
    p_show.add_argument("ref", help="회의록 id (앞자리만 적어도 됨)")
    p_show.add_argument("--json", action="store_true")

    p_ack = sub.add_parser("ack", help="AI 정리본(제목·요약·결정·할 일·노션 URL)을 되돌려 쓰고 정리 완료로")
    p_ack.add_argument("ref", help="회의록 id (앞자리만 적어도 됨)")
    p_ack.add_argument("--title", default=None, help="다듬은 회의 제목 (비어 있던 제목을 채운다)")
    p_ack.add_argument("--summary", default=None, help="핵심 요약")
    p_ack.add_argument("--decisions", default=None, help="결정사항: JSON 배열 또는 줄바꿈 목록")
    p_ack.add_argument("--todos", default=None, help='할 일: [{"text":"…","due":"YYYY-MM-DD"}] 또는 줄바꿈 목록')
    p_ack.add_argument("--notion-url", default=None, help="노션 페이지 URL")
    p_ack.add_argument("--note", default=None, help="레이카 한 줄 메모")
    p_ack.add_argument("--quiet", action="store_true")

    p_done = sub.add_parser("done", help="정리 완료(손으로 마무리)로 표시")
    p_done.add_argument("ref")
    p_done.add_argument("--quiet", action="store_true")

    p_reopen = sub.add_parser("reopen", help="다시 정리 대기로")
    p_reopen.add_argument("ref")
    p_reopen.add_argument("--quiet", action="store_true")

    args = ap.parse_args()
    cfg = load_state(Path(args.state))

    if args.cmd in ("list", "pending"):
        _, items = read_items(cfg)
        items = [i for i in items if not i["deleted"]]
        status = "pending" if args.cmd == "pending" else args.status
        if status != "all":
            items = [i for i in items if i["status"] == status]
        if getattr(args, "vendor", None):
            items = [i for i in items if i["vendor"] == args.vendor]
        items.sort(key=lambda i: ({"pending": 0, "acked": 1, "done": 2}.get(i["status"], 3),
                                  -int((i["date"] or "0").replace("-", "") or 0)))
        if args.limit:
            items = items[:args.limit]
        if args.json:
            print(json.dumps(items, ensure_ascii=False, indent=2))
        elif not items:
            print("회의록이 없습니다.")
        else:
            for it in items:
                print_item(it, full=getattr(args, "full", False))
        return

    _, items = read_items(cfg)
    target = pick([i for i in items if not i["deleted"]], args.ref)

    if args.cmd == "show":
        if args.json:
            print(json.dumps(target, ensure_ascii=False, indent=2))
        else:
            print_item(target, full=True)
        return

    if args.cmd == "done":
        saved = save_item(cfg, target, status="done")
    elif args.cmd == "reopen":
        saved = save_item(cfg, target, status="pending")
    else:
        patch = {"status": "acked"}
        if args.title is not None:
            patch["aiTitle"] = args.title.strip()[:120]
        if args.summary is not None:
            patch["aiSummary"] = args.summary.strip()[:3000]
        decisions = parse_list(args.decisions)
        if decisions is not None:
            patch["decisions"] = [str(d)[:500] for d in decisions if str(d).strip()][:40]
        todos = parse_todos(args.todos)
        if todos is not None:
            patch["todos"] = todos[:60]
        if args.notion_url is not None:
            patch["notionUrl"] = args.notion_url.strip()[:600]
        if args.note is not None:
            patch["reikaNote"] = args.note.strip()[:500]
        saved = save_item(cfg, target, **patch)

    if not args.quiet:
        print_item(saved)


if __name__ == "__main__":
    main()
