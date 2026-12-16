"""Lexical SQLite FTS5 search engine with coordination-weighted BM25 and popularity boost.

Uses stdlib ``sqlite3`` only (zero third-party dependencies) against the
pre-built, read-only ``search_index.db``.
"""

from __future__ import annotations

import math
import re
import sqlite3
from dataclasses import dataclass
from difflib import get_close_matches
from pathlib import Path

from shelley.utils.constants import STOP_WORDS
from shelley.utils.globals import DATA_DIR

DEFAULT_DB_PATH = DATA_DIR / "search_index.db"

DEFAULT_BM25_WEIGHTS: tuple[float, float, float, float, float] = (
    10.0,
    3.0,
    4.5,
    3.5,
    2.0,
)
DEFAULT_COVERAGE_EXP = 1.6
LEX_CITATION_WEIGHT = 0.07
LEX_VERSION_WEIGHT = 0.07


@dataclass(frozen=True)
class LexicalConfig:
    """Tunable parameters for coordination-weighted FTS5 BM25 search."""

    bm25_weights: tuple[float, float, float, float, float] = DEFAULT_BM25_WEIGHTS
    coverage_exp: float = DEFAULT_COVERAGE_EXP
    citation_weight: float = LEX_CITATION_WEIGHT
    version_weight: float = LEX_VERSION_WEIGHT

    def __post_init__(self) -> None:
        if len(self.bm25_weights) != 5 or not all(
            math.isfinite(w) for w in self.bm25_weights
        ):
            raise ValueError(
                f"bm25_weights must be 5 finite floats, got {self.bm25_weights!r}"
            )


_ALL_STOP_WORDS: frozenset[str] = frozenset().union(*STOP_WORDS.values())
_TOKEN_CLEAN_RE = re.compile(r"[^\w\s\-]")

_SYNONYM_GROUPS: dict[str, tuple[str, ...]] = {
    "rnaseq": ("rna seq", "rnaseq", "rna sequencing"),
    "rna-seq": ("rna seq", "rnaseq", "rna sequencing"),
    "scrnaseq": ("single cell", "scrnaseq"),
    "single-cell": ("single cell", "singlecell"),
    "singlecell": ("single cell", "singlecell"),
    "bacterial": ("bacterial", "bacteria"),
    "bacteria": ("bacterial", "bacteria"),
    "phylogenetics": ("phylogenetics", "phylogeny"),
    "phylogenetic": ("phylogenetics", "phylogeny"),
    "phylogeny": ("phylogenetics", "phylogeny"),
    "phylogenies": ("phylogenetics", "phylogeny"),
}

_SELECT_COLUMNS = """
    t.rowid,
    t.cvmfs_id,
    t.biotools_id,
    t.name,
    t.description,
    t.homepage,
    t.license,
    t.edam_operations,
    t.edam_topics,
    t.edam_inputs,
    t.edam_outputs,
    t.version_count,
    t.citation_count,
    t.latest_mtime
"""

# Built only from constants. Runtime values must be bound with ``?``, never
# interpolated into the SQL text.
_SEARCH_SQL = (
    "SELECT "
    + _SELECT_COLUMNS
    + """,
        -bm25(tools_fts, ?, ?, ?, ?, ?) AS raw_bm25
    FROM tools_fts
    JOIN tools t ON t.rowid = tools_fts.rowid
    WHERE tools_fts MATCH ?
    """
)
SELECT_ALL_TOOLS_SQL = "SELECT " + _SELECT_COLUMNS + " FROM tools t ORDER BY t.rowid"
SELECT_TOOLS_BY_ROWID_SQL = (
    "SELECT "
    + _SELECT_COLUMNS
    + " FROM tools t WHERE t.rowid IN (SELECT value FROM json_each(?))"
)
_LOOKUP_SQL: tuple[str, ...] = (
    "SELECT " + _SELECT_COLUMNS + " FROM tools t WHERE LOWER(t.cvmfs_id) = ? LIMIT 1",
    "SELECT " + _SELECT_COLUMNS + " FROM tools t WHERE LOWER(t.biotools_id) = ? "
    "ORDER BY t.citation_count DESC, t.cvmfs_id ASC LIMIT 1",
    "SELECT " + _SELECT_COLUMNS + " FROM tools t WHERE t.name_lower = ? "
    "ORDER BY t.citation_count DESC, t.cvmfs_id ASC LIMIT 1",
)


