#!/usr/bin/env python3
"""Draw Sakura.app's icon: a torii under a moon, petals falling, on a night square. Pixel art on a
32 x 32 grid, written as PNGs with the standard library and packed with macOS's iconutil.

    make_icon.py OUT.icns          the app icon
    make_icon.py OUT.png           just the 1024 px picture (for the README)
"""
import os, shutil, struct, subprocess, sys, tempfile, zlib

N = 32
TOP, BOTTOM = (27, 21, 48), (78, 34, 66)            # the night, deepening to plum
KASAGI, RED, DARK, GOLD = (44, 30, 32), (200, 62, 46), (150, 40, 32), (232, 192, 116)
MOON, STAR, WATER, RIPPLE = (255, 240, 220), (230, 220, 255), (40, 50, 96), (120, 140, 200)
PINK, PALE = (244, 160, 196), (255, 214, 228)


def grid():
    g = [[None] * N for _ in range(N)]
    lo, hi = 3, 28                                   # the rounded square
    for y in range(lo, hi + 1):
        for x in range(lo, hi + 1):
            cx = min(x - lo, hi - x)
            cy = min(y - lo, hi - y)
            if cx + cy < 2:                          # cut the corners
                continue
            t = (y - lo) / (hi - lo)
            g[y][x] = tuple(round(a + (b - a) * t) for a, b in zip(TOP, BOTTOM))
    for x in range(5, 27):                           # the lake
        for y in (25, 26):
            if g[y][x]:
                g[y][x] = WATER
    for x in (8, 9, 19, 20, 21):
        g[25][x] = RIPPLE
    for x, y in ((8, 7), (13, 5), (18, 9), (6, 12), (25, 13), (11, 11)):
        g[y][x] = STAR
    for x, y in ((21, 6), (22, 6), (20, 7), (21, 7), (22, 7), (23, 7), (20, 8), (21, 8), (22, 8), (23, 8), (21, 9), (22, 9)):
        g[y][x] = MOON
    for x in range(8, 24):                           # the torii: kasagi with raised tips
        g[14][x] = KASAGI
    g[13][7], g[13][24], g[14][7], g[14][24] = KASAGI, KASAGI, KASAGI, KASAGI
    for x in range(9, 23):
        g[15][x] = RED
    for x in range(10, 22):
        g[18][x] = RED                               # the nuki
    for y in range(16, 25):
        g[y][11] = RED if y < 23 else KASAGI
        g[y][20] = RED if y < 23 else KASAGI
    g[16][15], g[16][16], g[17][15], g[17][16] = GOLD, GOLD, DARK, DARK
    for x, y, c in ((7, 19, PINK), (14, 21, PALE), (17, 23, PINK), (24, 19, PALE), (26, 22, PINK), (5, 15, PALE),
                    (16, 11, PINK), (9, 22, PALE)):
        if g[y][x]:
            g[y][x] = c
    return g


def png(path, size):
    g, cell = grid(), size / N
    rows = []
    for py in range(size):
        y = min(N - 1, int(py / cell))
        row = bytearray()
        for px in range(size):
            c = g[y][min(N - 1, int(px / cell))]
            row += bytes((*c, 255)) if c else b"\x00\x00\x00\x00"
        rows.append(b"\x00" + bytes(row))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    with open(path, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
                 + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))


def main(out):
    if out.endswith(".png"):
        png(out, 1024)
        return 0
    tmp = tempfile.mkdtemp()
    iconset = os.path.join(tmp, "Sakura.iconset")
    os.makedirs(iconset)
    for base in (16, 32, 128, 256, 512):            # every size drawn crisp, straight from the grid
        png(os.path.join(iconset, f"icon_{base}x{base}.png"), base)
        png(os.path.join(iconset, f"icon_{base}x{base}@2x.png"), base * 2)
    subprocess.run(["iconutil", "-c", "icns", iconset, "-o", out], check=True)
    shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "Sakura.icns"))
