#!/usr/bin/env python3
"""GitHub の yamause アイコン（茶色いネズミ）をターミナルで動かす。

アイコン画像から作ったスプライト(yamause_sprite.py)を、半ブロック文字 `▀` と
トゥルーカラー(24bit)で表示し、黒目・瞬き・ゆれ・尻尾を実行時に動かす。標準ライブラリのみ。

  python3 yamause_anim.py                # Ctrl-C で終了
  python3 yamause_anim.py --seconds 10
"""

from __future__ import annotations

import argparse
import base64
import math
import shutil
import signal
import sys
import time
import zlib

import yamause_sprite as sp

BG = (255, 255, 255)
LINE = (43, 34, 32)
RGB = tuple[int, int, int]


class Sprite:
    """端末の高さに合わせて選んだスプライト 1 枚分。"""

    def __init__(self, d: dict) -> None:
        self.W, self.H, self.eyes = d["W"], d["H"], d["EYES"]
        self.k = self.H / 64  # 基準(64px)に対する倍率
        raw = zlib.decompress(base64.b64decode("".join(d["DATA"])))
        w = self.W
        self.px: list[list[RGB]] = [
            [tuple(raw[(y * w + x) * 3 : (y * w + x) * 3 + 3]) for x in range(w)]  # type: ignore[misc]
            for y in range(self.H)
        ]
        # 尻尾側(右下)ほど大きく揺らすための重み
        self.wag = [
            [
                max(0.0, (x - w * 0.62) / (w * 0.38)) * max(0.0, (y - self.H * 0.55) / (self.H * 0.45))
                for x in range(w)
            ]
            for y in range(self.H)
        ]
        self.pupil_r = 0.55 * min(r for _, _, rx, ry in self.eyes for r in (rx, ry))


def pick_sprite(max_px_height: int | None) -> Sprite:
    """max_px_height 以下で最大のスプライトを選ぶ（入らなければ最小）。"""
    cands = sorted(sp.SPRITES, key=lambda d: d["H"])
    ok = [d for d in cands if max_px_height is None or d["H"] <= max_px_height]
    return Sprite(ok[-1] if ok else cands[0])


# 視線の見どころ: (開始秒, 向き(dx, dy))。(0.6, -0.5) が元アイコンの視線
LOOKS = [
    (0.0, (0.6, -0.5)),
    (2.5, (-1.0, 0.1)),
    (4.0, (0.1, 1.0)),
    (5.5, (1.0, 0.3)),
    (7.5, (-0.7, -1.0)),
    (9.5, (0.6, -0.5)),
]
PERIOD = 12.0


