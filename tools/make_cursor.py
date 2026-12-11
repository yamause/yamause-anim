#!/usr/bin/env python3
"""yamause の Windows 用アニメーションカーソル(.ani / .cur)を生成する。

ネズミが指示棒を持ち、棒の先端がホットスポット。しっぽだけがゆらゆら揺れる。

  .tmp/venv/bin/python tools/make_cursor.py            # cursor/ に出力(.cur/.ani 直下、frames/ と preview/ に分離)
  .tmp/venv/bin/python tools/make_cursor.py --verify   # 生成した .ani/.cur の構造を検証
"""

from __future__ import annotations

import argparse
import math
import struct
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_pixel_icon as mpi  # noqa: E402

SIZE = 48  # カーソルのキャンバス(px)
BODY_N = 40  # ネズミ本体の論理サイズ
BODY_OFFSET = (8, 8)  # 本体をキャンバスの右下寄りに置き、左上へ棒を伸ばす
FRAMES = 8
JIFFIES = 6  # 1/60 秒単位。6 = 100ms/フレーム
TAIL_AMP = 3.5  # しっぽ先端の最大振れ幅(px)
TAIL_LEN = 9  # しっぽの長さ(px)

STICK = (236, 214, 150, 255)
STICK_HI = (255, 244, 200, 255)
TIP = (214, 48, 56, 255)
OUT = mpi.OUT + (255,)

# ホットスポット = 棒の先端、棒の根元 = 腕付近(キャンバス座標)
HOTSPOT = (1, 17)
GRIP = (17, 33)  # 45° 厳密(dx == dy)にして階段状の二列ドットを避ける
LINK_HOTSPOT = (5, 21)  # リンク選択用: 棒を短くして先端まわりに光の余白を作る(45°: dx == dy)
SPARK = (255, 168, 32, 255)
SPARK_HI = (255, 250, 214, 255)
SPARK_LEN = [0, 0, 2, 4, 5, 4, 2, 0]  # フレームごとの光の伸び(px)
LUNGE = [0, 0, 1, 2, 2, 1, 0, 0]  # 体が棒の先へ突き出す量(px)。棒の向きと同じ斜めに動く
VARIANTS = {  # 名前: (ホットスポット, 光を付けるか)
    "pointer": (HOTSPOT, False),
    "link": (LINK_HOTSPOT, True),
    "busy": ((6, 6), False),  # ビジー状態(Wait): 棒なし、左上で輪が回り、頭から汗が飛ぶ。小刻みに震え、しっぽは倍速
    "working": (HOTSPOT, False),  # バックグラウンド作業中(AppStarting): 通常の棒 + 左下で輪が回る
    "unavailable": ((7, 7), False),  # 使用できません(No): 棒なし、左上に禁止マーク
}
NO_STICK = {"busy", "unavailable"}
SPIN_CENTER = {"busy": (6, 6), "working": (6, 41)}
SPIN_R = 4.3
SPIN_TONES = [SPARK_HI, SPARK_HI, SPARK, SPARK, (214, 130, 24, 255), (170, 110, 40, 255), (128, 96, 64, 255), (112, 92, 76, 255)]
NO_RED = (214, 48, 56, 255)


def line_pixels(a, b):
    """Bresenham。"""
    (x0, y0), (x1, y1) = a, b
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    err = dx + dy
    pts = []
    while True:
        pts.append((x0, y0))
        if (x0, y0) == (x1, y1):
            return pts
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy


def with_stick(base: Image.Image, hotspot: tuple[int, int] = HOTSPOT, grip: tuple[int, int] = GRIP) -> Image.Image:
    """45° の 1px 芯 + 上下左右 1px の輪郭。芯が厳密な斜めなので二列に並ばない。"""
    img = base.copy()
    px = img.load()
    pts = line_pixels(hotspot, grip)
    assert abs(grip[0] - hotspot[0]) == abs(grip[1] - hotspot[1]), "棒は 45° に限る"
    for x, y in pts:
        for dx, dy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
            q = (x + dx, y + dy)
            if 0 <= q[0] < SIZE and 0 <= q[1] < SIZE:
                px[q] = OUT
    for x, y in pts:
        px[x, y] = STICK
    tx, ty = hotspot
    for q in ((tx, ty), (tx + 1, ty), (tx, ty + 1)):  # 先端(赤、3px)
        px[q] = TIP
    return img


