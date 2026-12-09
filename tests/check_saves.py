#!/usr/bin/env python3
"""Checks files saved by ShmRgbViewer (JPEG button / BIN button / 's').

For every .bin: size must equal stride*height; the raw bytes are decoded the same way the viewer
does and compared with the .jpg of the same key and frame (both orientations; PSNR >= 30 dB passes).

    python3 tests/check_saves.py ~/captures [--export /tmp/from_bin] [--expected ref.bin]

Exit code 0 = all checks passed.
"""
import argparse
import glob
import os
import re
import sys

import cv2
import numpy as np

# pixelFormat -> (numpy dtype, channels, scale to 8 bit); same table as toBgr8() in main.cpp
FORMATS = {
    2: (np.uint8, 3, 1.0), 39: (np.uint8, 3, 1.0),            # RGB_24, RGB8
    5: (np.uint8, 4, 1.0), 40: (np.uint8, 4, 1.0),            # RGBA_24, RGBA8
    6: (np.uint8, 1, 1.0), 28: (np.uint8, 1, 1.0),            # BW_8, RED8
    7: (np.uint16, 1, 1 / 257), 29: (np.uint16, 1, 1 / 257),  # BW_16, RED16
    42: (np.uint16, 3, 1 / 257), 44: (np.uint16, 4, 1 / 257), # RGB16, RGBA16
    16: (np.float16, 3, 255.0), 43: (np.float16, 3, 255.0),   # RGB_16_F, RGB16F
    17: (np.float16, 4, 255.0), 45: (np.float16, 4, 255.0),   # RGBA_16_F, RGBA16F
    12: (np.float32, 3, 255.0), 47: (np.float32, 3, 255.0),   # RGB_32_F, RGB32F
    13: (np.float32, 4, 255.0), 49: (np.float32, 4, 255.0),   # RGBA_32_F, RGBA32F
}

BIN_RE = re.compile(r"shm_(0x[0-9a-f]+)_frame(\d+)_(\d+)x(\d+)_(.+?)_fmt(\d+)_px(\d+)_stride(\d+)_\d{8}_\d{6}_\d{3}\.bin$")
JPG_RE = re.compile(r"shm_(0x[0-9a-f]+)_frame(\d+)_\d{8}_\d{6}_\d{3}\.jpg$")


def decode(path, w, h, fmt, stride):
    dtype, ch, scale = FORMATS[fmt]
    raw = np.fromfile(path, np.uint8).reshape(h, stride)
    row = raw[:, : w * ch * np.dtype(dtype).itemsize].copy()
    px = row.view(dtype).reshape(h, w, ch).astype(np.float64)
    img = np.clip(np.rint(px * scale), 0, 255).astype(np.uint8)
    code = {1: cv2.COLOR_GRAY2BGR, 3: cv2.COLOR_RGB2BGR, 4: cv2.COLOR_RGBA2BGR}[ch]
    return cv2.cvtColor(img if ch > 1 else img[:, :, 0], code)


def psnr(a, b):
    mse = np.mean((a.astype(np.float64) - b.astype(np.float64)) ** 2)
    return float("inf") if mse == 0 else 10 * np.log10(255.0 ** 2 / mse)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir", help="--save-dir used by ShmRgbViewer")
    ap.add_argument("--export", help="write each decoded BIN as PNG into this directory")
    ap.add_argument("--expected", help="reference raw bytes every BIN must equal (offline test)")
    args = ap.parse_args()

    jpgs = {}
    for f in sorted(glob.glob(os.path.join(args.dir, "*.jpg"))):
        m = JPG_RE.search(os.path.basename(f))
        if m:
            jpgs.setdefault((m.group(1), int(m.group(2))), []).append(f)
    bins = sorted(glob.glob(os.path.join(args.dir, "*.bin")))
    print(f"{len(bins)} .bin, {sum(len(v) for v in jpgs.values())} .jpg in {args.dir}")
    if not bins and not jpgs:
        print("FAIL: nothing saved")
        return 1

    failures = 0
    for f in sorted(p for v in jpgs.values() for p in v):
        img = cv2.imread(f)
        ok = img is not None
        print(f"{'OK  ' if ok else 'FAIL'} {os.path.basename(f)}: " + (f"{img.shape[1]}x{img.shape[0]}" if ok else "unreadable"))
        failures += not ok

    if args.export:
        os.makedirs(args.export, exist_ok=True)
    expected = open(args.expected, "rb").read() if args.expected else None

    for f in bins:
        name = os.path.basename(f)
        m = BIN_RE.search(name)
        if not m:
            print(f"FAIL {name}: file name not recognised")
            failures += 1
            continue
        key, frame = m.group(1), int(m.group(2))
        w, h, fmtname, fmt, stride = int(m.group(3)), int(m.group(4)), m.group(5), int(m.group(6)), int(m.group(8))
        size = os.path.getsize(f)
        problems = []
        if size != stride * h:
            problems.append(f"size {size} != stride {stride} x height {h}")
        if expected is not None and open(f, "rb").read() != expected:
            problems.append("bytes differ from --expected")
        msg = f"{w}x{h} {fmtname}(fmt {fmt}) stride {stride}, {size} bytes"

        if not problems and fmt in FORMATS:
            dtype, ch, _ = FORMATS[fmt]
            if stride < w * ch * np.dtype(dtype).itemsize:
                problems.append("stride smaller than one row of pixels")
            else:
                bgr = decode(f, w, h, fmt, stride)
                if args.export:
                    cv2.imwrite(os.path.join(args.export, name[:-4] + ".png"), bgr)
                partners = jpgs.get((key, frame), [])
                if partners:
                    jpg = cv2.imread(partners[0])
                    if jpg is None or jpg.shape != bgr.shape:
                        problems.append(f"JPEG {os.path.basename(partners[0])} size differs")
                    else:
                        p_flip, p_same = psnr(cv2.flip(bgr, 0), jpg), psnr(bgr, jpg)
                        best = max(p_flip, p_same)
                        orient = "viewer flipped" if p_flip >= p_same else "not flipped (--no-flip)"
                        msg += f"; vs JPEG of same frame: PSNR {best:.1f} dB, {orient}"
                        if best < 30:
                            problems.append(f"content does not match JPEG (PSNR {best:.1f} dB)")
                else:
                    msg += "; no JPEG of the same frame to compare"
        elif fmt not in FORMATS:
            msg += "; format not decodable by this script, only size checked"

        print(f"{'FAIL' if problems else 'OK  '} {name}: {msg}" + ("".join(f"\n     - {p}" for p in problems)))
        failures += bool(problems)

    print("PASS" if failures == 0 else f"FAIL ({failures} problem(s))")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