def smooth(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def gaze(t: float) -> tuple[float, float]:
    t %= PERIOD
    prev = cur = LOOKS[0][1]
    start = 0.0
    for s, v in LOOKS:
        if t >= s:
            prev, cur, start = cur, v, s
    k = smooth((t - start) / 0.3)
    return (prev[0] + (cur[0] - prev[0]) * k, prev[1] + (cur[1] - prev[1]) * k)


def blink_amount(t: float) -> float:
    """0=開く 1=閉じる。3.4 秒ごとに瞬き。"""
    p = t % 3.4
    return math.sin(p / 0.2 * math.pi) if p < 0.2 else 0.0


def mix(a: RGB, b: RGB, k: float) -> RGB:
    return (
        int(a[0] + (b[0] - a[0]) * k),
        int(a[1] + (b[1] - a[1]) * k),
        int(a[2] + (b[2] - a[2]) * k),
    )


def render(S: Sprite, t: float) -> list[list[RGB]]:
    W, H, k = S.W, S.H, S.k
    bob = round(math.sin(t * 2.4) * k)
    amp = 2.4 * k
    gx, gy = gaze(t)
    blink = blink_amount(t)
    pr = S.pupil_r
    sub = 3 if k < 1.4 else 4

    # 1) スプライトを配置（上下ゆれ + 尻尾側を横に揺らす変位場）
    g: list[list[RGB]] = []
    for y in range(H):
        sy = y - bob
        if not (0 <= sy < H):
            g.append([BG] * W)
            continue
        src, wag = S.px[sy], S.wag[y]
        row = list(src)
        osc = amp * math.sin(t * 3.6 - y * 0.12 / k)
        for x in range(W):
            wv = wag[x]
            if wv > 0.0:
                sx = x - round(osc * wv)
                row[x] = src[sx] if 0 <= sx < W else BG
        g.append(row)

    # 2) 目: 黒目(サブピクセルで滑らかに) と瞼
    for cx, cy, rx, ry in S.eyes:
        cy += bob
        px = cx + gx * (rx - pr - 0.4 * k)
        py = cy + gy * (ry - pr - 0.4 * k)
        for y in range(int(cy - ry - 2), int(cy + ry + 3)):
            for x in range(int(cx - rx - 2), int(cx + rx + 3)):
                if not (0 <= x < W and 0 <= y < H):
                    continue
                fx, fy = x + 0.5, y + 0.5
                if ((fx - cx) / rx) ** 2 + ((fy - cy) / ry) ** 2 > 1.0:
                    continue
                hit = 0
                for i in range(sub):
                    for j in range(sub):
                        sx_ = x + (i + 0.5) / sub
                        sy_ = y + (j + 0.5) / sub
                        if (sx_ - px) ** 2 + (sy_ - py) ** 2 <= pr**2:
                            hit += 1
                c = mix((255, 255, 255), LINE, hit / (sub * sub))
                # ハイライト（黒目の左上寄り）
                if (fx - (px - 0.35 * pr)) ** 2 + (fy - (py - 0.35 * pr)) ** 2 <= (0.28 * pr) ** 2 + 0.3:
                    c = (255, 255, 255)
                g[y][x] = c
        if blink > 0.05:
            m = 0.8 * k
            for y in range(int(cy - ry - 2), int(cy + ry + 3)):
                for x in range(int(cx - rx - 2), int(cx + rx + 3)):
                    if not (0 <= x < W and 0 <= y < H):
                        continue
                    fx, fy = x + 0.5, y + 0.5
                    if ((fx - cx) / (rx + m)) ** 2 + ((fy - cy) / (ry + m)) ** 2 > 1:
                        continue
                    d = abs(fy - cy)
                    open_half = (ry + m) * (1 - blink)
                    if d > open_half + 0.6 * k:
                        g[y][x] = sp.SKIN
                    elif d > open_half - 0.4 * k:
                        g[y][x] = LINE

    # 3) きらっと光るスパーク（右上で周期的に）
    s = (t % 4.0) / 4.0
    if s < 0.4:
        r = int(math.sin(s / 0.4 * math.pi) * 3 * k)
        cx, cy = W - round(6 * k), round(6 * k)
        for d in range(-r, r + 1):
            for x, y in ((cx + d, cy), (cx, cy + d)):
                if 0 <= x < W and 0 <= y < H:
                    g[y][x] = (255, 200, 90)
    return g


def to_ansi(g: list[list[RGB]]) -> str:
    H, W = len(g), len(g[0])
    lines = []
    for y in range(0, H - 1, 2):
        out = []
        last = None
        for x in range(W):
            key = (g[y][x], g[y + 1][x])
            if key != last:
                out.append("\x1b[38;2;%d;%d;%dm\x1b[48;2;%d;%d;%dm" % (*key[0], *key[1]))
                last = key
            out.append("▀")
        out.append("\x1b[0m")
        lines.append("".join(out))
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="yamause をターミナルで動かす")
    ap.add_argument("--seconds", type=float, default=0, help="0 なら Ctrl-C まで")
    ap.add_argument("--fps", type=float, default=15)
    ap.add_argument("--height", type=int, default=0, help="表示行数。0 なら端末の高さに合わせる")
    args = ap.parse_args()

    rows = args.height or max(8, shutil.get_terminal_size().lines - 2)
    S = pick_sprite(rows * 2)

    if not sys.stdout.isatty():
        print(to_ansi(render(S, 0.0)))  # パイプ時は 1 フレームだけ出力
        return 0

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    sys.stdout.write("\x1b[?1049h\x1b[?25l")
    t0 = time.monotonic()
    try:
        while True:
            t = time.monotonic() - t0
            if args.seconds and t >= args.seconds:
                break
            sys.stdout.write("\x1b[H" + to_ansi(render(S, t)) + "\n yamause  (Ctrl-C で終了)")
            sys.stdout.flush()
            time.sleep(max(0.0, 1 / args.fps - ((time.monotonic() - t0) - t)))
    except KeyboardInterrupt:
        pass
    finally:
        sys.stdout.write("\x1b[0m\x1b[?25h\x1b[?1049l")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
