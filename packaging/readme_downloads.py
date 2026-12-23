"""Rewrite the Download section of README.md from the latest GitHub release.

The section sits between the ``downloads:start`` and ``downloads:end`` markers. It names the version and
date and lists an installer per computer with its size. Run by .github/workflows/readme-downloads.yml
after every release, so the repository's front page always names the newest version.

    python packaging/readme_downloads.py release.json   # release.json: GET /repos/ryanbarnal/dupesort/releases/latest
"""
import json
import re
import sys
from datetime import datetime
from pathlib import Path

README = Path(__file__).resolve().parent.parent / "README.md"
BASE = "https://github.com/ryanbarnal/dupesort/releases"
# Installers only; anything else on the release (update files, checksums) is left out. First match wins.
SYSTEMS = [
    (r"windows.*\.exe$", "Windows 10 and 11 (64-bit)"),
    (r"macos.*arm64\.dmg$", "Mac with Apple silicon (M1 and later)"),
    (r"macos.*(x64|x86_64|intel).*\.dmg$", "Mac with Intel"),
    (r"linux.*\.tar\.gz$", "Linux (64-bit, .tar.gz)"),
]
START = "<!-- downloads:start"
END = "<!-- downloads:end -->"


def section(rel):
    version = str(rel.get("tag_name", "")).lstrip("v")
    if not re.match(r"^\d+\.\d+\.\d+", version):
        raise SystemExit(f"Not a release: {rel.get('tag_name')}")
    when = datetime.fromisoformat(str(rel.get("published_at", "")).replace("Z", "+00:00"))
    date = f"{when.day} {when:%B %Y}"
    rows = []
    for pattern, label in SYSTEMS:
        a = next((a for a in rel.get("assets", []) if re.search(pattern, a["name"], re.I)), None)
        if a:
            rows.append(f"| {label} | [{a['name']}]({a['browser_download_url']}) | {round(a['size'] / 1048576)} MB |")
    return "\n".join([
        f"{START} (written by packaging/readme_downloads.py after each release; edits here are replaced) -->",
        "## Download",
        "",
        f"**Latest version: {version}**, released {date}. [What's new]({BASE}/tag/{rel['tag_name']}) · [All versions]({BASE})",
        "",
        "| Computer | Installer | Size |",
        "| --- | --- | --- |",
        *rows,
        "",
        "Or do a quick check in the browser, no installation: [dupesort.ryanbarnal.com](https://dupesort.ryanbarnal.com/).",
        "The installers aren't code-signed yet: on Windows choose **More info → Run anyway**; on a Mac, right-click the",
        "app and choose **Open** the first time. More in [Installing](#installing).",
        END,
    ])


def main():
    rel = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8") if len(sys.argv) > 1 else sys.stdin.read())
    block = section(rel)
    text = README.read_text(encoding="utf-8")
    old = re.compile(re.escape(START) + r".*?" + re.escape(END), re.S)
    if old.search(text):
        out = old.sub(lambda _: block, text, count=1)
    elif "\n## What it does\n" in text:
        # The first time, the section goes after the opening paragraphs, before "## What it does".
        out = text.replace("\n## What it does\n", f"\n{block}\n\n## What it does\n", 1)
    else:
        raise SystemExit("No place for the Download section in README.md")
    README.write_text(out, encoding="utf-8")
    print(f"README: DupeSort {rel['tag_name']}, {block.count('| [')} installers")


if __name__ == "__main__":
    main()
