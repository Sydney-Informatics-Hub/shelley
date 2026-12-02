#!/usr/bin/env python3
"""
Build the EESSI corpus artifact for shelley find/build.

Reads the allowlist (shelley/data/eessi_allowlist.txt) and the matching Lua
modulefiles in one EESSI release's generic modules/all directory.
"""

from __future__ import annotations

import re
from pathlib import Path

_RELEASE_RE = re.compile(r"^#\s*release:\s*(\S+)")
_WHATIS_RE = re.compile(r'^whatis\((?:\[(=*)\[(.*?)\]\1\]|"(.*?)")\)', re.MULTILINE)
_R_DEP_RE = re.compile(r'^depends_on\("R/([^"]+)"\)', re.MULTILINE)


def read_allowlist(path: Path) -> tuple[str, list[str]]:
    """Return (release, patterns). The release comes from the '# release: X' line."""
    release = None
    patterns: list[str] = []
    for line in path.read_text().splitlines():
        m = _RELEASE_RE.match(line.strip())
        if m:
            release = m.group(1)
            continue
        entry = line.split("#", 1)[0].strip()
        if entry:
            patterns.append(entry)
    if release is None:
        raise ValueError(f"{path}: missing '# release: <version>' line")
    return release, patterns


def parse_modulefile(text: str) -> dict:
    """Extract description, homepage, R dependency and extensions from a Lua modulefile.

    Extensions come from the whatis 'Extensions: name-ver, ...' line. Each entry is
    split at its first '-', which is safe for R (package names cannot contain '-').
    """
    whatis: dict[str, str] = {}
    for m in _WHATIS_RE.finditer(text):
        body = m.group(2) if m.group(2) is not None else m.group(3)
        key, sep, value = body.partition(":")
        if sep and key.strip() not in whatis:
            whatis[key.strip()] = value.strip()

    extensions: dict[str, str] = {}
    for item in whatis.get("Extensions", "").split(","):
        name, sep, version = item.strip().partition("-")
        if name and sep:
            extensions[name] = version

    r_dep = _R_DEP_RE.search(text)
    return {
        "description": whatis.get("Description", ""),
        "homepage": whatis.get("Homepage", ""),
        "r": r_dep.group(1) if r_dep else None,
        "extensions": extensions,
    }