@dataclass(frozen=True)
class SearchHit:
    """One ranked or looked-up tool from ``search_index.db``."""

    rowid: int
    cvmfs_id: str
    biotools_id: str
    name: str
    description: str
    homepage: str
    license: str
    edam_operations: tuple[str, ...]
    edam_topics: tuple[str, ...]
    edam_inputs: tuple[str, ...]
    edam_outputs: tuple[str, ...]
    version_count: int
    citation_count: int
    latest_mtime: float
    score: float = 0.0


def _split_edam(raw: str) -> tuple[str, ...]:
    if not raw:
        return ()
    return tuple(part for part in raw.split("; ") if part)


def _fts_quote(term: str) -> str:
    cleaned = term.replace('"', "").strip()
    return f'"{cleaned}"'


def normalise_query(query: str) -> list[str]:
    """Lowercase, strip non-word punctuation (preserving hyphens), and drop stopwords."""
    cleaned = _TOKEN_CLEAN_RE.sub(" ", query.lower())
    raw_tokens = [tok.strip("-") for tok in cleaned.split()]
    raw_tokens = [tok for tok in raw_tokens if tok]
    if not raw_tokens:
        return []
    filtered = [tok for tok in raw_tokens if tok not in _ALL_STOP_WORDS]
    return filtered if filtered else raw_tokens


def build_fts_clauses(tokens: list[str]) -> list[str]:
    """Convert normalised tokens into syntax-safe, deduplicated FTS5 clauses."""
    clauses: list[str] = []
    for token in tokens:
        if token in _SYNONYM_GROUPS:
            terms = [_fts_quote(t) for t in _SYNONYM_GROUPS[token]]
            clauses.append("(" + " OR ".join(terms) + ")")
        elif "-" in token:
            parts = [p for p in token.split("-") if p]
            if len(parts) > 1:
                spaced = _fts_quote(" ".join(parts))
                joined = _fts_quote("".join(parts))
                clauses.append(f"({spaced} OR {joined})")
            elif parts:
                clauses.append(_fts_quote(parts[0]))
        else:
            clauses.append(_fts_quote(token))
    return list(dict.fromkeys(clauses))


def _row_to_hit(row: sqlite3.Row, score: float = 0.0) -> SearchHit:
    return SearchHit(
        rowid=int(row["rowid"]),
        cvmfs_id=str(row["cvmfs_id"]),
        biotools_id=str(row["biotools_id"]),
        name=str(row["name"]),
        description=str(row["description"]),
        homepage=str(row["homepage"]),
        license=str(row["license"]),
        edam_operations=_split_edam(str(row["edam_operations"])),
        edam_topics=_split_edam(str(row["edam_topics"])),
        edam_inputs=_split_edam(str(row["edam_inputs"])),
        edam_outputs=_split_edam(str(row["edam_outputs"])),
        version_count=int(row["version_count"]),
        citation_count=int(row["citation_count"]),
        latest_mtime=float(row["latest_mtime"]),
        score=score,
    )


def _name_variants(name: str) -> list[str]:
    lower = name.strip().lower()
    if not lower:
        return []
    return list(
        dict.fromkeys([lower, lower.replace("_", "-"), lower.replace("-", "_")])
    )