def with_spark(img: Image.Image, tip: tuple[int, int], k: int) -> Image.Image:
    """棒の先端で光が広がって消える。棒の向き(右下)を避けて 左・上・斜め上 に伸ばす。"""
    out = img.copy()
    px = out.load()
    n = SPARK_LEN[k % len(SPARK_LEN)]
    tx, ty = tip
    if n >= 3:  # 先端の核(白)
        for dx, dy in ((-1, 0), (0, -1), (-1, -1)):
            q = (tx + dx, ty + dy)
            if 0 <= q[0] < SIZE and 0 <= q[1] < SIZE and px[q][3] == 0:
                px[q] = SPARK_HI
    for d in range(2, 2 + n):
        for dx, dy in ((-1, 0), (0, -1), (-1, -1), (1, -1), (-1, 1)):
            q = (tx + dx * d, ty + dy * d)
            if 0 <= q[0] < SIZE and 0 <= q[1] < SIZE and px[q][3] == 0:
                px[q] = SPARK_HI if d == 1 + n else SPARK
    return out


def with_spinner(img: Image.Image, center: tuple[int, int], k: int) -> Image.Image:
    """8 個の点が輪になって回る。先頭が明るく、後ろへ向かって暗くなる(8 フレームで一周)。"""
    out = img.copy()
    px = out.load()
    cx, cy = center
    dots = []
    for i in range(8):
        a = 2 * math.pi * (k - i) / 8 - math.pi / 2
        dots.append((round(cx + SPIN_R * math.cos(a)), round(cy + SPIN_R * math.sin(a)), SPIN_TONES[i]))
    for x, y, _ in dots:  # 輪郭 → 本体の順に塗り、隣の点の輪郭で潰さない
        for dx in range(-1, 3):
            for dy in range(-1, 3):
                q = (x + dx - 0, y + dy - 0)
                if 0 <= q[0] < SIZE and 0 <= q[1] < SIZE:
                    px[q] = OUT
    for x, y, c in reversed(dots):
        for dx in range(2):
            for dy in range(2):
                q = (x + dx, y + dy)
                if 0 <= q[0] < SIZE and 0 <= q[1] < SIZE:
                    px[q] = c
    return out


SWEAT = (110, 190, 255, 255)
SWEAT_HI = (232, 246, 255, 255)
SWEAT_PATHS = [((22, 6), (17, -5)), ((32, 6), (40, -5))]  # 汗の(始点, 終点)。頭の上から左右へ飛ぶ(左上の輪を避ける)
SWEAT_DROP = [(1, 0), (0, 1), (1, 1), (2, 1), (0, 2), (1, 2), (2, 2), (1, 3)]  # 3x4 のしずく


def with_sweat(img: Image.Image, k: int) -> Image.Image:
    """額から汗のしずくが飛ぶ。2 粒を半周期ずらして循環させる。"""
    out = img.copy()
    px = out.load()
    drops = []
    for i, ((x0, y0), (x1, y1)) in enumerate(SWEAT_PATHS):
        u = ((k + 4 * i) % FRAMES) / FRAMES
        drops.append((round(x0 + (x1 - x0) * u), round(y0 + (y1 - y0) * u)))
    for x, y in drops:  # 輪郭(4 近傍) → 本体
        for ddx, ddy in SWEAT_DROP:
            for ox, oy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                q = (x + ddx + ox, y + ddy + oy)
                if 0 <= q[0] < SIZE and 0 <= q[1] < SIZE:
                    px[q] = OUT
    for x, y in drops:
        for dx, dy in SWEAT_DROP:
            q = (x + dx, y + dy)
            if 0 <= q[0] < SIZE and 0 <= q[1] < SIZE:
                px[q] = SWEAT_HI if (dx, dy) == (0, 2) else SWEAT
    return out


