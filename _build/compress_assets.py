# -*- coding: utf-8 -*-
"""压缩站点源图（_build/assets_base/img）：JPEG 重编码 progressive + 质量 82，WebP 质量 78，PNG 优化。
幂等：压缩后体积没明显变小（<3%）的文件保持原样。原图可从 git 历史取回。
用法：python3 _build/compress_assets.py [--dir _build/assets_base/img]"""
import argparse
import io
import os
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
IMG = HERE / "assets_base" / "img"


def compress(path):
    orig = path.stat().st_size
    try:
        im = Image.open(path)
        fmt = im.format
    except Exception:
        return orig, orig
    buf = io.BytesIO()
    if fmt == "JPEG":
        im = im.convert("RGB")
        # 背景大图 1920 宽：缩到 1440 宽（页面有深色蒙版，肉眼无差），再 q80 progressive 重编码
        if im.width > 1440:
            im = im.resize((1440, round(im.height * 1440 / im.width)), Image.LANCZOS)
        im.save(buf, "JPEG", quality=80, optimize=True, progressive=True)
    elif fmt == "WEBP":
        im.save(buf, "WEBP", quality=78, method=6)
    elif fmt == "PNG":
        im.save(buf, "PNG", optimize=True)
    else:
        return orig, orig
    new = buf.tell()
    if new < orig * 0.97:
        path.write_bytes(buf.getvalue())
        return orig, new
    return orig, orig


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(IMG))
    args = ap.parse_args()
    root = Path(args.dir)
    tot0 = tot1 = n = 0
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in (".jpg", ".jpeg", ".webp", ".png"):
            continue
        a, b = compress(p)
        tot0 += a
        tot1 += b
        if b < a:
            n += 1
            print(f"  {a:>8} -> {b:>8}  {p.relative_to(root)}")
    print("COMPRESSED files=%d %.2fMB -> %.2fMB (saved %.2fMB)" % (n, tot0 / 1048576, tot1 / 1048576, (tot0 - tot1) / 1048576))


if __name__ == "__main__":
    main()
