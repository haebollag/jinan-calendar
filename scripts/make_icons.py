#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""진안 달력 PWA 아이콘 5종을 Pillow로 직접 렌더링 (외부 이미지 API 사용 안 함).

디자인: 따뜻한 한지빛(주황 그라데이션) 위에 달력 한 장 —
고리 두 개, 3색 점(축제·체험 / 교육·강연 / 주민참여)이 찍힌 날짜 줄.
"""
from PIL import Image, ImageDraw

BG_TOP = (196, 115, 63)   # #c4733f
BG_BOT = (140, 67, 32)    # #8c4320
CREAM = (255, 247, 232)
PAPER = (255, 250, 240)
INK = (94, 58, 30)
FEST = (232, 128, 64)     # 축제·체험
EDU = (74, 156, 104)      # 교육·강연
CIVIC = (86, 122, 214)    # 주민참여
RING = (255, 232, 200)


def render(size, maskable=False, apple=False):
    S = size * 4
    k = 0.80 if maskable else 0.92
    radius = 0 if (maskable or apple) else int(S * 0.225)

    # 세로 그라데이션 배경
    grad = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    for y in range(S):
        t = y / (S - 1)
        c = tuple(int(BG_TOP[i] * (1 - t) + BG_BOT[i] * t) for i in range(3))
        gd.line([(0, y), (S, y)], fill=c + (255,))

    mask = Image.new("L", (S, S), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle([0, 0, S - 1, S - 1], radius=radius, fill=255)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(img)

    def P(v):
        """1024 기준 좌표 → 실제 픽셀 (가운데 정렬 + k 배율)"""
        return int((512 + (v - 512) * k) * S / 1024)

    def box(x0, y0, x1, y1):
        return [P(x0), P(y0), P(x1), P(y1)]

    # 달력 종이
    d.rounded_rectangle(box(212, 262, 812, 800), radius=P(212 + 72) - P(212), fill=PAPER)
    # 상단 머리 띠
    d.rounded_rectangle(box(212, 262, 812, 392), radius=P(212 + 72) - P(212), fill=CREAM)
    d.rectangle(box(212, 340, 812, 392), fill=CREAM)

    # 고리 두 개
    for cx in (360, 664):
        rr = (P(cx + 26) - P(cx - 26)) // 2
        d.rounded_rectangle(box(cx - 26, 190, cx + 26, 330), radius=rr, fill=RING)
        rr2 = max(2, (P(cx + 14) - P(cx - 14)) // 2)
        d.rounded_rectangle(box(cx - 14, 208, cx + 14, 312), radius=rr2, fill=BG_BOT)

    # 제목 줄 (짧은 막대)
    d.rounded_rectangle(box(288, 430, 520, 462), radius=P(462 - 430) // 2, fill=INK)

    # 날짜 줄: 점 3개 + 주(週) 격자
    rows_y = [540, 660]
    cols_x = [318, 446, 574, 702]
    colors = [[FEST, EDU, CIVIC, None], [EDU, None, FEST, CIVIC]]
    for r, y in enumerate(rows_y):
        for c, x in enumerate(cols_x):
            col = colors[r][c]
            if col is None:
                d.rounded_rectangle(box(x - 26, y - 26, x + 26, y + 26), radius=12,
                                    outline=(226, 214, 196), width=max(2, S // 300))
            else:
                rr = P(x + 34) - P(x)
                d.ellipse(box(x - 34, y - 34, x + 34, y + 34), fill=col)

    return img.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    import os
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    render(192).save(os.path.join(root, "icon-192.png"))
    render(512).save(os.path.join(root, "icon-512.png"))
    render(512, maskable=True).save(os.path.join(root, "icon-maskable-512.png"))
    render(180, apple=True).convert("RGB").save(os.path.join(root, "apple-touch-icon.png"))
    render(32).save(os.path.join(root, "favicon-32.png"))
    print("icons done")
