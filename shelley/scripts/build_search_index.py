#!/usr/bin/env python3
"""
Build the embedded SQLite search index (``search_index.db``) for shelley.

Joins local ``rsec_meta.json.gz`` and ``galaxy_singularity_cache.json.gz``
without network access, populates an external-content FTS5 table, and
optionally embeds tool descriptions when ``shelley[embeddings]`` is installed.

Usage:
    shelley-build-index [options]
    python -m shelley.scripts.build_search_index [options]
"""

from __future__ import annotations

import argparse
import gzip
import importlib.util
import json
import logging
import os
import sqlite3
import sys
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from shelley.tags import Tag
from shelley.utils.globals import DATA_DIR

log = logging.getLogger("build-search-index")

DEFAULT_RSEC_META = DATA_DIR / "rsec_meta.json.gz"
DEFAULT_GALAXY_CACHE = DATA_DIR / "galaxy_singularity_cache.json.gz"
DEFAULT_OUT = DATA_DIR / "search_index.db"

SCHEMA_VERSION = "1"
EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"
EMBEDDING_DIM = 384

_SCHEMA_SQL = """
CREATE TABLE index_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE tools (
    rowid            INTEGER PRIMARY KEY,
    cvmfs_id         TEXT NOT NULL UNIQUE,
    biotools_id      TEXT NOT NULL,
    name             TEXT NOT NULL,
    name_lower       TEXT NOT NULL,
    description      TEXT NOT NULL,
    homepage         TEXT NOT NULL,
    license          TEXT NOT NULL,
    edam_operations  TEXT NOT NULL,
    edam_topics      TEXT NOT NULL,
    edam_inputs      TEXT NOT NULL,
    edam_outputs     TEXT NOT NULL,
    version_count    INTEGER NOT NULL DEFAULT 1,
    citation_count   INTEGER NOT NULL DEFAULT 0,
    latest_mtime     REAL NOT NULL,
    embedding        BLOB
);

CREATE INDEX idx_tools_biotools_id ON tools(biotools_id);
CREATE INDEX idx_tools_name_lower  ON tools(name_lower);

CREATE VIRTUAL TABLE tools_fts USING fts5(
    name,
    cvmfs_id,
    edam_operations,
    edam_topics,
    description,
    content='tools',
    content_rowid='rowid',
    tokenize='porter unicode61'
);
"""


@dataclass(frozen=True)
class CvmfsToolSummary:
    """Aggregated CVMFS container metadata for a single tool name."""

    cvmfs_id: str
    version_count: int
    latest_mtime: float


@dataclass(frozen=True)
class IndexedToolRow:
    """Joined CVMFS + RSEC row ready for insertion into ``tools``."""

    cvmfs_id: str
    biotools_id: str
    name: str
    name_lower: str
    description: str
    homepage: str
    license: str
    edam_operations: str
    edam_topics: str
    edam_inputs: str
    edam_outputs: str
    version_count: int
    citation_count: int
    latest_mtime: float


def _embeddings_available() -> bool:
    """Return True if optional ``numpy`` and ``fastembed`` packages are installed."""
    return (
        importlib.util.find_spec("numpy") is not None
        and importlib.util.find_spec("fastembed") is not None
    )


def _group_cvmfs_entries(entries: list[dict[str, Any]]) -> dict[str, CvmfsToolSummary]:
    """Group tagged CVMFS entries by lowercased tool name."""
    grouped: dict[str, dict[str, Any]] = {}
    for entry in entries:
        tag_raw = entry.get("tag")
        tool_name = entry.get("tool_name")
        if not tag_raw or not tool_name:
            continue
        key = str(tool_name).lower()
        bucket = grouped.setdefault(
            key,
            {"cvmfs_id": str(tool_name), "versions": set(), "latest_mtime": 0.0},
        )
        tag = Tag(str(tag_raw))
        if tag.is_release:
            bucket["versions"].add(tag.version)
        mtime = float(entry.get("mtime") or 0.0)
        if mtime > bucket["latest_mtime"]:
            bucket["latest_mtime"] = mtime

    return {
        key: CvmfsToolSummary(
            cvmfs_id=data["cvmfs_id"],
            version_count=len(data["versions"]),
            latest_mtime=data["latest_mtime"],
        )
        for key, data in grouped.items()
    }


def _build_row(summary: CvmfsToolSummary, entry: dict[str, Any]) -> IndexedToolRow:
    """Convert a matched CVMFS summary and RSEC entry into an ``IndexedToolRow``."""
    name = str(entry.get("name") or summary.cvmfs_id)
    return IndexedToolRow(
        cvmfs_id=summary.cvmfs_id,
        biotools_id=str(entry["id"]).lower(),
        name=name,
        name_lower=name.lower(),
        description=str(entry.get("description") or ""),
        homepage=str(entry.get("homepage") or ""),
        license=str(entry.get("license") or ""),
        edam_operations="; ".join(entry.get("edam-operations") or []),
        edam_topics="; ".join(entry.get("edam-topics") or []),
        edam_inputs="; ".join(entry.get("edam-inputs") or []),
        edam_outputs="; ".join(entry.get("edam-outputs") or []),
        version_count=summary.version_count,
        citation_count=int(entry.get("citation_count") or 0),
        latest_mtime=summary.latest_mtime,
    )


