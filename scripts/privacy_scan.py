#!/usr/bin/env python3
"""Scan tracked files for private data and secrets. Exits 1 on any hit."""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PATTERNS = {
    "phone number": re.compile(
        r"(?:\+\d[\d\s().-]{8,}\d|\(\d{3}\)\s*\d{3}[-.\s]?\d{4}|\b\d{3}[-.\s]\d{3}[-.\s]\d{4}\b)"
    ),
    "email address": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    "aws access key": re.compile(r"AKIA[0-9A-Z]{16}"),
    "github token": re.compile(r"gh[pousr]_[0-9A-Za-z]{20,}"),
    "github pat": re.compile(r"github_pat_[0-9A-Za-z_]{20,}"),
    "slack token": re.compile(r"xox[baprs]-[0-9A-Za-z-]{10,}"),
    "stripe live key": re.compile(r"sk_live_[0-9A-Za-z]{10,}"),
    "private key": re.compile(r"-----BEGIN (?:RSA |OPENSSH |EC |DSA )?PRIVATE KEY-----"),
}
COPYRIGHT = re.compile(r"Copyright (?:\(c\)|©)?\s*\d{4}(?:-\d{4})?\s+(.+)")
ALLOW_OWNER = re.compile(r"©|\(c\)|copyright|all rights reserved|\blicense\b", re.I)
SKIP_SUFFIX = {".pyc", ".pyo", ".png", ".jpg", ".jpeg", ".gif", ".pdf", ".zip", ".gz"}


def tracked_files() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True
    ).stdout
    return [p for p in out.decode().split("\0") if p]


def phone_hit(line: str) -> bool:
    for m in PATTERNS["phone number"].finditer(line):
        digits = re.sub(r"\D", "", m.group(0))
        if 10 <= len(digits) <= 15 and not digits.startswith("1555"):
            return True
    return False


def copyright_holder() -> str:
    """Return the holder name from the copyright line in LICENSE, or an empty string."""
    try:
        text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    except OSError:
        return ""
    for line in text.splitlines():
        m = COPYRIGHT.search(line)
        if m:
            return m.group(1).strip().rstrip(".;,").strip()
    return ""


def main() -> int:
    hits: list[str] = []
    owner = copyright_holder()
    if not owner:
        print("FAIL scan LICENSE has no copyright holder line")
        print("result failed=1")
        return 1
    for rel in tracked_files():
        path = ROOT / rel
        if path.suffix.lower() in SKIP_SUFFIX or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            for label, rx in PATTERNS.items():
                if label == "phone number":
                    if phone_hit(line):
                        hits.append(f"{rel}:{n} {label}")
                elif rx.search(line):
                    hits.append(f"{rel}:{n} {label}")
            if owner in line and not ALLOW_OWNER.search(line):
                hits.append(f"{rel}:{n} personal name outside a copyright or license line")
    for hit in hits:
        print(f"FAIL scan {hit}")
    if hits:
        print(f"result failed={len(hits)}")
        return 1
    print("PASS scan")
    return 0


if __name__ == "__main__":
    sys.exit(main())