def with_x_eyes(img: Image.Image) -> Image.Image:
    """白目(+瞳)の塊ごとに瞳を消し、暗い色のバッテン(×)を描く。使用できない時のバッテン目。"""
    out = img.copy()
    px = out.load()
    w, h = out.size
    WHITE = mpi.WHITE + (255,)
    PUPIL = mpi.PUPIL + (255,)
    seen: set[tuple[int, int]] = set()
    for y in range(h):
        for x in range(w):
            if px[x, y] not in (WHITE, PUPIL) or (x, y) in seen:
                continue
            st, comp = [(x, y)], []
            seen.add((x, y))
            while st:
                cx, cy = st.pop()
                comp.append((cx, cy))
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    q = (cx + dx, cy + dy)
                    if 0 <= q[0] < w and 0 <= q[1] < h and q not in seen and px[q] in (WHITE, PUPIL):
                        seen.add(q)
                        st.append(q)
            if len(comp) < 12:
                continue
            x0, y0 = min(c[0] for c in comp), min(c[1] for c in comp) + 1  # 中心に 1px が来る 5x5 の×(円盤の角は丸いので縁にかかる)
            for q in comp:
                px[q] = WHITE
            for i in range(5):
                px[x0 + i, y0 + i] = PUPIL
                px[x0 + i, y0 + 4 - i] = PUPIL
    return out


def with_no_sign(img: Image.Image, center: tuple[int, int]) -> Image.Image:
    """赤い円 + 斜線の禁止マーク(輪郭付き)。"""
    from PIL import ImageDraw

    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    cx, cy = center
    r = 6
    d.ellipse((cx - r - 1, cy - r - 1, cx + r + 1, cy + r + 1), fill=OUT)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=NO_RED)
    d.ellipse((cx - r + 2, cy - r + 2, cx + r - 2, cy + r - 2), fill=(255, 255, 255, 255))
    for t in (-1, 0, 1):  # 斜線(太さ 3px)
        d.line((cx - r + 2, cy + r - 2 + t, cx + r - 2, cy - r + 2 + t), fill=NO_RED, width=1)
    out = img.copy()
    out.alpha_composite(layer)
    return out


def thin_outline(body: Image.Image) -> Image.Image:
    """輪郭を外周 1px にする: 外周の輪郭色に 4 近傍で連なる輪郭色(深さ 2 まで)を体色に戻す。"""
    img = body.copy()
    px = img.load()
    w, h = img.size
    OUTC = mpi.OUT + (255,)
    BODYC = mpi.BODY + (255,)
    def outer(x, y):
        return any(
            not (0 <= x + dx < w and 0 <= y + dy < h) or px[x + dx, y + dy][3] == 0
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
        )

    layer = {(x, y) for y in range(h) for x in range(w) if px[x, y] == OUTC and outer(x, y)}
    visited = set(layer)
    erase = []
    for _ in range(2):
        nxt = set()
        for x, y in layer:
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                q = (x + dx, y + dy)
                if 0 <= q[0] < w and 0 <= q[1] < h and q not in visited and px[q] == OUTC:
                    visited.add(q)
                    nxt.add(q)
        erase += nxt
        layer = nxt
    for q in erase:
        px[q] = BODYC
    return img


BACK_Y = (14, 31)  # 背中をまっすぐにする行(本体座標)


def straighten_back(body: Image.Image) -> Image.Image:
    """背中(右端)の輪郭を、最頻の列に揃えた 1px の縦線にする。"""
    from collections import Counter

    img = body.copy()
    px = img.load()
    w, h = img.size
    OUTC = mpi.OUT + (255,)
    BODYC = mpi.BODY + (255,)
    PUPILC = mpi.PUPIL + (255,)
    rights = {}
    for y in range(BACK_Y[0], BACK_Y[1] + 1):
        xs = [x for x in range(w) if px[x, y][3]]
        if xs:
            rights[y] = max(xs)
    target = Counter(rights.values()).most_common(1)[0][0]
    for y, xr in rights.items():
        for x in range(target + 1, w):
            px[x, y] = (0, 0, 0, 0)
        for x in range(xr, target):
            if not px[x, y][3] or px[x, y] == OUTC:
                px[x, y] = BODYC
        px[target, y] = OUTC
        for x in (target - 1, target - 2):  # 二重輪郭・迷い瞳の名残を体色に戻す
            if px[x, y] in (OUTC, PUPILC):
                px[x, y] = BODYC
    return img


