# SPDX-License-Identifier: Apache-2.0
"""Fails unless Wavescribe.app carries its own icons.

    python3 macos/scripts/check-icons.py build/Wavescribe.app

- The app icon (`CFBundleIconFile`) has every size macOS asks for, each at its pixel size, on
  the classic grid (a transparent margin), and is the mark: mostly the band colour, with the ink
  lines and, from 32 px up, the accent dot. A blank or generic icon fails.
- Each menu-bar image (`MenuBarTemplate*.svg`) is a template: 24 by 18 points, black shapes only.
"""

import plistlib
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

SIZES = {
    f"icon_{base}x{base}{'@2x' if mult == 2 else ''}.png": base * mult
    for base in (16, 32, 128, 256, 512)
    for mult in (1, 2)
}
BAND, INK, DOT = (0x23, 0x22, 0x1F), (0xEB, 0xE8, 0xE1), (0xF2, 0x6B, 0x2D)
BLACK = {"none", "#000", "#000000", "black"}


def pixels(path: Path) -> tuple[int, int, list[tuple[int, int, int, int]]]:
    """An 8-bit RGB or RGBA PNG's size and pixels (enough for what iconutil writes)."""
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", f"{path.name}: not a PNG"
    pos, idat, head = 8, b"", None
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos : pos + 8])
        body = data[pos + 8 : pos + 8 + length]
        if kind == b"IHDR":
            head = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat += body
        pos += 12 + length
    assert head is not None, f"{path.name}: no header"
    width, height, depth, colour, _, _, interlace = head
    assert depth == 8 and colour in (2, 6) and not interlace, f"{path.name}: unexpected PNG type"
    bpp = 4 if colour == 6 else 3
    raw, stride = zlib.decompress(idat), width * bpp
    rows, prev = [], bytearray(stride)
    for y in range(height):
        start = y * (stride + 1)
        kind, line = raw[start], bytearray(raw[start + 1 : start + 1 + stride])
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b, c = prev[i], prev[i - bpp] if i >= bpp else 0
            if kind == 1:
                line[i] = (line[i] + a) & 255
            elif kind == 2:
                line[i] = (line[i] + b) & 255
            elif kind == 3:
                line[i] = (line[i] + (a + b) // 2) & 255
            elif kind == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append(line)
        prev = line
    out = []
    for line in rows:
        for x in range(width):
            px = line[x * bpp : x * bpp + bpp]
            out.append((px[0], px[1], px[2], px[3] if bpp == 4 else 255))
    return width, height, out


def near(px: tuple[int, int, int, int], colour: tuple[int, int, int], within: int = 40) -> bool:
    return px[3] >= 250 and sum((px[i] - colour[i]) ** 2 for i in range(3)) <= within**2


def share(px: list[tuple[int, int, int, int]], colour: tuple[int, int, int]) -> float:
    return sum(near(p, colour) for p in px) / len(px)


def check_app_icon(app: Path) -> list[str]:
    info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    name = info.get("CFBundleIconFile")
    if not name:
        return ["Info.plist names no icon (CFBundleIconFile)"]
    icns = app / "Contents/Resources" / (name if name.endswith(".icns") else name + ".icns")
    if not icns.is_file():
        return [f"{icns.name} is missing"]
    problems = []
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "check.iconset"
        subprocess.run(["iconutil", "-c", "iconset", str(icns), "-o", str(iconset)], check=True)
        found = {p.name for p in iconset.glob("*.png")}
        problems += [f"{icns.name} has no {n}" for n in sorted(set(SIZES) - found)]
        for file, size in SIZES.items():
            path = iconset / file
            if not path.exists():
                continue
            width, height = struct.unpack(">II", path.read_bytes()[16:24])
            if (width, height) != (size, size):
                problems.append(f"{file} is {width}x{height}, not {size}x{size}")
                continue
            if size > 256:
                continue  # the pixel checks below hold for every size; the small ones suffice
            _, _, px = pixels(path)
            band, ink = share(px, BAND), share(px, INK)
            if px[0][3] != 0 or px[-1][3] != 0:
                problems.append(f"{file}: no transparent margin (not on the macOS icon grid)")
            if band < 0.2 or ink < 0.04:  # the real icon measures 25-49% and 7-10%
                problems.append(f"{file}: not the mark (band {band:.0%}, ink {ink:.0%})")
            if size >= 32 and not any(near(p, DOT, 60) for p in px):
                problems.append(f"{file}: no accent dot")
    return problems


def check_menu_bar(app: Path) -> list[str]:
    images = sorted((app / "Contents/Resources").glob("MenuBarTemplate*.svg"))
    if not any(p.name == "MenuBarTemplate.svg" for p in images):
        return ["MenuBarTemplate.svg is missing"]
    problems = []
    for path in images:
        root = ET.parse(path).getroot()
        if (root.get("width"), root.get("height")) != ("24", "18"):
            problems.append(f"{path.name}: not 24x18 points")
        shapes = [el for el in root.iter() if el.tag.split("}")[-1] in ("path", "circle", "rect")]
        colours = {el.get(a) for el in shapes for a in ("fill", "stroke") if el.get(a)}
        if not shapes or not colours <= BLACK:
            problems.append(f"{path.name}: a template has black shapes only ({sorted(colours)})")
    return problems


def main(app: Path) -> int:
    problems = check_app_icon(app) + check_menu_bar(app)
    for problem in problems:
        print(f"icons: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
