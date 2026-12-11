#!/usr/bin/env python3
"""yamause_icon.png から ../yamause_sprite.py を生成する（Pillow + numpy が必要）。

  .tmp/venv/bin/python yamause-anim/tools/build_sprite.py

黒目を白で塗りつぶし、背景(白)ごと縮小した RGB を zlib+base64 で埋め込む。
複数サイズを生成し、黒目・瞬き・尻尾の揺れは実行時(yamause_anim.py)に描く。
"""

from __future__ import annotations

import base64
import zlib
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

HERE = Path(__file__).resolve().parent
SIZES = [40, 56, 72, 92, 124]  # スプライト全体の高さ(px)。実行時に端末の高さへ合わせて選ぶ

im = Image.open(HERE / "yamause_icon.png").convert("RGB")
a = np.asarray(im).astype(np.int32)
h, w, _ = a.shape
white = (a.min(axis=2) >= 225)

# --- 背景: 四隅から白を塗り広げる ---------------------------------------
bg = np.zeros((h, w), bool)
dq = deque([(0, 0), (0, w - 1), (h - 1, 0), (h - 1, w - 1)])
while dq:
    y, x = dq.popleft()
    if not (0 <= y < h and 0 <= x < w) or bg[y, x] or not white[y, x]:
        continue
    bg[y, x] = True
    dq.extend(((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)))

# --- 白目: 背景でない白の連結成分のうち大きい 2 つ ----------------------
lab = np.zeros((h, w), int)
comps: list[list[tuple[int, int]]] = []
for sy in range(h):
    for sx in range(w):
        if white[sy, sx] and not bg[sy, sx] and lab[sy, sx] == 0:
            n = len(comps) + 1
            pts = []
            dq = deque([(sy, sx)])
            while dq:
                y, x = dq.popleft()
                if not (0 <= y < h and 0 <= x < w):
                    continue
                if lab[y, x] or not white[y, x] or bg[y, x]:
                    continue
                lab[y, x] = n
                pts.append((y, x))
                dq.extend(((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)))
            comps.append(pts)
comps.sort(key=len, reverse=True)
eyes = []  # (cx, cy, rx, ry) 元画像座標
for pts in comps[:2]:
    ys = [p[0] for p in pts]
    xs = [p[1] for p in pts]
    eyes.append(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2,
                 (max(xs) - min(xs)) / 2 + 0.5, (max(ys) - min(ys)) / 2 + 0.5))
eyes.sort(key=lambda e: e[0])  # 左, 右

# 黒目の元位置（目の中心からのずれ）: 黒い画素の重心
yy, xx = np.mgrid[0:h, 0:w]
dark = a.max(axis=2) < 70
pupil_off = []
for cx, cy, rx, ry in eyes:
    inside = ((xx - cx) / (rx * 0.97)) ** 2 + ((yy - cy) / (ry * 0.97)) ** 2 <= 1
    # 輪郭を避けるため内側 70% で重心を取る
    core = ((xx - cx) / (rx * 0.75)) ** 2 + ((yy - cy) / (ry * 0.75)) ** 2 <= 1
    m = dark & core
    pupil_off.append((float(xx[m].mean() - cx), float(yy[m].mean() - cy)))
    a[inside] = 255  # 黒目を消して白目にする

# --- 切り出して複数サイズに縮小 -----------------------------------------
fig = ~bg
ys, xs = np.where(fig)
y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
crop = Image.fromarray(a.astype(np.uint8)).crop((x0, y0, x1, y1))
skin = tuple(int(v) for v in np.median(a[(~bg) & (a.max(axis=2) > 100) & (a.min(axis=2) < 200)], axis=0))

out_lines = ['"""自動生成: tools/build_sprite.py（直接編集しない）"""\n']
out_lines.append(f"SKIN = {skin!r}\n")
out_lines.append("# 高さ(px)昇順。各要素: dict(W, H, EYES=[(cx, cy, rx, ry)], DATA)\nSPRITES = [")
for total_h in SIZES:
    pad = max(2, round(total_h * 0.045))
    fig_h = total_h - 2 * pad
    scale = fig_h / (y1 - y0)
    fig_w = round((x1 - x0) * scale)
    sw, sh = fig_w + 2 * pad, total_h
    # 先に 2 倍で LANCZOS → BOX で縮めると細い線が残りやすい。最後に軽くシャープ。
    small = crop.resize((fig_w, fig_h), Image.LANCZOS).filter(
        ImageFilter.UnsharpMask(radius=0.8, percent=70, threshold=2)
    )
    canvas = Image.new("RGB", (sw, sh), (255, 255, 255))
    canvas.paste(small, (pad, pad))
    sprite_eyes = [
        (round(float((cx - x0) * scale + pad), 2), round(float((cy - y0) * scale + pad), 2),
         round(float(rx * scale), 2), round(float(ry * scale), 2))
        for cx, cy, rx, ry in eyes
    ]
    data = base64.b64encode(zlib.compress(canvas.tobytes(), 9)).decode()
    chunks = [data[i:i + 100] for i in range(0, len(data), 100)]
    out_lines.append(f"    dict(W={sw}, H={sh}, EYES={sprite_eyes!r}, DATA=(")
    out_lines.extend(f'        "{c}"' for c in chunks)
    out_lines.append("    )),")
    if total_h == SIZES[-1]:
        canvas.resize((sw * 6, sh * 6), Image.NEAREST).save(HERE.parent.parent / ".tmp" / "sprite_preview.png")
out_lines.append("]\n")
(HERE.parent / "yamause_sprite.py").write_text("\n".join(out_lines))
print("ok", SIZES, skin)