def refine_lower(body: Image.Image) -> Image.Image:
    """鼻の下の線を鼻先の輪郭につなぎ、元イラストどおりの手(奥の丸い腕 + 手前の「G」形の線)を描く。

    座標はキャンバス座標で書き、本体座標へ変換する(元絵を 40px に写した位置)。
    """
    img = body.copy()
    px = img.load()
    w, h = img.size
    ox, oy = BODY_OFFSET
    OUTC = mpi.OUT + (255,)
    BODYC = mpi.BODY + (255,)
    CLEAR = (0, 0, 0, 0)

    def put(x, y, c):
        q = (x - ox, y - oy)
        if 0 <= q[0] < w and 0 <= q[1] < h:
            px[q] = c

    def outer(x, y):
        return any(
            not (0 <= x + dx < w and 0 <= y + dy < h) or px[x + dx, y + dy][3] == 0
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
        )

    # 手まわり(キャンバス x 14..30, y 28..39)の内部の乱れた線を消す
    for y in range(28 - oy, 40 - oy):
        for x in range(14 - ox, 31 - ox):
            if px[x, y] == OUTC and not outer(x, y):
                px[x, y] = BODYC
    # 口元の線の左端を、あご先の輪郭へつなぐ
    for x in (20, 21):
        put(x, 27, OUTC)

    # 体の左端を x=21 のまっすぐな輪郭にする(元絵は手の下でも体の縁が滑らかに続く)
    for y in range(29, 42):
        for x in range(14, 21):
            put(x, y, CLEAR)
        put(21, y, OUTC)
    # 奥の丸い腕: 体の左に出た 2x5 の丸い出っ張り(体の縁 x=21 が右の壁)。右の手と高さ(y30..36)をそろえ、1px 右へ寄せて出っ張りを減らす
    for x in (19, 20):
        put(x, 30, OUTC)
        put(x, 36, OUTC)
    for y in range(31, 36):
        put(18, y, OUTC)
        for x in (19, 20):
            put(x, y, BODYC)
    # 手前の腕: 体の中の「G」形の線(元絵の位置・形)
    # 奥の腕(y30..36, 高さ 7px)と上下をそろえる
    for x, y in [(24, 30), (25, 30), (26, 30), (27, 30), (23, 31), (23, 32), (23, 33), (23, 34), (23, 35),
                 (24, 36), (25, 36), (26, 35), (26, 34), (27, 33)]:
        put(x, y, OUTC)
    return img


