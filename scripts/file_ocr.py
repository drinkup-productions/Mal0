#!/usr/bin/env python3
"""Local file OCR: read text out of a screenshot PNG (no vision model needed).

Uses rapidocr_onnxruntime from MalO's .venv; re-execs under that interpreter
when missing. Small pixel-font regions (Minecraft F3 overlay, HUD) should be
cropped + upscaled for reliable reads.

Usage:
  file_ocr.py IMAGE [x0,y0,x1,y1] [--scale N] [--limit N] [--min-conf F]

Coordinates are reported in the ORIGINAL image space regardless of crop/scale.
Lines print as:  text @cx,cy (WxH, conf)   sorted top-to-bottom.
"""
import os
import sys


def _ensure_deps():
    try:
        import rapidocr_onnxruntime  # noqa: F401
        from PIL import Image  # noqa: F401
        return
    except ImportError:
        pass
    venv_py = "/home/labs/Documents/Mal0/.venv/bin/python"
    if os.path.exists(venv_py) and os.path.realpath(sys.executable) != os.path.realpath(venv_py):
        os.execv(venv_py, [venv_py] + sys.argv)
    raise


def main():
    _ensure_deps()
    import numpy as np
    from PIL import Image
    from rapidocr_onnxruntime import RapidOCR

    args = [a for a in sys.argv[1:]]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    img_path = args.pop(0)

    crop = None
    scale = 1.0
    limit = 10**9
    min_conf = 0.5

    i = 0
    while i < len(args):
        a = args[i]
        if a == "--scale":
            scale = float(args[i + 1]); i += 2; continue
        if a == "--limit":
            limit = int(args[i + 1]); i += 2; continue
        if a == "--min-conf":
            min_conf = float(args[i + 1]); i += 2; continue
        if crop is None and "," in a:
            x0, y0, x1, y1 = (int(v) for v in a.split(","))
            crop = (x0, y0, x1, y1)
        i += 1

    im = Image.open(img_path).convert("RGB")
    W, H = im.size
    if crop:
        x0, y0, x1, y1 = crop
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(W, x1), min(H, y1)
        im = im.crop((x0, y0, x1, y1))
    if scale != 1.0:
        im = im.resize((int(im.width * scale), int(im.height * scale)), Image.LANCZOS)

    arr = np.array(im)
    result, _elapse = RapidOCR()(arr)

    rows = []
    for item in (result or []):
        box, text, conf = item[0], item[1], float(item[2])
        if conf < min_conf:
            continue
        xs = [p[0] for p in box]; ys = [p[1] for p in box]
        # map back to original-image coordinates
        ox, oy = (crop[0], crop[1]) if crop else (0, 0)
        sx, sy = (1.0 / scale, 1.0 / scale) if scale != 1.0 else (1.0, 1.0)
        cx = int((min(xs) + max(xs)) / 2 * sx) + ox
        cy = int((min(ys) + max(ys)) / 2 * sy) + oy
        w = int((max(xs) - min(xs)) * sx)
        h = int((max(ys) - min(ys)) * sy)
        rows.append((cy, cx, text.strip(), conf, w, h))

    rows.sort()
    for cy, cx, text, conf, w, h in rows[:limit]:
        print(f"{text}  @ {cx},{cy} ({w}x{h}, {conf:.2f})")
    if not rows:
        print("(no text found)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
