"""@yamause アイコンの 16bit 風ドット絵を、元イラストから生成する。

1. 元画像の外周から背景を塗りつぶしてシルエットを確定
2. 高解像度の画素を色分類(体/白目/鼻/暗線)し、セルごとに多数決で縮小
3. 外周に 1px アウトライン、体色に陰影を付けて整数倍に拡大

使い方: python tools/make_pixel_icon.py [元画像] [出力パス] [論理サイズ] [倍率]
"""

import sys
from collections import Counter, deque
from pathlib import Path

from PIL import Image

SRC = Path(__file__).with_name("yamause_icon.png")

OUT = (58, 36, 38)
BODY = (145, 109, 97)
LIGHT = (176, 139, 124)
SHADE = (108, 78, 72)
NOSE = (240, 150, 170)
WHITE = (255, 255, 255)
PUPIL = (24, 16, 20)
BGC = (214, 232, 220)


def classify(c):
    r, g, b = c
    if r > 215 and g > 215 and b > 215:
        return "white"
    if r > 200 and r - g > 50 and b > 130:
        return "pink"
    if r < 95 and g < 85:
        return "dark"
    return "body"


def render(src: Path, n: int, pad: int = 2) -> Image.Image:
    """元画像から n×n の透過ドット絵(RGBA)を作る。"""
    im = Image.open(src).convert("RGB")
    W, H = im.size
    p = im.load()

    # 背景を外周から塗りつぶし(白に近い画素のみ通過)
    bg = [[False] * W for _ in range(H)]
    dq = deque()
    for x in range(W):
        dq.extend([(x, 0), (x, H - 1)])
    for y in range(H):
        dq.extend([(0, y), (W - 1, y)])
    while dq:
        x, y = dq.popleft()
        if not (0 <= x < W and 0 <= y < H) or bg[y][x]:
            continue
        if classify(p[x, y]) != "white":
            continue
        bg[y][x] = True
        dq.extend([(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)])

    # シルエット bbox
    xs = [x for y in range(H) for x in range(W) if not bg[y][x]]
    ys = [y for y in range(H) for x in range(W) if not bg[y][x]]
    l, r, t, b = min(xs), max(xs) + 1, min(ys), max(ys) + 1
    inner = n - pad * 2
    side = max(r - l, b - t)
    cell = side / inner
    ox = (l + r) / 2 - side / 2
    oy = (t + b) / 2 - side / 2

    grid = [[None] * n for _ in range(n)]
    for gy in range(n):
        for gx in range(n):
            x0 = ox + (gx - pad) * cell
            y0 = oy + (gy - pad) * cell
            cnt = Counter()
            tot = 0
            for yy in range(int(y0), int(y0 + cell) + 1):
                for xx in range(int(x0), int(x0 + cell) + 1):
                    tot += 1
                    if 0 <= xx < W and 0 <= yy < H and not bg[yy][xx]:
                        cnt[classify(p[xx, yy])] += 1
                    else:
                        cnt["bg"] += 1
            inside = tot - cnt["bg"]
            if inside < tot * 0.5:
                continue
            f = lambda k: cnt[k] / inside
            if f("pink") > 0.3:
                grid[gy][gx] = NOSE
            elif f("white") > 0.4:
                grid[gy][gx] = WHITE
            elif f("dark") > 0.3:
                grid[gy][gx] = PUPIL if f("dark") > 0.7 else OUT
            else:
                grid[gy][gx] = BODY

    # 体色の陰影: 右/下が外側に面していれば影、左/上ならハイライト
    def outside(x, y):
        return not (0 <= x < n and 0 <= y < n) or grid[y][x] is None

    for y in range(n):
        for x in range(n):
            if grid[y][x] != BODY:
                continue
            e = [outside(x + dx, y + dy) or grid[y + dy][x + dx] in (OUT,)
                 for dx, dy in ((1, 0), (0, 1), (-1, 0), (0, -1))]
            if e[0] or e[1]:
                grid[y][x] = SHADE
            elif e[2] or e[3]:
                grid[y][x] = LIGHT
    # 影を 2px 幅に(体の右・下側を厚く)
    snap = [row[:] for row in grid]
    for y in range(n):
        for x in range(n):
            if snap[y][x] == BODY:
                rt = snap[y][x + 1] if x + 1 < n else None
                dn = snap[y + 1][x] if y + 1 < n else None
                if rt == SHADE or dn == SHADE:
                    grid[y][x] = SHADE if (x + y) > n * 0.8 else BODY

    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    ip = img.load()
    sil = set()
    for y in range(n):
        for x in range(n):
            if grid[y][x] is not None:
                ip[x, y] = grid[y][x] + (255,)
                sil.add((x, y))
    for x, y in sil:
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            q = (x + dx, y + dy)
            if q not in sil and 0 <= q[0] < n and 0 <= q[1] < n:
                ip[q] = OUT + (255,)

    return img


def main():
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else SRC
    out_path = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("assets/yamause_pixel_16bit.png")
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 64
    scale = int(sys.argv[4]) if len(sys.argv) > 4 else 8
    img = render(src, n)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path.with_name(out_path.stem + f"_{n}px.png"))
    img.resize((n * scale, n * scale), Image.NEAREST).save(
        out_path.with_name(out_path.stem + "_transparent.png")
    )
    flat = Image.new("RGBA", (n, n), BGC + (255,))
    flat.alpha_composite(img)
    flat.resize((n * scale, n * scale), Image.NEAREST).save(out_path)
    print(f"saved: {out_path}")


if __name__ == "__main__":
    main()
