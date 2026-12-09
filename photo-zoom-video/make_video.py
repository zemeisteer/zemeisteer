#!/usr/bin/env python3
"""Photo-in-photo zoom video ("my 2026 ... in pictures").

Each photo shows a small copy of the next photo somewhere inside it, and the
camera zooms into that small photo until it fills the frame, then repeats.

Usage:
  python3 make_video.py PHOTO_DIR out.mp4 [--left "my 2026"] [--right "in pictures"]
                        [--size 1440x1080] [--fps 30] [--hold 0.35] [--zoom 1.25]
                        [--music song.mp3] [--seed 7]

Photos are used in filename order. Any size works: each is centre-cropped to
the video's shape.
"""
import argparse
import math
import random
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

EXTS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".bmp"}
FONT = "/usr/share/fonts/opentype/inter/Inter-Regular.otf"


def load_photos(folder, W, H, scale=2):
    files = sorted(p for p in Path(folder).iterdir() if p.suffix.lower() in EXTS)
    if len(files) < 2:
        sys.exit("Need at least 2 photos in " + str(folder))
    out = []
    for f in files:
        im = ImageOps.exif_transpose(Image.open(f)).convert("RGB")
        size = (W * scale, H * scale)  # extra resolution keeps the zoom start sharp
        ratio = (im.width / im.height) / (W / H)
        if ratio > 1.3 or ratio < 1 / 1.3:
            # shape is very different from the frame (e.g. a landscape photo in a
            # vertical video): show it whole over a blurred copy of itself
            bg = ImageOps.fit(im, (size[0] // 8, size[1] // 8)).filter(ImageFilter.GaussianBlur(6))
            bg = bg.resize(size, Image.BICUBIC)
            fg = ImageOps.contain(im, size, Image.LANCZOS)
            bg.paste(fg, ((size[0] - fg.width) // 2, (size[1] - fg.height) // 2))
            out.append(bg)
        else:
            out.append(ImageOps.fit(im, size, Image.LANCZOS))
    return files, out


def ease(t):
    # smooth start and end, like the reference
    return t * t * t * (t * (t * 6 - 15) + 10)


def draw_level(canvas, img, rect):
    """Draw img so that it covers rect=(x, y, w, h) in screen coordinates."""
    W, H = canvas.size
    x, y, w, h = rect
    x0, y0 = max(0, math.floor(x)), max(0, math.floor(y))
    x1, y1 = min(W, math.ceil(x + w)), min(H, math.ceil(y + h))
    if x1 <= x0 or y1 <= y0 or w < 2:
        return
    iw, ih = img.size
    sx, sy = iw / w, ih / h
    # screen (u, v) inside the box -> source pixel
    coeffs = (sx, 0, (x0 - x) * sx, 0, sy, (y0 - y) * sy)
    patch = img.transform((x1 - x0, y1 - y0), Image.AFFINE, coeffs, Image.BICUBIC)
    if x0 > x or y0 > y or x1 < x + w or y1 < y + h:
        # soft edges for the partly-covered boundary pixels
        mask = Image.new("L", patch.size, 0)
        ImageDraw.Draw(mask).rectangle([x - x0, y - y0, x + w - x0 - 1, y + h - y0 - 1], fill=255)
        canvas.paste(patch, (x0, y0), mask)
    else:
        canvas.paste(patch, (x0, y0))


def make_overlay(W, H, left, right):
    size = round(H * 0.026)
    font = ImageFont.truetype(FONT, size)
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    pad, cy = round(W * 0.028), H // 2
    d.text((pad, cy), left, font=font, fill="white", anchor="lm")
    d.text((W - pad, cy), right, font=font, fill="white", anchor="rm")
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shadow.putalpha(ov.getchannel("A").point(lambda a: a * 0.35).filter(ImageFilter.GaussianBlur(3)))
    return Image.alpha_composite(shadow, ov)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("photos")
    ap.add_argument("out")
    ap.add_argument("--left", default="my 2026")
    ap.add_argument("--right", default="in pictures")
    ap.add_argument("--size", default="1440x1080")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--hold", type=float, default=0.35, help="seconds each photo rests full-screen")
    ap.add_argument("--zoom", type=float, default=1.25, help="seconds each zoom takes")
    ap.add_argument("--inset", type=float, default=0.085, help="small photo width, fraction of frame")
    ap.add_argument("--music", help="audio file to put under the video")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()

    W, H = map(int, a.size.lower().split("x"))
    rnd = random.Random(a.seed)
    files, photos = load_photos(a.photos, W, H)
    n = len(photos)
    print(f"{n} photos, {W}x{H}")

    # where the next photo sits inside each photo (in that photo's frame coords)
    iw, ih = W * a.inset, H * a.inset
    spots = []
    for _ in range(n):
        x = rnd.uniform(0.12 * W, 0.88 * W - iw)
        y = rnd.uniform(0.06 * H, 0.82 * H - ih)
        spots.append((x, y))
    k = a.inset  # scale of one level relative to its parent

    overlay = make_overlay(W, H, a.left, a.right)
    hold_f, zoom_f = round(a.hold * a.fps), round(a.zoom * a.fps)
    total = (n - 1) * (hold_f + zoom_f) + round(1.2 * a.fps)

    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{W}x{H}", "-r", str(a.fps), "-i", "-"]
    if a.music:
        cmd += ["-i", a.music, "-shortest", "-c:a", "aac", "-b:a", "192k",
                "-af", f"afade=t=out:st={total / a.fps - 1.2}:d=1.2"]
    cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "17",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", a.out]
    ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    def render(i, z):
        """Photo i fills the frame at zoom z=0; z=1 means photo i+1 fills it."""
        # camera: a similarity map that zooms toward the fixed point of
        # frame -> spot, so the small photo ends exactly full-frame
        s = k ** (-z)                         # screen scale of level i
        sx, sy = spots[i]
        fx, fy = sx / (1 - k), sy / (1 - k)   # fixed point of the zoom
        ox, oy = fx - fx * s, fy - fy * s     # screen pos of level i origin
        canvas = Image.new("RGB", (W, H))
        x, y, scale = ox, oy, s
        for lvl in range(i, min(i + 4, n)):
            draw_level(canvas, photos[lvl], (x, y, W * scale, H * scale))
            if lvl + 1 >= n:
                break
            px, py = spots[lvl]
            x, y, scale = x + px * scale, y + py * scale, scale * k
            if W * scale < 2:
                break
        return canvas

    frame = 0
    for i in range(n - 1):
        for f in range(hold_f):
            ff.stdin.write(Image.alpha_composite(render(i, 0).convert("RGBA"), overlay).convert("RGB").tobytes())
        for f in range(zoom_f):
            z = ease((f + 1) / zoom_f)
            im = render(i, z) if z < 1 else render(i + 1, 0)
            ff.stdin.write(Image.alpha_composite(im.convert("RGBA"), overlay).convert("RGB").tobytes())
        frame += hold_f + zoom_f
        print(f"  {i + 1}/{n - 1} zooms", end="\r")
    last = Image.alpha_composite(render(n - 1, 0).convert("RGBA"), overlay).convert("RGB").tobytes()
    for _ in range(total - frame):
        ff.stdin.write(last)
    ff.stdin.close()
    ff.wait()
    print(f"\nwrote {a.out} ({total / a.fps:.1f}s)")


if __name__ == "__main__":
    main()
