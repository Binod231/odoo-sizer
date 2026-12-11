#!/usr/bin/env python3
"""Render docs/demo.gif: a terminal-style recording of real odoo-sizer commands.

The commands are actually executed (against a small synthetic access log created in a temp dir),
and their real output is drawn frame by frame. Needs Pillow and `odoo-sizer` on PATH.

    PATH=/path/to/venv/bin:$PATH python3 scripts/make-demo-gif.py
"""
import gzip
import os
import subprocess
import sys
import tempfile
import textwrap

from PIL import Image, ImageDraw, ImageFont

COLS, ROWS = 98, 20
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
FONT_SIZE = 15
BG, FG, PROMPT, DIM = (24, 26, 33), (220, 223, 228), (120, 220, 130), (140, 146, 160)
COMMANDS = [
    "odoo-sizer logplan access.log.gz",
    "odoo-sizer logplan access.log.gz --rps-per-core 12 --users 300",
]


def make_log(path):
    """Synthetic combined-format log: 30 minutes at ~2 req/s with one busy minute."""
    lines = []
    for m in range(30):
        n = 480 if m == 17 else 120
        for i in range(n):
            lines.append(f'203.0.113.7 - - [10/Dec/2026:11:{m:02d}:{i % 60:02d} +0000] '
                         f'"GET /shop/product-{i % 80} HTTP/1.1" 200 5120 "-" "demo"')
    with gzip.open(path, "wt") as f:
        f.write("\n".join(lines) + "\n")


def run(cmd, cwd):
    out = subprocess.run(cmd.split(), cwd=cwd, capture_output=True, text=True, timeout=60)
    if out.returncode != 0:
        sys.exit(f"command failed: {cmd}\n{out.stderr}")
    return out.stdout.rstrip("\n").splitlines()


def wrap(lines):
    out = []
    for line in lines:
        out += textwrap.wrap(line, COLS, subsequent_indent="  ") or [""]
    return out


def main():
    out_path = os.path.join(os.path.dirname(__file__), "..", "docs", "demo.gif")
    font = ImageFont.truetype(FONT_PATH, FONT_SIZE)
    cw = int(font.getlength("M"))
    lh = FONT_SIZE + 6
    pad = 14
    size = (COLS * cw + pad * 2, ROWS * lh + pad * 2 + 22)

    def frame(rows, cursor=True):
        img = Image.new("RGB", size, BG)
        d = ImageDraw.Draw(img)
        for i, c in enumerate((255, 95, 86), 0):
            d.ellipse((pad + i * 18, 8, pad + i * 18 + 10, 18), fill=[(255, 95, 86), (255, 189, 46), (39, 201, 63)][i])
        visible = rows[-ROWS:]
        for r, (text, kind) in enumerate(visible):
            y = pad + 22 + r * lh
            if kind == "cmd":
                d.text((pad, y), "$ ", font=font, fill=PROMPT)
                d.text((pad + 2 * cw, y), text, font=font, fill=FG)
            else:
                d.text((pad, y), text, font=font, fill=DIM if kind == "dim" else FG)
        if cursor and visible:
            text, kind = visible[-1]
            x = pad + ((2 if kind == "cmd" else 0) + len(text)) * cw
            y = pad + 22 + (len(visible) - 1) * lh
            d.rectangle((x, y + 2, x + cw - 2, y + lh - 3), fill=FG)
        return img.convert("P", palette=Image.ADAPTIVE, colors=32)

    frames, durations = [], []

    def add(img, ms):
        frames.append(img)
        durations.append(ms)

    with tempfile.TemporaryDirectory() as tmp:
        make_log(os.path.join(tmp, "access.log.gz"))
        rows = [("# Size an Odoo server from an access log. Sends no traffic to the site.", "dim")]
        add(frame(rows), 1400)
        for cmd in COMMANDS:
            output = wrap(run(cmd, tmp))
            rows.append(("", "cmd"))
            for i in range(0, len(cmd) + 1, 3):
                rows[-1] = (cmd[:i], "cmd")
                add(frame(rows), 60)
            rows[-1] = (cmd, "cmd")
            add(frame(rows), 500)
            for line in output:
                rows.append((line, "out"))
                add(frame(rows, cursor=False), 220)
            add(frame(rows, cursor=False), 2800)
        rows.append(("", "cmd"))
        add(frame(rows), 2500)

    frames[0].save(out_path, save_all=True, append_images=frames[1:], duration=durations, loop=0, optimize=True)
    print(f"wrote {os.path.abspath(out_path)} ({len(frames)} frames, {os.path.getsize(out_path) // 1024} KB)")


if __name__ == "__main__":
    main()