def clean_eyes(body: Image.Image) -> Image.Image:
    """縮小で潰れた目を、白目の塊の位置・大きさを元に「丸い円盤」として描き直す。"""
    img = body.copy()
    px = img.load()
    w, h = img.size
    WHITE = mpi.WHITE + (255,)
    PUPIL = mpi.PUPIL + (255,)
    BODY = mpi.BODY + (255,)

    seen: set[tuple[int, int]] = set()
    comps = []
    for y in range(h):
        for x in range(w):
            if px[x, y] == WHITE and (x, y) not in seen:
                st, comp = [(x, y)], []
                seen.add((x, y))
                while st:
                    cx, cy = st.pop()
                    comp.append((cx, cy))
                    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        q = (cx + dx, cy + dy)
                        if 0 <= q[0] < w and 0 <= q[1] < h and q not in seen and px[q] == WHITE:
                            seen.add(q)
                            st.append(q)
                if len(comp) >= 6:
                    comps.append(comp)
    comps.sort(key=lambda c: min(p[0] for p in c))  # 左の目 → 右の目

    eyes = []
    for comp in comps:
        xs, ys = [c[0] for c in comp], [c[1] for c in comp]
        cx, cy = (min(xs) + max(xs) + 1) / 2, (min(ys) + max(ys) + 1) / 2
        r = max(max(xs) - min(xs) + 1, max(ys) - min(ys) + 1) / 2
        eyes.append((cx, cy, max(r, 2.8) + 0.4))

    # 古い目(白・瞳)を消す。縁の残りは新しい円盤(+縁)が上書きする
    for comp in comps:
        for q in comp:
            px[q] = BODY
    for y in range(h):
        for x in range(w):
            if px[x, y] == PUPIL:
                px[x, y] = OUT

    def d2(x, y, cx, cy):
        return (x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2

    # 左右同じ大きさ・同じ高さの丸い目にして(かわいさ重視)、縁を 1px 共有して並べる
    if len(eyes) == 2:
        (lx, ly, _), (rx, ry, _) = eyes
        r = 3.1
        mx, my = (lx + rx) / 2, (ly + ry) / 2
        gap = 2 * r + 1.0
        eyes = [(mx - gap / 2, my, r), (mx + gap / 2, my, r)]

    # 縁を先に全部描き、その上に白目を描く(後から描く目の縁が先の白目を削らない)
    for cx, cy, r in eyes:
        for y in range(h):
            for x in range(w):
                if d2(x, y, cx, cy) <= (r + 1.0) ** 2:
                    px[x, y] = OUT
    for cx, cy, r in eyes:
        for y in range(h):
            for x in range(w):
                if d2(x, y, cx, cy) <= r * r:
                    px[x, y] = WHITE
    for cx, cy, r in eyes:
        # 大きな 3x3 の瞳(やや右上を見る) + 左上に 1px のハイライト
        ux, uy = round(cx + 0.6 - 1.5), round(cy - 0.3 - 1.5)
        for dx in range(3):
            for dy in range(3):
                px[ux + dx, uy + dy] = PUPIL
        px[ux, uy] = WHITE
    return img


def reshade(body: Image.Image) -> Image.Image:
    """左上光源で影を付け直す: 体色を平らにし、右/下の縁沿いだけ影、左/上の縁沿いだけハイライト。"""
    img = body.copy()
    px = img.load()
    w, h = img.size
    tones = {mpi.BODY + (255,), mpi.LIGHT + (255,), mpi.SHADE + (255,)}
    SH, LI, BO = mpi.SHADE + (255,), mpi.LIGHT + (255,), mpi.BODY + (255,)

    def solid(x, y):
        return 0 <= x < w and 0 <= y < h and px[x, y][3] > 0

    base = {(x, y) for y in range(h) for x in range(w) if px[x, y] in tones}

    def steps(x, y, dx, dy, limit):
        """(x,y) から (dx,dy) 方向に、シルエット外へ出るまでの歩数(limit 超なら limit+1)。"""
        for k in range(1, limit + 1):
            if not solid(x + dx * k, y + dy * k):
                return k
        return limit + 1

    cls = {}
    for x, y in base:
        if steps(x, y, 1, 0, 4) <= 4 and steps(x, y, 1, 0, 4) <= 3 or steps(x, y, 0, 1, 3) <= 2:
            cls[x, y] = SH
        elif steps(x, y, -1, 0, 4) <= 3 or steps(x, y, 0, -1, 3) <= 2:
            cls[x, y] = LI
        else:
            cls[x, y] = BO
    # 孤立ドットの除去(上下左右の過半が別色なら多数派に揃える)
    for _ in range(2):
        nxt = dict(cls)
        for (x, y), c in cls.items():
            ns = [cls.get(q) for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)) if q in cls]
            for cand in (SH, LI, BO):
                if cand != c and ns.count(cand) >= 3:
                    nxt[x, y] = cand
        cls = nxt
    for q, c in cls.items():
        px[q] = c
    return img


def make_base() -> Image.Image:
    body = reshade(refine_lower(clean_eyes(straighten_back(thin_outline(mpi.render(mpi.SRC, BODY_N, pad=1))))))
    canvas = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    canvas.alpha_composite(body, BODY_OFFSET)
    return canvas


# しっぽ領域(本体座標の割合)。元絵のしっぽは短いので消して、波打つ尾を描き直す
TAIL_X0 = 0.74
TAIL_Y0 = 0.66
TAIL_BASE_Y = 0.86
ATTACH_CLEAR_Y1 = 42  # attach 時に元絵のしっぽを消す下端の行(これより下は体の角)