def match_cvmfs_to_rsec(
    cvmfs_entries: list[dict[str, Any]], rsec_entries: list[dict[str, Any]]
) -> list[IndexedToolRow]:
    """Match CVMFS container tools to RSEC bio.tools metadata (exact ID, then -/_ normalised)."""
    cvmfs_tools = _group_cvmfs_entries(cvmfs_entries)

    rsec_by_exact: dict[str, dict[str, Any]] = {}
    rsec_by_norm: dict[str, dict[str, Any]] = {}
    for entry in sorted(rsec_entries, key=lambda e: str(e["id"]).lower()):
        exact_key = str(entry["id"]).lower()
        rsec_by_exact[exact_key] = entry
        rsec_by_norm.setdefault(exact_key.replace("-", "_"), entry)

    claimed_biotools: set[str] = set()
    matched: dict[str, IndexedToolRow] = {}

    def record(cvmfs_key: str, entry: dict[str, Any]) -> None:
        claimed_biotools.add(str(entry["id"]).lower())
        matched[cvmfs_key] = _build_row(cvmfs_tools[cvmfs_key], entry)

    # Pass A1: Exact lowercase ID match
    for cvmfs_key in sorted(cvmfs_tools):
        if cvmfs_key in matched:
            continue
        candidate = rsec_by_exact.get(cvmfs_key)
        if (
            candidate is not None
            and str(candidate["id"]).lower() not in claimed_biotools
        ):
            record(cvmfs_key, candidate)

    # Pass A2: Separator-normalised ID match
    for cvmfs_key in sorted(cvmfs_tools):
        if cvmfs_key in matched:
            continue
        candidate = rsec_by_norm.get(cvmfs_key.replace("-", "_"))
        if (
            candidate is not None
            and str(candidate["id"]).lower() not in claimed_biotools
        ):
            record(cvmfs_key, candidate)

    return [matched[k] for k in sorted(matched)]


def _embedding_text(row: IndexedToolRow) -> str:
    """Format the document string embedded for a tool."""
    return (
        f"{row.name} ({row.cvmfs_id}): {row.description}"
        f" | Operations: {row.edam_operations} | Topics: {row.edam_topics}"
    )


def _compute_embeddings(rows: list[IndexedToolRow]) -> list[bytes]:
    """Compute L2-normalised float16[384] embedding blobs via fastembed."""
    import numpy as np  # noqa: PLC0415
    from fastembed import TextEmbedding  # noqa: PLC0415
    from rich.console import Console  # noqa: PLC0415
    from rich.progress import (  # noqa: PLC0415
        BarColumn,
        MofNCompleteColumn,
        Progress,
        SpinnerColumn,
        TaskProgressColumn,
        TextColumn,
        TimeElapsedColumn,
        TimeRemainingColumn,
    )

    from shelley.search.embeddings import resolve_model_cache  # noqa: PLC0415

    cache_dir, local_files_only = resolve_model_cache()
    model = TextEmbedding(
        EMBEDDING_MODEL,
        cache_dir=str(cache_dir),
        local_files_only=local_files_only,
    )
    texts = [_embedding_text(row) for row in rows]
    order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
    sorted_texts = [texts[i] for i in order]

    blobs: list[bytes] = [b""] * len(rows)
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        MofNCompleteColumn(),
        TaskProgressColumn(),
        TimeElapsedColumn(),
        TimeRemainingColumn(),
        console=Console(stderr=True),
    ) as progress:
        task = progress.add_task(f"Embedding ({EMBEDDING_MODEL})", total=len(rows))
        for orig_idx, vec in zip(
            order, model.embed(sorted_texts, batch_size=16), strict=True
        ):
            arr = np.asarray(vec, dtype=np.float32)
            norm = float(np.linalg.norm(arr))
            if norm > 0.0:
                arr = arr / norm
            blobs[orig_idx] = arr.astype(np.float16).tobytes()
            progress.advance(task)
    return blobs


