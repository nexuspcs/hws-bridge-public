#!/usr/bin/env python3
"""Small things that are easy to get wrong in this repo and hard to see:

- a link or a picture in the docs that goes nowhere
- a photo that still says where and when it was taken
- a firmware that isn't mentioned in the README
- a version in the changelog that isn't in the right order, or has no date

  python3 tests/check_repo.py
"""

import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
files = subprocess.run(
    ["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True, check=True
).stdout.splitlines()
files = [f for f in files if (ROOT / f).is_file()]
wrong = []


def anchors(text):
    """The names GitHub gives the headings of a page."""
    for heading in re.findall(r"^#+ (.+)$", text, re.M):
        yield re.sub(r"[^\w\- ]", "", re.sub(r"[`*]|\]\(.*?\)", "", heading).lower()).strip().replace(" ", "-")


for f in files:
    if not f.endswith(".md"):
        continue
    text = (ROOT / f).read_text()
    for link in re.findall(r"\]\(([^)\s]+)\)", text) + re.findall(r"(?:src|href)=\"([^\"]+)\"", text):
        if re.match(r"(https?|mailto):", link) or link.startswith("../../"):  # the last are GitHub's own pages
            continue
        path, _, anchor = link.partition("#")
        page = (ROOT / f).parent / path if path else ROOT / f
        if not page.exists():
            wrong.append(f"{f}: {link} isn't there")
        elif anchor and page.suffix == ".md" and anchor not in anchors(page.read_text()):
            wrong.append(f"{f}: no heading for {link}")

for f in files:
    if f.lower().endswith((".jpg", ".jpeg", ".png", ".heic", ".mov", ".mp4")):
        data = (ROOT / f).read_bytes()
        if not f.endswith((".jpg", ".png")):
            wrong.append(f"{f}: only .jpg and .png, please")
        for what in (b"Exif\0\0", b"http://ns.adobe.com/", b"Photoshop 3.0", b"tEXt", b"iTXt", b"eXIf"):
            if what in data[:70000]:
                wrong.append(f"{f}: has hidden data in it, maybe where it was taken. Strip it: exiftool -all= {f}")
                break

readme = (ROOT / "README.md").read_text()
for f in files:
    if f.startswith("firmware/") and pathlib.Path(f).name not in readme:
        wrong.append(f"README.md doesn't mention {f}")

versions = re.findall(r"^## (\d+)\.(\d+)\.(\d+), (\d{1,2} \w+ \d{4})$", (ROOT / "CHANGELOG.md").read_text(), re.M)
numbers = [tuple(map(int, v[:3])) for v in versions]
if not numbers or numbers != sorted(set(numbers), reverse=True):
    wrong.append("CHANGELOG.md: the newest version goes first, as '## 1.2.3, 4 May 2027'")

for w in wrong:
    print(w)
print(f"{len(files)} files, {len(wrong)} problem(s)")
sys.exit(bool(wrong))