def wag(base: Image.Image, phase: float, attach: bool = False) -> Image.Image:
    """しっぽを描く。attach=True なら背中の輪郭(x=BACK_EDGE)を残し、その外側から生やす(体にめり込ませない)。"""
    ox, oy = BODY_OFFSET
    x0 = ox + int(BODY_N * TAIL_X0)
    y0 = oy + int(BODY_N * TAIL_Y0)
    out = base.copy()
    op = out.load()
    if attach:
        edge = max(x for x in range(SIZE) if op[x, y0][3])  # 背中の輪郭の列
        for x in range(edge + 1, SIZE):
            for y in range(y0, ATTACH_CLEAR_Y1 + 1):
                op[x, y] = (0, 0, 0, 0)
        bx = edge + 1
    else:
        for x in range(x0, SIZE):
            for y in range(y0, SIZE):
                op[x, y] = (0, 0, 0, 0)
        bx = x0 - 2
    by = oy + int(BODY_N * TAIL_BASE_Y) - 1
    pts = []
    prev = None
    for t in range(TAIL_LEN + 1):
        w = t / TAIL_LEN
        y = by - 0.3 * t + TAIL_AMP * math.sin(phase - 0.55 * t) * w
        cur = (bx + t, round(y))
        for q in line_pixels(prev, cur) if prev else [cur]:
            pts.append((q, t))
        prev = cur
    TAIL_CORE = mpi.SHADE + (255,)

    def thick(t):  # 付け根 3px → 先端 1px の太さ
        return 3 if t < TAIL_LEN * 0.4 else (2 if t < TAIL_LEN * 0.8 else 1)

    for (x, y), t in pts:  # 輪郭(上下 1px + 先端キャップ)
        n = thick(t)
        for yy in range(y - 1, y + n + 1):
            if 0 <= x < SIZE and 0 <= yy < SIZE:
                op[x, yy] = OUT
    cx_end, cy_end = prev
    for yy in range(cy_end - 1, cy_end + thick(TAIL_LEN) + 1):
        if 0 <= cx_end + 1 < SIZE and 0 <= yy < SIZE:
            op[cx_end + 1, yy] = OUT
    for (x, y), t in pts:  # 芯
        for yy in range(y, y + thick(t)):
            if 0 <= x < SIZE and 0 <= yy < SIZE:
                op[x, yy] = TAIL_CORE
    return out


def make_frames(variant: str = "pointer") -> list[Image.Image]:
    base = make_base()
    hotspot, spark = VARIANTS[variant]
    frames = []
    for k in range(FRAMES):
        f = wag(base, 2 * math.pi * k / FRAMES * (2 if variant == "busy" else 1), attach=True)
        if variant == "busy" and k % 2:  # 忙しくて小刻みに震える
            shaken = Image.new("RGBA", f.size, (0, 0, 0, 0))
            shaken.alpha_composite(f, (0, -1))
            f = shaken
        s_ = LUNGE[k] if spark else 0
        if s_:  # 体ごと(しっぽ含む)棒の先へ。棒の先端は動かさず、根元だけ同じ斜めに寄せる
            moved = Image.new("RGBA", f.size, (0, 0, 0, 0))
            moved.alpha_composite(f, (-s_, -s_))
            f = moved
        if spark:  # 光 → 棒の順に描き、先端の赤を光で潰さない
            f = with_spark(f, hotspot, k)
        if variant == "unavailable":
            f = with_x_eyes(f)
            frames.append(with_no_sign(f, hotspot))
            continue
        if variant not in NO_STICK:
            f = with_stick(f, hotspot, (GRIP[0] - s_, GRIP[1] - s_))
        if variant == "busy":
            f = with_sweat(f, k)
        if variant in SPIN_CENTER:
            f = with_spinner(f, SPIN_CENTER[variant], k)
        frames.append(f)
    return frames


