#!/usr/bin/env python3
"""yamause_anim の render() を GIF に書き出す（要 Pillow）。

  .tmp/venv/bin/python tools/make_gif.py                 # assets/yamause.gif (12秒, 15fps)
  .tmp/venv/bin/python tools/make_gif.py --scale 4 -o out.gif
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import yamause_anim as ya  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", "--output", default="assets/yamause.gif")
    ap.add_argument("--fps", type=int, default=20)
    ap.add_argument("--seconds", type=float, default=ya.PERIOD)
    ap.add_argument("--scale", type=int, default=3, help="ドット拡大倍率(最近傍)")
    ap.add_argument("--sprite-height", type=int, default=0, help="使うスプライトの高さpx。0なら最大")
    args = ap.parse_args()

    S = ya.pick_sprite(args.sprite_height or None)
    n = round(args.seconds * args.fps)
    frames = []
    for i in range(n):
        g = ya.render(S, i / args.fps)
        img = Image.new("RGB", (S.W, S.H))
        img.putdata([p for row in g for p in row])
        frames.append(img.resize((S.W * args.scale, S.H * args.scale), Image.NEAREST))

    frames[0].save(
        args.output,
        save_all=True,
        append_images=frames[1:],
        duration=round(1000 / args.fps),
        loop=0,
        optimize=True,
        disposal=1,
    )
    print(f"{args.output}: {n} frames, {frames[0].size[0]}x{frames[0].size[1]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
