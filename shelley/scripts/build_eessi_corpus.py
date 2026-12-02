#!/usr/bin/env python3
"""
Build the EESSI corpus artifact for shelley find/build.

Reads the allowlist (shelley/data/eessi_allowlist.txt) and the matching Lua
modulefiles in one EESSI release's generic modules/all directory, writing one
entry per module version into eessi_corpus.json.gz.

Usage:
    shelley-build-eessi [options]
    python -m shelley.scripts.build_eessi_corpus [options]

Options:
    --eessi-root   EESSI CVMFS repository root (default: /cvmfs/software.eessi.io)
    --allowlist    Allowlist file (default: shelley/data/eessi_allowlist.txt)
    --out          Output path (default: shelley/data/eessi_corpus.json.gz)
    -v/--verbose   Debug logging
"""

from __future__ import annotations

import argparse
import gzip
import json
import logging
import re
import sys
from datetime import UTC, datetime
from fnmatch import fnmatchcase
from pathlib import Path
from typing import TypedDict

from shelley.utils.globals import CVMFS_EESSI_ROOT, DATA_DIR

log = logging.getLogger("build-eessi-corpus")

DEFAULT_ROOT = Path(CVMFS_EESSI_ROOT)
DEFAULT_ALLOWLIST = DATA_DIR / "eessi_allowlist.txt"
DEFAULT_OUT = DATA_DIR / "eessi_corpus.json.gz"
SCHEMA_VERSION = 1
SUBDIR = "generic"

# Modules whose whatis Extensions line lists R packages. Other modules (e.g.
# Python-bundle-PyPI) keep an empty map until their names are parsed safely.
R_EXTENSION_MODULES = frozenset({"R", "R-bundle-CRAN", "R-bundle-Bioconductor"})


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


class CorpusEntry(TypedDict):
    name: str
    version: str
    module: str
    description: str
    homepage: str
    r: str | None
    extensions: dict[str, str]


class CorpusDocument(TypedDict):
    schema_version: int
    generated_at: str
    eessi_root: str
    release: str
    subdir: str
    entry_count: int
    entries: list[CorpusEntry]


# ---------------------------------------------------------------------------
# Parse
# ---------------------------------------------------------------------------

_RELEASE_RE = re.compile(r"^#\s*release:\s*(\S+)")
_WHATIS_RE = re.compile(
    r'^whatis\((?:\[(=*)\[(.*?)\]\1\]|"(.*?)")\)', re.MULTILINE | re.DOTALL
)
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

    Multi-line whatis values are collapsed to single spaces. Extensions come from
    the whatis 'Extensions: name-ver, ...' line; each item is split at its first
    '-', which is safe for R (package names cannot contain '-').
    """
    whatis: dict[str, str] = {}
    for m in _WHATIS_RE.finditer(text):
        body = m.group(2) if m.group(2) is not None else m.group(3)
        key, sep, value = body.partition(":")
        if sep and key.strip() not in whatis:
            whatis[key.strip()] = " ".join(value.split())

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


# ---------------------------------------------------------------------------
# Scan
# ---------------------------------------------------------------------------


def modules_dir(eessi_root: Path, release: str) -> Path:
    """The release's generic modules/all directory."""
    return (
        eessi_root
        / "versions"
        / release
        / "software/linux/x86_64"
        / SUBDIR
        / "modules/all"
    )


def scan_entries(mod_dir: Path, patterns: list[str]) -> list[CorpusEntry]:
    """One entry per <Name>/<version>.lua whose Name matches an allowlist pattern."""
    names = sorted(d.name for d in mod_dir.iterdir() if d.is_dir())
    entries: list[CorpusEntry] = []
    for pattern in patterns:
        if not any(fnmatchcase(n, pattern) for n in names):
            log.warning(
                "Allowlist pattern %r matches no module in %s", pattern, mod_dir
            )

    for name in names:
        if not any(fnmatchcase(name, p) for p in patterns):
            continue
        for lua in sorted((mod_dir / name).glob("*.lua")):
            version = lua.name.removesuffix(".lua")
            parsed = parse_modulefile(lua.read_text())
            entries.append(
                CorpusEntry(
                    name=name,
                    version=version,
                    module=f"{name}/{version}",
                    description=parsed["description"],
                    homepage=parsed["homepage"],
                    r=parsed["r"],
                    extensions=parsed["extensions"]
                    if name in R_EXTENSION_MODULES
                    else {},
                )
            )
            log.debug(
                "%s/%s: %d extensions", name, version, len(entries[-1]["extensions"])
            )
    log.info("Scanned %d modules", len(entries))
    return entries


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def write_corpus(
    entries: list[CorpusEntry], eessi_root: Path, release: str, out_path: Path
) -> None:
    doc: CorpusDocument = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now(UTC).isoformat(),
        "eessi_root": str(eessi_root),
        "release": release,
        "subdir": SUBDIR,
        "entry_count": len(entries),
        "entries": entries,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(out_path, "wt", encoding="utf-8") as f:
        json.dump(doc, f, indent=2)
    log.info("Wrote %d entries → %s", len(entries), out_path)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build the EESSI corpus artifact for shelley find/build."
    )
    parser.add_argument(
        "--eessi-root",
        type=Path,
        default=DEFAULT_ROOT,
        help=f"EESSI CVMFS repository root (default: {DEFAULT_ROOT})",
    )
    parser.add_argument(
        "--allowlist",
        type=Path,
        default=DEFAULT_ALLOWLIST,
        help=f"Allowlist file (default: {DEFAULT_ALLOWLIST})",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help=f"Output path (default: {DEFAULT_OUT})",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        stream=sys.stderr,
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [build-eessi-corpus] %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )

    release, patterns = read_allowlist(args.allowlist)
    mod_dir = modules_dir(args.eessi_root, release)
    if not mod_dir.is_dir():
        parser.error(f"EESSI modules directory not found: {mod_dir}")

    entries = scan_entries(mod_dir, patterns)
    write_corpus(entries, args.eessi_root, release, args.out)

    print(f"\nArtifact : {args.out}")
    print(f"Release  : {release} ({SUBDIR})")
    print(f"Entries  : {len(entries)}")
    print(f"Tools    : {len({e['name'] for e in entries})}")


if __name__ == "__main__":
    main()