def cur_bytes(img: Image.Image, hotspot: tuple[int, int]) -> bytes:
    """32bit BGRA(DIB) の .cur を 1 枚分作る。"""
    w, h = img.size
    px = img.load()
    xor = bytearray()
    for y in range(h - 1, -1, -1):  # DIB は下から上
        for x in range(w):
            r, g, b, a = px[x, y]
            xor += bytes((b, g, r, a))
    mask_row = ((w + 31) // 32) * 4
    andmask = bytes(mask_row * h)
    header = struct.pack("<IiiHHIIiiII", 40, w, h * 2, 1, 32, 0, len(xor) + len(andmask), 0, 0, 0, 0)
    data = header + bytes(xor) + andmask
    entry = struct.pack("<BBBBHHII", w % 256, h % 256, 0, 0, hotspot[0], hotspot[1], len(data), 22)
    return struct.pack("<HHH", 0, 2, 1) + entry + data


def chunk(tag: bytes, data: bytes) -> bytes:
    pad = b"\0" if len(data) % 2 else b""
    return tag + struct.pack("<I", len(data)) + data + pad


def ani_bytes(curs: list[bytes], jiffies: int) -> bytes:
    anih = struct.pack("<IIIIIIIII", 36, len(curs), len(curs), 0, 0, 0, 0, jiffies, 1)
    fram = b"fram" + b"".join(chunk(b"icon", c) for c in curs)
    info = b"INFO" + chunk(b"INAM", b"yamause pointer\0") + chunk(b"IART", b"yamause\0")
    body = b"ACON" + chunk(b"LIST", info) + chunk(b"anih", anih) + chunk(b"LIST", fram)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def verify(out_dir: Path, stem: str = "yamause_pointer", hotspot: tuple[int, int] = HOTSPOT) -> None:
    cur = (out_dir / f"{stem}.cur").read_bytes()
    assert struct.unpack_from("<HHH", cur, 0) == (0, 2, 1), "cur ヘッダ不正"
    _, _, _, _, hx, hy, size, off = struct.unpack_from("<BBBBHHII", cur, 6)
    assert (hx, hy) == hotspot, f"hotspot 不一致 {(hx, hy)}"
    assert off + size == len(cur), "cur サイズ不一致"

    ani = (out_dir / f"{stem}.ani").read_bytes()
    assert ani[:4] == b"RIFF" and ani[8:12] == b"ACON", "RIFF/ACON 不正"
    assert struct.unpack_from("<I", ani, 4)[0] == len(ani) - 8, "RIFF サイズ不一致"
    pos, frames, anih = 12, [], None
    while pos < len(ani):
        tag, n = ani[pos : pos + 4], struct.unpack_from("<I", ani, pos + 4)[0]
        body = ani[pos + 8 : pos + 8 + n]
        if tag == b"anih":
            anih = struct.unpack("<IIIIIIIII", body)
        elif tag == b"LIST" and body[:4] == b"fram":
            p = 4
            while p < len(body):
                t, m = body[p : p + 4], struct.unpack_from("<I", body, p + 4)[0]
                assert t == b"icon", f"想定外チャンク {t}"
                frames.append(body[p + 8 : p + 8 + m])
                p += 8 + m + (m % 2)
        pos += 8 + n + (n % 2)
    assert anih and anih[0] == 36 and anih[1] == len(frames) == FRAMES, f"anih/フレーム数不正 {anih}"
    assert anih[7] == JIFFIES and anih[8] & 1, "rate/flags 不正"
    for f in frames:
        assert struct.unpack_from("<HHH", f, 0) == (0, 2, 1)
        assert struct.unpack_from("<HH", f, 10) == hotspot, "フレームの hotspot 不一致"
    print(f"OK: {stem}.ani {len(frames)} フレーム, {1000 * JIFFIES // 60}ms/frame, hotspot={hotspot}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", "--out-dir", default="cursor")
    ap.add_argument("--verify", action="store_true")
    args = ap.parse_args()
    out = Path(args.out_dir)

    if not args.verify:
        frames_dir, preview_dir = out / "frames", out / "preview"
        for d in (out, frames_dir, preview_dir):
            d.mkdir(parents=True, exist_ok=True)
        for name, (hotspot, _) in VARIANTS.items():
            stem = f"yamause_{name}"
            frames = make_frames(name)
            for i, f in enumerate(frames):
                f.save(frames_dir / f"{stem}_frame{i}.png")
            curs = [cur_bytes(f, hotspot) for f in frames]
            (out / f"{stem}.cur").write_bytes(curs[0])
            (out / f"{stem}.ani").write_bytes(ani_bytes(curs, JIFFIES))

            # プレビュー GIF(8 倍・ミント背景)と一覧シート
            scale = 8
            pv = []
            for f in frames:
                bg = Image.new("RGBA", f.size, (214, 232, 220, 255))
                bg.alpha_composite(f)
                pv.append(bg.resize((SIZE * scale, SIZE * scale), Image.NEAREST).convert("RGB"))
            suffix = "" if name == "pointer" else f"_{name}"
            pv[0].save(
                preview_dir / f"preview{suffix}.gif", save_all=True, append_images=pv[1:],
                duration=1000 * JIFFIES // 60, loop=0, disposal=1,
            )
            sheet = Image.new("RGB", (SIZE * 4 * 4, SIZE * 4 * 2))
            for i, f in enumerate(pv):
                sheet.paste(f.resize((SIZE * 4, SIZE * 4), Image.NEAREST), ((i % 4) * SIZE * 4, (i // 4) * SIZE * 4))
            sheet.save(preview_dir / f"sheet{suffix}.png")
            print(f"saved: {out}/{stem}.* ({len(frames)} frames)")
    for name, (hotspot, _) in VARIANTS.items():
        verify(out, f"yamause_{name}", hotspot)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
