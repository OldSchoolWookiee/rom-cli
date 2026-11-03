#!/usr/bin/env python3
"""Create the small, dependency-free Stock OS app icon PNG."""
import os
import struct
import zlib

W, H = 240, 180
image = bytearray([15, 23, 42, 255] * W * H)


def rect(x1, y1, x2, y2, color, radius=0):
    r, g, b = color
    for y in range(max(0, y1), min(H, y2)):
        for x in range(max(0, x1), min(W, x2)):
            if radius:
                cx = x1 + radius if x < x1 + radius else x2 - radius - 1 if x >= x2 - radius else x
                cy = y1 + radius if y < y1 + radius else y2 - radius - 1 if y >= y2 - radius else y
                if (x - cx) ** 2 + (y - cy) ** 2 > radius ** 2:
                    continue
            i = (y * W + x) * 4
            image[i:i + 4] = bytes((r, g, b, 255))


def glyph(x, y, char, color, scale=2):
    font = {
        "R": (14, 17, 17, 14, 20, 18, 17), "O": (14, 17, 17, 17, 17, 17, 14),
        "M": (17, 27, 21, 21, 17, 17, 17), "S": (15, 16, 16, 14, 1, 1, 30),
        "H": (17, 17, 17, 31, 17, 17, 17), "E": (31, 16, 16, 30, 16, 16, 31),
        "L": (16, 16, 16, 16, 16, 16, 31), "F": (31, 16, 16, 30, 16, 16, 16),
    }.get(char, (0,) * 7)
    for yy, bits in enumerate(font):
        for xx in range(5):
            if bits & (1 << (4 - xx)):
                rect(x + xx * scale, y + yy * scale, x + (xx + 1) * scale,
                     y + (yy + 1) * scale, color)


# Console body and bezel.
rect(28, 14, 212, 166, (31, 46, 67), 20)
rect(43, 25, 197, 107, (6, 13, 24), 8)
rect(48, 30, 192, 102, (21, 42, 59), 5)

# Pixel game scene on the screen: sky, hills, and a cartridge-like game tile.
rect(53, 35, 187, 97, (22, 52, 74))
rect(58, 75, 182, 96, (25, 103, 94))
rect(58, 82, 93, 96, (40, 149, 111))
rect(132, 72, 182, 96, (35, 128, 101))
rect(88, 48, 151, 85, (244, 190, 93), 4)
rect(94, 54, 145, 79, (29, 48, 67), 2)
rect(104, 59, 112, 67, (74, 195, 158))
rect(116, 66, 124, 74, (74, 195, 158))
rect(128, 59, 136, 67, (74, 195, 158))

# Direction pad, buttons, and two small menu buttons.
rect(51, 125, 85, 135, (103, 128, 153), 3)
rect(63, 113, 73, 147, (103, 128, 153), 3)
rect(148, 120, 165, 137, (80, 201, 164), 9)
rect(171, 130, 188, 147, (244, 190, 93), 9)
rect(97, 142, 119, 148, (88, 107, 130), 3)
rect(124, 142, 146, 148, (88, 107, 130), 3)

# Label at the top of the display, in compact bitmap lettering.
for i, ch in enumerate("ROMSHELF"):
    glyph(55 + i * 16, 8, ch, (122, 206, 221), 2)


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)


rows = b"".join(b"\x00" + image[y * W * 4:(y + 1) * W * 4] for y in range(H))
png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 6, 0, 0, 0))
       + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))
out = os.path.join(os.path.dirname(__file__), "..", "device", "ROMS", "APPS", "Imgs", "ROM Shelf.png")
os.makedirs(os.path.dirname(out), exist_ok=True)
with open(out, "wb") as f:
    f.write(png)
print(os.path.abspath(out))
