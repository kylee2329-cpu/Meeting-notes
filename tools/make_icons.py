#!/usr/bin/env python3
"""회의록 앱 아이콘 생성 — 회의 노트 카드 + '회의록' 라벨 (PIL)

기존 5종 앱(비서실·OOTD·투두·밤메모·도쿄)과 같은 결:
짙은 바탕 위에 심볼, 그 아래 한글 이름을 굵게.
실행: python3 tools/make_icons.py
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).resolve().parent.parent / "assets"
OUT.mkdir(parents=True, exist_ok=True)

S = 1024          # 작업 해상도
FONT = "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.otf"

INK_TOP = (12, 18, 32)
INK_BOTTOM = (28, 44, 74)
CREAM = (255, 246, 226)
ACCENT = (125, 155, 255)
NAVY = (18, 27, 45)


def lerp(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def gradient(size, top, bottom):
    img = Image.new("RGB", (1, size))
    for y in range(size):
        img.putpixel((0, y), lerp(top, bottom, y / max(1, size - 1)))
    return img.resize((size, size))


def rounded_mask(size, radius):
    m = Image.new("L", (size, size), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
    return m


def build(px, maskable=False):
    W = S
    bg = gradient(W, INK_TOP, INK_BOTTOM).convert("RGBA")

    # 위쪽 광원
    glow = Image.new("L", (W, W), 0)
    ImageDraw.Draw(glow).ellipse([-W * 0.2, -W * 0.42, W * 0.95, W * 0.5], fill=110)
    glow = glow.filter(ImageFilter.GaussianBlur(W * 0.11))
    glow = glow.point(lambda v: int(v * 0.5))
    bg = Image.composite(Image.new("RGBA", (W, W), (86, 116, 196, 255)), bg, glow)

    d = ImageDraw.Draw(bg)
    scale = 0.86 if maskable else 1.0
    cx = W / 2

    def X(v):
        return cx + (v - 500) * scale

    def Y(v):
        return W / 2 + (v - 500) * scale

    # ── 노트 카드 ──
    card = [X(300), Y(150), X(700), Y(505)]
    d.rounded_rectangle(card, radius=int(46 * scale), fill=CREAM)

    # 상단 컬러 띠 (인디고)
    band_bottom = int(Y(150) + 92 * scale)
    band = [X(300), Y(150), X(700), band_bottom]
    d.rounded_rectangle(band, radius=int(46 * scale), fill=ACCENT)
    d.rectangle([X(300), band_bottom - int(50 * scale), X(700), band_bottom], fill=ACCENT)

    # 띠 안의 점 세 개 (회의 참석자 느낌)
    dot_y = (Y(150) + band_bottom) / 2
    for i, vx in enumerate((400, 455, 510)):
        r = 13 * scale
        d.ellipse([X(vx) - r, dot_y - r, X(vx) + r, dot_y + r], fill=CREAM)

    # 본문 줄
    for i, (vy, wx) in enumerate(((255, 350), (318, 350), (381, 170))):
        lw = int(30 * scale)
        d.rounded_rectangle(
            [X(360), Y(vy), X(360 + wx), Y(vy) + lw],
            radius=lw // 2,
            fill=NAVY if i < 2 else (110, 128, 160),
        )

    # 체크 표시 (오른쪽 아래 — 정리된 할 일)
    cw = int(10 * scale)
    d.line([X(556), Y(452), X(586), Y(482), X(650), Y(392)],
           fill=(58, 196, 138), width=cw, joint="curve")

    # ── 라벨 '회의록' ──
    size = int(248 * scale)
    font = ImageFont.truetype(FONT, size)
    text = "회의록"
    stroke = max(1, int(size * 0.030))
    bbox = d.textbbox((0, 0), text, font=font, stroke_width=stroke)
    tw = bbox[2] - bbox[0]
    tx = cx - tw / 2 - bbox[0]
    ty = Y(760) - (bbox[3] - bbox[1]) / 2 - bbox[1]
    d.text((tx, ty), text, font=font, fill=CREAM, stroke_width=stroke, stroke_fill=CREAM)

    if not maskable:
        out = Image.new("RGBA", (W, W), (0, 0, 0, 0))
        out.paste(bg, (0, 0), rounded_mask(W, int(W * 0.235)))
        bg = out

    return bg.resize((px, px), Image.LANCZOS)


def main():
    build(512).save(OUT / "icon-512.png")
    build(192).save(OUT / "icon-192.png")
    build(180).save(OUT / "icon-180.png")
    build(512, maskable=True).save(OUT / "icon-maskable-512.png")
    build(64).save(OUT / "favicon.png")
    print("icons ->", OUT)


if __name__ == "__main__":
    main()