def build_index(
    rsec_meta_path: Path,
    galaxy_cache_path: Path,
    out_path: Path,
    *,
    generate_embeddings: bool = False,
) -> int:
    """Build ``search_index.db`` atomically from local RSEC and Galaxy artifacts."""
    with gzip.open(rsec_meta_path, "rt", encoding="utf-8") as f:
        rsec_doc = json.load(f)
    with gzip.open(galaxy_cache_path, "rt", encoding="utf-8") as f:
        galaxy_doc = json.load(f)

    rows = match_cvmfs_to_rsec(
        galaxy_doc.get("entries") or [],
        rsec_doc.get("entries") or [],
    )

    embeddings: list[bytes | None]
    if generate_embeddings and rows:
        log.info("Computing %s embeddings for %d tools ...", EMBEDDING_MODEL, len(rows))
        embeddings = list(_compute_embeddings(rows))
        embedding_model = EMBEDDING_MODEL
        embedding_dim = str(EMBEDDING_DIM)
    else:
        embeddings = [None] * len(rows)
        embedding_model = ""
        embedding_dim = "0"

    meta_rows = [
        ("schema_version", SCHEMA_VERSION),
        ("generated_at", datetime.now(UTC).isoformat()),
        ("rsec_source_commit", str(rsec_doc.get("source_commit") or "unknown")),
        ("galaxy_generated_at", str(galaxy_doc.get("generated_at") or "unknown")),
        ("tool_count", str(len(rows))),
        ("embedding_model", embedding_model),
        ("embedding_dim", embedding_dim),
    ]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{out_path.name}.", suffix=".tmp", dir=out_path.parent
    )
    os.close(fd)
    tmp_path = Path(tmp_name)

    try:
        conn = sqlite3.connect(tmp_path)
        try:
            conn.executescript(_SCHEMA_SQL)
            conn.executemany(
                "INSERT INTO index_meta (key, value) VALUES (?, ?)",
                meta_rows,
            )
            conn.executemany(
                """
                INSERT INTO tools (
                    cvmfs_id, biotools_id, name, name_lower, description,
                    homepage, license, edam_operations, edam_topics,
                    edam_inputs, edam_outputs, version_count, citation_count,
                    latest_mtime, embedding
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        r.cvmfs_id,
                        r.biotools_id,
                        r.name,
                        r.name_lower,
                        r.description,
                        r.homepage,
                        r.license,
                        r.edam_operations,
                        r.edam_topics,
                        r.edam_inputs,
                        r.edam_outputs,
                        r.version_count,
                        r.citation_count,
                        r.latest_mtime,
                        emb,
                    )
                    for r, emb in zip(rows, embeddings, strict=True)
                ],
            )
            conn.execute("INSERT INTO tools_fts(tools_fts) VALUES('rebuild')")
            conn.execute("INSERT INTO tools_fts(tools_fts) VALUES('optimize')")
            conn.commit()
            conn.execute("ANALYZE")
            conn.execute("VACUUM")
        finally:
            conn.close()
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, out_path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise

    log.info("Wrote %d indexed tools → %s", len(rows), out_path)
    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build the embedded SQLite search index from local RSEC and Galaxy caches."
    )
    parser.add_argument(
        "--rsec-meta",
        type=Path,
        default=DEFAULT_RSEC_META,
        help=f"RSEC metadata cache (default: {DEFAULT_RSEC_META})",
    )
    parser.add_argument(
        "--galaxy-cache",
        type=Path,
        default=DEFAULT_GALAXY_CACHE,
        help=f"Galaxy singularity cache (default: {DEFAULT_GALAXY_CACHE})",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help=f"Output SQLite database path (default: {DEFAULT_OUT})",
    )
    parser.add_argument(
        "--embeddings",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Generate float16 embeddings (default: enabled if shelley[embeddings] is installed)",
    )
    parser.add_argument(
        "--require-embeddings",
        action="store_true",
        help="Exit 1 if fastembed/numpy is missing or embedding generation fails",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        stream=sys.stderr,
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [build-search-index] %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )

    has_embeddings = _embeddings_available()
    if args.require_embeddings:
        if args.embeddings is False:
            log.error("--require-embeddings cannot be combined with --no-embeddings")
            sys.exit(1)
        if not has_embeddings:
            log.error(
                "--require-embeddings requested, but numpy/fastembed are not installed"
            )
            sys.exit(1)
        use_embeddings = True
    elif args.embeddings is True:
        if not has_embeddings:
            log.error("--embeddings requested, but numpy/fastembed are not installed")
            sys.exit(1)
        use_embeddings = True
    elif args.embeddings is False:
        use_embeddings = False
    else:
        use_embeddings = has_embeddings
        if not use_embeddings:
            log.warning(
                "shelley[embeddings] not installed; building index with embedding = NULL"
            )

    try:
        count = build_index(
            args.rsec_meta,
            args.galaxy_cache,
            args.out,
            generate_embeddings=use_embeddings,
        )
    except Exception as exc:
        if args.require_embeddings:
            log.error("Index build failed with --require-embeddings: %s", exc)
            sys.exit(1)
        raise

    print(f"\nArtifact : {args.out}")
    print(f"Tools    : {count}")
    print(f"Vectors  : {'yes' if use_embeddings else 'no (NULL)'}")


if __name__ == "__main__":
    main()