class SqliteSearchIndex:
    """Read-only SQLite FTS5 search engine backed by ``search_index.db``."""

    def __init__(
        self,
        db_path: Path | None = None,
        *,
        config: LexicalConfig | None = None,
    ) -> None:
        self.db_path = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
        self.config = config if config is not None else LexicalConfig()
        self._conn: sqlite3.Connection | None = None

    def _connect(self) -> sqlite3.Connection:
        if self._conn is None:
            if not self.db_path.is_file():
                raise FileNotFoundError(self.db_path)
            uri = f"{self.db_path.resolve().as_uri()}?mode=ro"
            conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            self._conn = conn
        return self._conn

    def close(self) -> None:
        """Close the underlying SQLite connection if open."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def meta(self) -> dict[str, str]:
        """Return all key-value pairs from ``index_meta``."""
        conn = self._connect()
        rows = conn.execute("SELECT key, value FROM index_meta").fetchall()
        return {str(r["key"]): str(r["value"]) for r in rows}

    def search(
        self,
        query: str,
        limit: int | None = None,
        *,
        apply_popularity: bool = True,
        config: LexicalConfig | None = None,
    ) -> list[SearchHit]:
        """Search tools using coordination-weighted FTS5 BM25 (+ optional popularity boost)."""
        cfg = config if config is not None else self.config
        clauses = build_fts_clauses(normalise_query(query))
        if not clauses:
            return []

        conn = self._connect()
        clause_counts: dict[int, int] = {}
        for clause in clauses:
            for (rowid,) in conn.execute(
                "SELECT rowid FROM tools_fts WHERE tools_fts MATCH ?", (clause,)
            ):
                clause_counts[int(rowid)] = clause_counts.get(int(rowid), 0) + 1

        if not clause_counts:
            return []

        weights = tuple(float(w) for w in cfg.bm25_weights)
        combined_query = " OR ".join(clauses)
        rows = conn.execute(_SEARCH_SQL, (*weights, combined_query)).fetchall()

        if not rows:
            return []

        raw_scores = [max(0.0, float(r["raw_bm25"] or 0.0)) for r in rows]
        max_bm25 = max(raw_scores) if raw_scores else 0.0
        total_clauses = len(clauses)

        hits: list[SearchHit] = []
        for row, raw_bm25 in zip(rows, raw_scores, strict=True):
            rowid = int(row["rowid"])
            matched = clause_counts.get(rowid, 1)
            coverage = (matched / total_clauses) ** cfg.coverage_exp
            bm25_norm = raw_bm25 / max_bm25 if max_bm25 > 0.0 else 0.0
            if apply_popularity:
                citations = max(0, int(row["citation_count"] or 0))
                versions = max(0, int(row["version_count"] or 0))
                score = coverage * (
                    bm25_norm
                    + cfg.citation_weight * math.log10(1 + citations)
                    + cfg.version_weight * math.log10(1 + versions)
                )
            else:
                score = coverage * bm25_norm
            hits.append(_row_to_hit(row, score=score))

        hits.sort(key=lambda h: (-round(h.score, 6), h.cvmfs_id))
        return hits[:limit] if limit is not None else hits

    def lookup_tool(self, name: str) -> SearchHit | None:
        """Look up a tool by ``cvmfs_id``, ``biotools_id``, or ``name_lower``."""
        variants = _name_variants(name)
        if not variants:
            return None

        conn = self._connect()
        for sql in _LOOKUP_SQL:
            for variant in variants:
                row = conn.execute(sql, (variant,)).fetchone()
                if row is not None:
                    return _row_to_hit(row)
        return None

    def suggest(
        self, name: str, limit: int = 8, cutoff: float = 0.6
    ) -> tuple[tuple[str, str], ...]:
        """Return deduplicated ``(cvmfs_id, description)`` close matches."""
        query = name.strip().lower()
        if not query or limit < 1:
            return ()

        conn = self._connect()
        rows = conn.execute(
            "SELECT cvmfs_id, biotools_id, name_lower, description "
            "FROM tools ORDER BY citation_count DESC, cvmfs_id ASC"
        ).fetchall()

        key_to_pair: dict[str, tuple[str, str]] = {}
        for row in rows:
            pair = (str(row["cvmfs_id"]), str(row["description"]))
            for key in (
                str(row["cvmfs_id"]).lower(),
                str(row["biotools_id"]).lower(),
                str(row["name_lower"]),
            ):
                if key:
                    key_to_pair.setdefault(key, pair)

        close = get_close_matches(query, key_to_pair.keys(), n=limit * 3, cutoff=cutoff)
        seen: set[str] = set()
        out: list[tuple[str, str]] = []
        for match_key in close:
            pair = key_to_pair[match_key]
            if pair[0] not in seen:
                seen.add(pair[0])
                out.append(pair)
                if len(out) >= limit:
                    break
        return tuple(out)
