#!/bin/sh
# 회의록 자동 정리(5분) — '정리 대기(pending)' 가 있는지 확인하는 check.
#
#   바뀐 점: 예전에는 items.json 을 통째로 내려받아 1MB 를 넘으면 실패(exit 2)했다.
#   사진이 붙은 회의록은 한 건이 1MB 를 쉽게 넘어서, 그대로 두면 자동 정리가 멈춘다.
#   지금은 items.json?shallow=true 로 id 목록만(수백 바이트) 받고,
#   항목마다 status(작은 값)만 확인한다. 사진이 몇 장이든 내려받는 양이 거의 늘지 않는다.
#
#   exit 0 = 대기 항목 있음(stdout 에 JSON) · exit 1 = 없음 · exit 2 = 확인 실패
set -e
python3 - <<'PY'
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

RTDB = "https://pickle-office-c7e87-default-rtdb.firebaseio.com"
STATE_CANDIDATES = [
    Path("../work/meeting-notes/state/sync.json"),
    Path("../../work/meeting-notes/state/sync.json"),
    Path("/workspace/work/meeting-notes/state/sync.json"),
]


def get(url):
    req = urllib.request.Request(url, headers={
        "Accept": "application/json",
        "Accept-Encoding": "identity",
        "User-Agent": "MeetingNotesCheck/2.0",
    })
    with urllib.request.urlopen(req, timeout=15) as res:
        raw = res.read(65537)
    if len(raw) > 65536:
        raise ValueError("값이 예상보다 큼")
    text = raw.decode("utf-8")
    return json.loads(text) if text else None


try:
    state_path = next((p for p in STATE_CANDIDATES if p.exists()), None)
    if state_path is None:
        raise ValueError("work/meeting-notes/state/sync.json 을 찾을 수 없음")

    cfg = json.loads(state_path.read_text(encoding="utf-8"))
    sync_id = str(cfg.get("syncId") or "").strip()
    if not sync_id:
        raise ValueError("state/sync.json 에 syncId 가 없음")

    base = f"{RTDB}/meetingnotes/{urllib.parse.quote(sync_id, safe='')}/items"

    # 1) id 목록만 — 항목이 커도(사진 포함) 여기는 수백 바이트
    ids = get(base + ".json?shallow=true")
    if not ids:
        sys.exit(1)  # 보관함이 비어 있음 — 열 것이 없다
    if not isinstance(ids, dict):
        raise ValueError("예상과 다른 응답 형식")

    # 2) 항목마다 status(짧은 문자열)만 확인 — 사진 본문은 내려받지 않는다
    pending = []
    for item_id in ids:
        path = f"{base}/{urllib.parse.quote(str(item_id), safe='')}"
        if get(path + "/status.json") != "pending":
            continue
        if get(path + "/deleted.json") is True:
            continue
        pending.append({
            "id": item_id,
            "createdAt": get(path + "/createdAt.json"),
            "updatedAt": get(path + "/updatedAt.json"),
        })

    if pending:
        pending.sort(key=lambda p: p.get("createdAt") or 0)
        print(json.dumps({"pending_count": len(pending), "items": pending}, ensure_ascii=False))
        sys.exit(0)
    sys.exit(1)
except (OSError, ValueError, TypeError, KeyError) as err:
    print(f"Meeting-notes check failed: {err}", file=sys.stderr)
    sys.exit(2)
PY
