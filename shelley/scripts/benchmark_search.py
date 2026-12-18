#!/usr/bin/env python3
"""Developer benchmark tool comparing Lexical, Semantic, and Hybrid RRF tool ranks.

Reads ``shelley/data/search_index.db`` read-only without mutating production code
or data artifacts. Works in Lexical-only mode when ``shelley[embeddings]`` is
not installed, and full Lexical + Semantic + Hybrid RRF mode when installed.

Usage:
    uv run python -m shelley.scripts.benchmark_search [options]
"""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path
from typing import Any, Literal

import yaml  # type: ignore[import-untyped]
from rich.box import ROUNDED
from rich.console import Console
from rich.rule import Rule
from rich.table import Table

from shelley.search.embeddings import (
    HybridConfig,
    HybridSearchEngine,
    compute_adoption_boost,
    embeddings_available,
    fuse_rrf,
)
from shelley.search.sqlite_source import (
    DEFAULT_DB_PATH,
    SELECT_ALL_TOOLS_SQL,
    LexicalConfig,
    SearchHit,
    SqliteSearchIndex,
    _row_to_hit,
    build_fts_clauses,
    normalise_query,
)
from shelley.utils.style import MORE_ABOVE, MORE_BELOW, STATUS

FailureReason = Literal[
    "PASS",
    "NOT_IN_INDEX",
    "LEX_ZERO_MATCH",
    "LEX_OUTSIDE_POOL",
    "SEM_OUTSIDE_POOL",
    "BOTH_OUTSIDE_POOL",
    "OUTRANKED_IN_RRF",
]

_FTS_FIELDS: tuple[tuple[str, str], ...] = (
    ("name", "name"),
    ("cvmfs_id", "id"),
    ("edam_operations", "edam_op"),
    ("edam_topics", "edam_topic"),
    ("description", "desc"),
)
_FTS_FIELD_LABELS: dict[str, str] = dict(_FTS_FIELDS)


@dataclass(frozen=True)
class BenchmarkCase:
    """One query and its expected target ``cvmfs_id`` list."""

    query: str
    targets: tuple[str, ...]
    min_hits_at_5: int = 1
    notes: str = ""


@dataclass(frozen=True)
class ToolRecord:
    """Lightweight tool metadata preloaded from ``tools``."""

    rowid: int
    cvmfs_id: str
    biotools_id: str
    name: str
    description: str
    citation_count: int
    version_count: int


_DEFAULT_HYBRID = HybridConfig()
_DEFAULT_LEXICAL = _DEFAULT_HYBRID.lexical


@dataclass(frozen=True)
class RankParams:
    """Tunable parameters for lexical, semantic, and hybrid RRF evaluation."""

    bm25_weights: tuple[float, float, float, float, float] = (
        _DEFAULT_LEXICAL.bm25_weights
    )
    coverage_exp: float = _DEFAULT_LEXICAL.coverage_exp
    lex_citation_weight: float = _DEFAULT_LEXICAL.citation_weight
    lex_version_weight: float = _DEFAULT_LEXICAL.version_weight
    rrf_k: int = _DEFAULT_HYBRID.rrf_k
    citation_beta: float = _DEFAULT_HYBRID.citation_beta
    version_gamma: float = _DEFAULT_HYBRID.version_gamma
    lex_weight: float = _DEFAULT_HYBRID.lexical_weight
    sem_weight: float = _DEFAULT_HYBRID.semantic_weight
    candidate_pool: int = _DEFAULT_HYBRID.candidate_pool
    min_similarity: float = _DEFAULT_HYBRID.min_similarity
    semantic_only_min_similarity: float = _DEFAULT_HYBRID.semantic_only_min_similarity
    use_query_embed: bool = _DEFAULT_HYBRID.use_query_embed

    def to_lexical_config(self) -> LexicalConfig:
        """Convert lexical fields into a production ``LexicalConfig``."""
        return LexicalConfig(
            bm25_weights=self.bm25_weights,
            coverage_exp=self.coverage_exp,
            citation_weight=self.lex_citation_weight,
            version_weight=self.lex_version_weight,
        )

    def to_hybrid_config(self) -> HybridConfig:
        """Convert all fields into a production ``HybridConfig``."""
        return HybridConfig(
            lexical=self.to_lexical_config(),
            rrf_k=self.rrf_k,
            lexical_weight=self.lex_weight,
            semantic_weight=self.sem_weight,
            citation_beta=self.citation_beta,
            version_gamma=self.version_gamma,
            candidate_pool=self.candidate_pool,
            min_similarity=self.min_similarity,
            semantic_only_min_similarity=self.semantic_only_min_similarity,
            use_query_embed=self.use_query_embed,
        )


@dataclass(frozen=True)
class RankedItem:
    """One ranked tool entry (1-based rank)."""

    rowid: int
    cvmfs_id: str
    rank: int
    score: float
    citation_count: int


@dataclass(frozen=True)
class TargetToolDiag:
    """Per-target diagnostic row across Lexical, Semantic, and Hybrid RRF."""

    requested_target: str
    cvmfs_id: str | None
    in_index: bool
    citation_count: int
    version_count: int
    lexical_rank: int | None
    lexical_score: float | None
    lexical_in_pool: bool
    semantic_rank: int | None
    semantic_cosine: float | None
    semantic_in_pool: bool
    base_rrf_rank: int | None
    base_rrf_score: float | None
    adoption_boost: float | None
    hybrid_rank: int | None
    hybrid_score: float | None
    failure_reason: FailureReason
    verbose: ToolVerboseDetail | None = None


@dataclass(frozen=True)
class TopToolDiag:
    """Per-tool diagnostic row for a non-target tool in the resulting top-K."""

    cvmfs_id: str
    citation_count: int
    version_count: int
    lexical_rank: int | None
    lexical_score: float | None
    lexical_in_pool: bool
    semantic_rank: int | None
    semantic_cosine: float | None
    semantic_in_pool: bool
    base_rrf_rank: int | None
    base_rrf_score: float | None
    adoption_boost: float | None
    hybrid_rank: int | None
    hybrid_score: float | None
    verbose: ToolVerboseDetail | None = None


@dataclass(frozen=True)
class ToolVerboseDetail:
    """Extended per-tool diagnostics populated when ``--verbose`` is set."""

    clauses_matched: int
    clauses_total: int
    missed_clauses: tuple[str, ...]
    matched_fields: tuple[str, ...]
    raw_lexical_rank: int | None
    raw_lexical_in_pool: bool
    semantic_gate: Literal["OK", "BELOW_FLOOR", "OUTSIDE_POOL"] | None
    rrf_lex_contribution: float | None
    rrf_sem_contribution: float | None
    citation_boost_part: float | None
    version_boost_part: float | None


@dataclass(frozen=True)
class PoolStats:
    """Candidate-pool sizes and semantic cutoff boundary for one query."""

    lexical_pool_size: int | None
    semantic_pool_size: int | None
    semantic_floor: float | None
    semantic_pool_cutoff: float | None


@dataclass(frozen=True)
class ModeMetrics:
    """IR metrics for a single ranking mode on one query."""

    recall_at_k: float
    hits_at_k: int
    mrr: float
    ndcg_at_k: float


@dataclass(frozen=True)
class QueryBenchmarkResult:
    """Full diagnostic result for a single benchmark query."""

    query: str
    targets: tuple[str, ...]
    min_hits_at_5: int
    clauses: tuple[str, ...]
    top_lexical: tuple[RankedItem, ...]
    top_semantic: tuple[RankedItem, ...]
    top_base_rrf: tuple[RankedItem, ...]
    top_hybrid: tuple[RankedItem, ...]
    target_diags: tuple[TargetToolDiag, ...]
    top_non_target_diags: tuple[TopToolDiag, ...]
    lexical_metrics: ModeMetrics | None
    semantic_metrics: ModeMetrics | None
    base_rrf_metrics: ModeMetrics | None
    hybrid_metrics: ModeMetrics | None
    lexical_ms: float | None
    semantic_ms: float | None
    hybrid_ms: float | None
    pool_stats: PoolStats | None = None


@dataclass(frozen=True)
class SuiteSummary:
    """Mean IR metrics across all queries in a benchmark suite."""

    mean_recall_at_k: float
    mean_mrr: float
    mean_ndcg_at_k: float
    queries_passing: int
    total_queries: int


@dataclass(frozen=True)
class SweepRow:
    """Summary row for one parameter combination during ``--sweep``."""

    rrf_k: int
    citation_beta: float
    lex_weight: float
    sem_weight: float
    candidate_pool: int
    summary: SuiteSummary


DEFAULT_SUITE: tuple[BenchmarkCase, ...] = (
    BenchmarkCase(
        query="align rnaseq reads",
        targets=("star", "salmon", "kallisto", "bowtie2", "hisat2"),
        min_hits_at_5=3,
        notes="BioShell MCP RNA-seq alignment",
    ),
    BenchmarkCase(
        query="transcriptomics",
        targets=("star", "salmon", "kallisto", "bowtie2", "hisat2"),
        min_hits_at_5=3,
    ),
    BenchmarkCase(
        query="variant calling",
        targets=("gatk", "bcftools", "freebayes", "clair3", "deepvariant"),
        min_hits_at_5=3,
    ),
    BenchmarkCase(
        query="Bacterial assembly",
        targets=("flye", "canu", "unicycler", "spades"),
        min_hits_at_5=3,
    ),
    BenchmarkCase(
        query="assemble a bacterial genome",
        targets=("flye", "canu", "unicycler", "spades"),
        min_hits_at_5=3,
    ),
    BenchmarkCase(
        query="make a phylogenetic tree",
        targets=("iqtree", "raxml-ng", "beast2"),
        min_hits_at_5=2,
    ),
    BenchmarkCase(
        query="phylogenetics",
        targets=("iqtree", "raxml-ng", "beast2"),
        min_hits_at_5=2,
    ),
    BenchmarkCase(
        query="what tools are available to cluster and annotate single-cell rnaseq",
        targets=("scanpy", "bioconductor-singler"),
        min_hits_at_5=2,
    ),
    BenchmarkCase(
        query="scrnaseq clustering",
        targets=("scanpy", "bioconductor-singler"),
        min_hits_at_5=2,
    ),
    BenchmarkCase(
        query="scrnaseq annotation",
        targets=("scanpy", "bioconductor-singler"),
        min_hits_at_5=2,
    ),
)


class LoadedCorpus:
    """Preloaded read-only view of ``search_index.db`` backed by production engines."""

    def __init__(
        self,
        db_path: Path,
        *,
        load_vectors: bool = True,
        embed_fn: Callable[[str], list[float]] | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.index = SqliteSearchIndex(self.db_path)
        self.engine = HybridSearchEngine(lexical=self.index, embed_fn=embed_fn)
        self.meta: dict[str, str] = self.index.meta()
        self._embed_fn = embed_fn

        conn = self.index._connect()
        rows = conn.execute(SELECT_ALL_TOOLS_SQL).fetchall()
        self.tools_by_rowid: dict[int, ToolRecord] = {}
        self.hits_by_rowid: dict[int, SearchHit] = {}
        self.rowid_by_cvmfs: dict[str, int] = {}
        for r in rows:
            hit = _row_to_hit(r)
            rec = ToolRecord(
                rowid=hit.rowid,
                cvmfs_id=hit.cvmfs_id,
                biotools_id=hit.biotools_id,
                name=hit.name,
                description=hit.description,
                citation_count=max(0, hit.citation_count),
                version_count=max(0, hit.version_count),
            )
            self.hits_by_rowid[hit.rowid] = hit
            self.tools_by_rowid[rec.rowid] = rec
            self.rowid_by_cvmfs[rec.cvmfs_id.lower()] = rec.rowid

        self._has_vectors = False
        if load_vectors and (embed_fn is not None or embeddings_available()):
            self._has_vectors = self.engine._load_vectors()

    @property
    def has_semantic(self) -> bool:
        """True if vector embeddings and a query embedder are available."""
        return self._has_vectors and (
            self._embed_fn is not None or embeddings_available()
        )

    def close(self) -> None:
        self.engine.close()


def load_spec(path: Path) -> list[BenchmarkCase]:
    """Load benchmark cases from a YAML or JSON file."""
    text = path.read_text(encoding="utf-8")
    raw: Any
    if path.suffix.lower() == ".json":
        raw = json.loads(text)
    else:
        raw = yaml.safe_load(text)

    if not isinstance(raw, dict) or not isinstance(raw.get("queries"), list):
        raise ValueError(f"Spec file {path} must contain a top-level 'queries' list")

    cases: list[BenchmarkCase] = []
    for idx, item in enumerate(raw["queries"]):
        if not isinstance(item, dict):
            raise ValueError(f"Spec entry #{idx} must be a mapping")
        query = str(item.get("query") or "").strip()
        targets_raw = item.get("targets")
        if not query or not isinstance(targets_raw, list) or not targets_raw:
            raise ValueError(
                f"Spec entry #{idx} must define non-empty 'query' and 'targets' list"
            )
        targets = tuple(str(t).strip() for t in targets_raw if str(t).strip())
        if not targets:
            raise ValueError(f"Spec entry #{idx} has no valid target tool IDs")
        min_hits = int(item.get("min_hits_at_5", 1))
        notes = str(item.get("notes") or "")
        cases.append(
            BenchmarkCase(
                query=query,
                targets=targets,
                min_hits_at_5=min_hits,
                notes=notes,
            )
        )
    if not cases:
        raise ValueError(f"Spec file {path} contains no benchmark queries")
    return cases


def _hits_to_ranked(hits: list[SearchHit]) -> list[RankedItem]:
    """Convert production ``SearchHit`` results into 1-based ``RankedItem`` rows."""
    return [
        RankedItem(
            rowid=hit.rowid,
            cvmfs_id=hit.cvmfs_id,
            rank=rank,
            score=hit.score,
            citation_count=hit.citation_count,
        )
        for rank, hit in enumerate(hits, start=1)
    ]


def rank_lexical(
    corpus: LoadedCorpus,
    query: str,
    params: RankParams,
    *,
    apply_popularity: bool = True,
) -> tuple[list[str], list[RankedItem]]:
    """Return ``(clauses, full_ranked_items)`` via production ``SqliteSearchIndex``."""
    clauses = build_fts_clauses(normalise_query(query))
    if not clauses:
        return [], []
    hits = corpus.index.search(
        query,
        limit=None,
        apply_popularity=apply_popularity,
        config=params.to_lexical_config(),
    )
    return clauses, _hits_to_ranked(hits)


def rank_semantic(
    corpus: LoadedCorpus, query: str, params: RankParams
) -> list[RankedItem]:
    """Return full-corpus ``RankedItem`` list via production ``HybridSearchEngine``."""
    if not query.strip() or not corpus.has_semantic:
        return []
    hits = corpus.engine.rank_semantic(
        query,
        limit=None,
        min_similarity=-math.inf,
        use_query_embed=params.use_query_embed,
    )
    return _hits_to_ranked(hits)


def rank_hybrid(
    corpus: LoadedCorpus,
    lexical_ranked: list[RankedItem],
    semantic_ranked: list[RankedItem],
    params: RankParams,
) -> list[RankedItem]:
    """Fuse lexical & semantic ranks via production ``fuse_rrf()``."""
    if not semantic_ranked and not lexical_ranked:
        return []
    lex_hits = [
        replace(corpus.hits_by_rowid[item.rowid], score=item.score)
        for item in lexical_ranked
    ]
    sem_hits = [
        replace(corpus.hits_by_rowid[item.rowid], score=item.score)
        for item in semantic_ranked
    ]
    fused = fuse_rrf(
        lex_hits,
        sem_hits,
        config=params.to_hybrid_config(),
        limit=None,
    )
    return _hits_to_ranked(fused)


def classify_target_miss(
    *,
    in_index: bool,
    lexical_rank: int | None,
    lexical_in_pool: bool,
    semantic_rank: int | None,
    semantic_in_pool: bool,
    hybrid_rank: int | None,
    top_k: int,
    has_semantic: bool,
    has_lexical: bool = True,
) -> FailureReason:
    """Classify why a target tool missed ``top_k`` (or ``PASS`` if it succeeded)."""
    if not in_index:
        return "NOT_IN_INDEX"

    if has_semantic and has_lexical:
        primary_rank = hybrid_rank
    elif has_semantic:
        primary_rank = semantic_rank
    else:
        primary_rank = lexical_rank

    if primary_rank is not None and primary_rank <= top_k:
        return "PASS"

    if has_semantic and has_lexical:
        if not lexical_in_pool and not semantic_in_pool:
            if lexical_rank is None and semantic_rank is None:
                return "LEX_ZERO_MATCH"
            return "BOTH_OUTSIDE_POOL"
        if lexical_rank is None:
            return "LEX_ZERO_MATCH"
        if not lexical_in_pool:
            return "LEX_OUTSIDE_POOL"
        if not semantic_in_pool:
            return "SEM_OUTSIDE_POOL"
        return "OUTRANKED_IN_RRF"

    if has_semantic:
        if not semantic_in_pool:
            return "SEM_OUTSIDE_POOL"
        return "OUTRANKED_IN_RRF"

    if lexical_rank is None:
        return "LEX_ZERO_MATCH"
    if not lexical_in_pool:
        return "LEX_OUTSIDE_POOL"
    return "OUTRANKED_IN_RRF"


def compute_metrics(
    ranked: list[RankedItem], target_ids: set[str], top_k: int
) -> ModeMetrics:
    """Compute Hits@K, Recall@K, MRR, and binary NDCG@K."""
    if not target_ids:
        return ModeMetrics(recall_at_k=0.0, hits_at_k=0, mrr=0.0, ndcg_at_k=0.0)

    top_slice = ranked[:top_k]
    hits_at_k = sum(1 for item in top_slice if item.cvmfs_id in target_ids)
    recall_at_k = hits_at_k / len(target_ids)

    first_rank: int | None = None
    for item in ranked:
        if item.cvmfs_id in target_ids:
            first_rank = item.rank
            break
    mrr = 1.0 / first_rank if first_rank is not None else 0.0

    dcg = sum(
        1.0 / math.log2(item.rank + 1)
        for item in top_slice
        if item.cvmfs_id in target_ids
    )
    ideal_count = min(top_k, len(target_ids))
    idcg = sum(1.0 / math.log2(i + 1) for i in range(1, ideal_count + 1))
    ndcg_at_k = dcg / idcg if idcg > 0.0 else 0.0

    return ModeMetrics(
        recall_at_k=recall_at_k,
        hits_at_k=hits_at_k,
        mrr=mrr,
        ndcg_at_k=ndcg_at_k,
    )


def _resolve_target(corpus: LoadedCorpus, target: str) -> ToolRecord | None:
    rid = corpus.rowid_by_cvmfs.get(target.strip().lower())
    if rid is not None:
        return corpus.tools_by_rowid[rid]
    hit = corpus.index.lookup_tool(target)
    if hit is not None:
        return corpus.tools_by_rowid.get(hit.rowid)
    return None


def _inspect_fts_match(
    corpus: LoadedCorpus, rowid: int, clauses: list[str]
) -> tuple[int, tuple[str, ...], tuple[str, ...]]:
    """Return ``(matched_count, missed_clauses, matched_fields)`` for one tool."""
    if not clauses:
        return 0, (), ()
    conn = corpus.index._connect()
    matched_count = 0
    missed: list[str] = []
    for cl in clauses:
        row = conn.execute(
            "SELECT 1 FROM tools_fts WHERE rowid = ? AND tools_fts MATCH ?",
            (rowid, cl),
        ).fetchone()
        if row is not None:
            matched_count += 1
        else:
            missed.append(cl)
    matched_fields: list[str] = []
    if matched_count > 0:
        combined = " OR ".join(clauses)
        for col, _ in _FTS_FIELDS:
            row = conn.execute(
                "SELECT 1 FROM tools_fts WHERE rowid = ? AND tools_fts MATCH ?",
                (rowid, f"{col} : ({combined})"),
            ).fetchone()
            if row is not None:
                matched_fields.append(col)
    return matched_count, tuple(missed), tuple(matched_fields)


def evaluate_query(
    corpus: LoadedCorpus,
    case: BenchmarkCase,
    params: RankParams,
    *,
    top_k: int = 5,
    include_lexical: bool = True,
    include_semantic: bool = True,
    verbose: bool = False,
) -> QueryBenchmarkResult:
    """Evaluate a single ``BenchmarkCase`` across Lexical, Semantic, and Hybrid."""
    clauses: list[str] = []
    lexical_ranked: list[RankedItem] = []
    lexical_ms: float | None = None
    if include_lexical:
        t0 = time.perf_counter()
        clauses, lexical_ranked = rank_lexical(corpus, case.query, params)
        lexical_ms = (time.perf_counter() - t0) * 1000.0

    run_semantic = include_semantic and corpus.has_semantic
    run_hybrid = include_lexical and run_semantic
    hybrid_lexical_ranked: list[RankedItem] = []
    semantic_ranked: list[RankedItem] = []
    base_rrf_ranked: list[RankedItem] = []
    hybrid_ranked: list[RankedItem] = []
    semantic_ms: float | None = None
    hybrid_ms: float | None = None
    hybrid_cfg = params.to_hybrid_config()

    if run_semantic:
        t1 = time.perf_counter()
        semantic_ranked = rank_semantic(corpus, case.query, params)
        semantic_ms = (time.perf_counter() - t1) * 1000.0

    if run_hybrid:
        _, hybrid_lexical_ranked = rank_lexical(
            corpus, case.query, params, apply_popularity=False
        )
        t2 = time.perf_counter()
        hybrid_ranked = rank_hybrid(
            corpus, hybrid_lexical_ranked, semantic_ranked, params
        )
        hybrid_ms = (time.perf_counter() - t2) * 1000.0
        base_params = replace(params, citation_beta=0.0, version_gamma=0.0)
        base_rrf_ranked = rank_hybrid(
            corpus, hybrid_lexical_ranked, semantic_ranked, base_params
        )

    lex_map = {item.cvmfs_id: item for item in lexical_ranked}
    raw_lex_map = (
        {item.cvmfs_id: item for item in hybrid_lexical_ranked} if run_hybrid else {}
    )
    sem_map = {item.cvmfs_id: item for item in semantic_ranked}
    base_rrf_map = {item.cvmfs_id: item for item in base_rrf_ranked}
    hyb_map = {item.cvmfs_id: item for item in hybrid_ranked}

    resolved_targets: set[str] = set()
    diags: list[TargetToolDiag] = []
    sem_floor = (
        params.min_similarity
        if lexical_ranked
        else max(params.min_similarity, params.semantic_only_min_similarity)
    )

    pool_stats: PoolStats | None = None
    if verbose:
        lex_source = hybrid_lexical_ranked if run_hybrid else lexical_ranked
        lexical_pool_size = (
            min(len(lex_source), params.candidate_pool) if include_lexical else None
        )
        if run_semantic:
            sem_pool = [item for item in semantic_ranked if item.score >= sem_floor][
                : params.candidate_pool
            ]
            semantic_pool_size: int | None = len(sem_pool)
            semantic_floor_val: float | None = sem_floor
            semantic_pool_cutoff: float | None = (
                sem_pool[-1].score if sem_pool else None
            )
        else:
            semantic_pool_size = None
            semantic_floor_val = None
            semantic_pool_cutoff = None
        pool_stats = PoolStats(
            lexical_pool_size=lexical_pool_size,
            semantic_pool_size=semantic_pool_size,
            semantic_floor=semantic_floor_val,
            semantic_pool_cutoff=semantic_pool_cutoff,
        )

    def _tool_metrics(rec: ToolRecord) -> dict[str, Any]:
        lex_item = lex_map.get(rec.cvmfs_id)
        sem_item = sem_map.get(rec.cvmfs_id)
        base_item = base_rrf_map.get(rec.cvmfs_id)
        hyb_item = hyb_map.get(rec.cvmfs_id)
        lex_rank = lex_item.rank if lex_item is not None else None
        sem_rank = sem_item.rank if sem_item is not None else None
        sem_in_pool = (
            sem_item is not None
            and sem_item.score >= sem_floor
            and sem_item.rank <= params.candidate_pool
        )
        verbose_detail: ToolVerboseDetail | None = None
        if verbose:
            if include_lexical:
                clauses_matched, missed_clauses, matched_fields = _inspect_fts_match(
                    corpus, rec.rowid, clauses
                )
                clauses_total = len(clauses)
            else:
                clauses_matched, missed_clauses, matched_fields = 0, (), ()
                clauses_total = 0

            raw_lex_item = raw_lex_map.get(rec.cvmfs_id) if run_hybrid else None
            raw_lexical_rank = raw_lex_item.rank if raw_lex_item is not None else None
            raw_lexical_in_pool = (
                raw_lexical_rank is not None
                and raw_lexical_rank <= params.candidate_pool
            )
            if run_semantic:
                if sem_in_pool:
                    semantic_gate: (
                        Literal["OK", "BELOW_FLOOR", "OUTSIDE_POOL"] | None
                    ) = "OK"
                elif sem_item is None or sem_item.score < sem_floor:
                    semantic_gate = "BELOW_FLOOR"
                else:
                    semantic_gate = "OUTSIDE_POOL"
            else:
                semantic_gate = None

            if run_hybrid and base_item is not None:
                rrf_lex_contribution: float | None = (
                    params.lex_weight / (params.rrf_k + raw_lexical_rank)
                    if raw_lexical_in_pool and raw_lexical_rank is not None
                    else 0.0
                )
                rrf_sem_contribution: float | None = (
                    params.sem_weight / (params.rrf_k + sem_rank)
                    if sem_in_pool and sem_rank is not None
                    else 0.0
                )
            else:
                rrf_lex_contribution = None
                rrf_sem_contribution = None

            if run_hybrid:
                citation_boost_part: float | None = params.citation_beta * math.log10(
                    1 + max(0, rec.citation_count)
                )
                version_boost_part: float | None = params.version_gamma * math.log10(
                    1 + max(0, rec.version_count)
                )
            else:
                citation_boost_part = None
                version_boost_part = None

            verbose_detail = ToolVerboseDetail(
                clauses_matched=clauses_matched,
                clauses_total=clauses_total,
                missed_clauses=missed_clauses,
                matched_fields=matched_fields,
                raw_lexical_rank=raw_lexical_rank,
                raw_lexical_in_pool=raw_lexical_in_pool,
                semantic_gate=semantic_gate,
                rrf_lex_contribution=rrf_lex_contribution,
                rrf_sem_contribution=rrf_sem_contribution,
                citation_boost_part=citation_boost_part,
                version_boost_part=version_boost_part,
            )
        return {
            "citation_count": rec.citation_count,
            "version_count": rec.version_count,
            "lexical_rank": lex_rank,
            "lexical_score": lex_item.score if lex_item is not None else None,
            "lexical_in_pool": lex_rank is not None
            and lex_rank <= params.candidate_pool,
            "semantic_rank": sem_rank,
            "semantic_cosine": sem_item.score if sem_item is not None else None,
            "semantic_in_pool": sem_in_pool,
            "base_rrf_rank": base_item.rank if base_item is not None else None,
            "base_rrf_score": base_item.score if base_item is not None else None,
            "adoption_boost": (
                compute_adoption_boost(
                    rec.citation_count, rec.version_count, hybrid_cfg
                )
                if run_hybrid
                else None
            ),
            "hybrid_rank": hyb_item.rank if hyb_item is not None else None,
            "hybrid_score": hyb_item.score if hyb_item is not None else None,
            "verbose": verbose_detail,
        }

    for req_target in case.targets:
        rec = _resolve_target(corpus, req_target)
        if rec is None:
            diags.append(
                TargetToolDiag(
                    requested_target=req_target,
                    cvmfs_id=None,
                    in_index=False,
                    citation_count=0,
                    version_count=0,
                    lexical_rank=None,
                    lexical_score=None,
                    lexical_in_pool=False,
                    semantic_rank=None,
                    semantic_cosine=None,
                    semantic_in_pool=False,
                    base_rrf_rank=None,
                    base_rrf_score=None,
                    adoption_boost=None,
                    hybrid_rank=None,
                    hybrid_score=None,
                    failure_reason="NOT_IN_INDEX",
                )
            )
            continue

        resolved_targets.add(rec.cvmfs_id)
        metrics = _tool_metrics(rec)
        reason = classify_target_miss(
            in_index=True,
            lexical_rank=metrics["lexical_rank"],
            lexical_in_pool=metrics["lexical_in_pool"],
            semantic_rank=metrics["semantic_rank"],
            semantic_in_pool=metrics["semantic_in_pool"],
            hybrid_rank=metrics["hybrid_rank"],
            top_k=top_k,
            has_semantic=run_semantic,
            has_lexical=include_lexical,
        )
        diags.append(
            TargetToolDiag(
                requested_target=req_target,
                cvmfs_id=rec.cvmfs_id,
                in_index=True,
                failure_reason=reason,
                **metrics,
            )
        )

    if run_hybrid:
        primary_top = hybrid_ranked[:top_k]
    elif run_semantic:
        primary_top = semantic_ranked[:top_k]
    else:
        primary_top = lexical_ranked[:top_k]

    non_target_diags = [
        TopToolDiag(
            cvmfs_id=rec.cvmfs_id,
            **_tool_metrics(rec),
        )
        for item in primary_top
        if item.cvmfs_id not in resolved_targets
        and (rec := corpus.tools_by_rowid.get(item.rowid)) is not None
    ]

    lex_metrics = (
        compute_metrics(lexical_ranked, resolved_targets, top_k)
        if include_lexical
        else None
    )
    sem_metrics = (
        compute_metrics(semantic_ranked, resolved_targets, top_k)
        if run_semantic
        else None
    )
    base_rrf_metrics = (
        compute_metrics(base_rrf_ranked, resolved_targets, top_k)
        if run_hybrid
        else None
    )
    hyb_metrics = (
        compute_metrics(hybrid_ranked, resolved_targets, top_k) if run_hybrid else None
    )

    return QueryBenchmarkResult(
        query=case.query,
        targets=case.targets,
        min_hits_at_5=case.min_hits_at_5,
        clauses=tuple(clauses),
        top_lexical=tuple(lexical_ranked[:top_k]),
        top_semantic=tuple(semantic_ranked[:top_k]),
        top_base_rrf=tuple(base_rrf_ranked[:top_k]),
        top_hybrid=tuple(hybrid_ranked[:top_k]),
        target_diags=tuple(diags),
        top_non_target_diags=tuple(non_target_diags),
        lexical_metrics=lex_metrics,
        semantic_metrics=sem_metrics,
        base_rrf_metrics=base_rrf_metrics,
        hybrid_metrics=hyb_metrics,
        lexical_ms=lexical_ms,
        semantic_ms=semantic_ms,
        hybrid_ms=hybrid_ms,
        pool_stats=pool_stats,
    )


def summarize_suite(
    results: list[QueryBenchmarkResult],
    mode: Literal["lexical", "semantic", "base_rrf", "hybrid"],
) -> SuiteSummary | None:
    """Aggregate mean IR metrics across a suite for one ranking mode."""
    metrics_list: list[tuple[ModeMetrics, int]] = []
    for res in results:
        if mode == "lexical":
            m: ModeMetrics | None = res.lexical_metrics
        elif mode == "semantic":
            m = res.semantic_metrics
        elif mode == "base_rrf":
            m = res.base_rrf_metrics
        else:
            m = res.hybrid_metrics
        if m is None:
            return None
        metrics_list.append((m, res.min_hits_at_5))

    if not metrics_list:
        return SuiteSummary(0.0, 0.0, 0.0, 0, 0)

    n = len(metrics_list)
    return SuiteSummary(
        mean_recall_at_k=sum(m.recall_at_k for m, _ in metrics_list) / n,
        mean_mrr=sum(m.mrr for m, _ in metrics_list) / n,
        mean_ndcg_at_k=sum(m.ndcg_at_k for m, _ in metrics_list) / n,
        queries_passing=sum(1 for m, req in metrics_list if m.hits_at_k >= req),
        total_queries=n,
    )


def run_sweep(
    corpus: LoadedCorpus,
    cases: list[BenchmarkCase],
    base_params: RankParams,
    *,
    top_k: int = 5,
    rrf_ks: tuple[int, ...] = (10, 25, 60),
    citation_betas: tuple[float, ...] = (0.0, 0.05, 0.15, 0.25, 0.40),
    weight_pairs: tuple[tuple[float, float], ...] = (
        (1.0, 1.0),
        (1.5, 1.0),
        (1.0, 1.5),
        (0.5, 1.0),
    ),
    candidate_pools: tuple[int, ...] = (50, 100, 250),
) -> list[SweepRow]:
    """Precompute lexical & semantic lists once, then sweep Hybrid RRF grids in memory."""
    if not corpus.has_semantic:
        raise RuntimeError(
            "Parameter sweep requires semantic embeddings (shelley[embeddings] + vectors)."
        )

    precomputed: list[
        tuple[BenchmarkCase, set[str], list[RankedItem], list[RankedItem]]
    ] = []
    for case in cases:
        _, lex_ranked = rank_lexical(
            corpus, case.query, base_params, apply_popularity=False
        )
        sem_ranked = rank_semantic(corpus, case.query, base_params)
        resolved = {
            rec.cvmfs_id
            for t in case.targets
            if (rec := _resolve_target(corpus, t)) is not None
        }
        precomputed.append((case, resolved, lex_ranked, sem_ranked))

    rows: list[SweepRow] = []
    for rrf_k in rrf_ks:
        for beta in citation_betas:
            for lex_w, sem_w in weight_pairs:
                for pool in candidate_pools:
                    p = RankParams(
                        bm25_weights=base_params.bm25_weights,
                        coverage_exp=base_params.coverage_exp,
                        lex_citation_weight=base_params.lex_citation_weight,
                        lex_version_weight=base_params.lex_version_weight,
                        rrf_k=rrf_k,
                        citation_beta=beta,
                        version_gamma=base_params.version_gamma,
                        lex_weight=lex_w,
                        sem_weight=sem_w,
                        candidate_pool=pool,
                        min_similarity=base_params.min_similarity,
                        semantic_only_min_similarity=(
                            base_params.semantic_only_min_similarity
                        ),
                        use_query_embed=base_params.use_query_embed,
                    )
                    recall_sum = 0.0
                    mrr_sum = 0.0
                    ndcg_sum = 0.0
                    passing = 0
                    for case, resolved, lex_ranked, sem_ranked in precomputed:
                        hyb_ranked = rank_hybrid(corpus, lex_ranked, sem_ranked, p)
                        m = compute_metrics(hyb_ranked, resolved, top_k)
                        recall_sum += m.recall_at_k
                        mrr_sum += m.mrr
                        ndcg_sum += m.ndcg_at_k
                        if m.hits_at_k >= case.min_hits_at_5:
                            passing += 1
                    n = len(precomputed) or 1
                    rows.append(
                        SweepRow(
                            rrf_k=rrf_k,
                            citation_beta=beta,
                            lex_weight=lex_w,
                            sem_weight=sem_w,
                            candidate_pool=pool,
                            summary=SuiteSummary(
                                mean_recall_at_k=recall_sum / n,
                                mean_mrr=mrr_sum / n,
                                mean_ndcg_at_k=ndcg_sum / n,
                                queries_passing=passing,
                                total_queries=len(precomputed),
                            ),
                        )
                    )

    rows.sort(
        key=lambda r: (
            -r.summary.queries_passing,
            -round(r.summary.mean_recall_at_k, 6),
            -round(r.summary.mean_mrr, 6),
            -round(r.summary.mean_ndcg_at_k, 6),
            r.rrf_k,
            r.citation_beta,
        )
    )
    return rows


def _fmt_item(
    item: RankedItem | None,
    targets: set[str],
    *,
    styled: bool = True,
    bold_target: bool = False,
) -> str:
    if item is None:
        return "—"
    label = f"{item.cvmfs_id} ({item.score:.3f})"
    if item.cvmfs_id in targets:
        if styled:
            return f"[green]{label}[/green]"
        if bold_target:
            return f"**{label}**"
    return label


def _fmt_rank(rank: int | None, in_pool: bool) -> str:
    if rank is None:
        return "—"
    mark = STATUS["success"][0] if in_pool else STATUS["error"][0]
    return f"#{rank} {mark}"


def _fmt_adoption(
    boost: float | None,
    base_rank: int | None,
    hybrid_rank: int | None,
    *,
    styled: bool = True,
) -> str:
    if boost is None:
        return "—"
    mult = f"{boost:.2f}×"
    if base_rank is None or hybrid_rank is None:
        return mult
    delta = base_rank - hybrid_rank
    if not styled:
        if delta > 0:
            return f"{mult} {MORE_ABOVE}{delta}"
        if delta < 0:
            return f"{mult} {MORE_BELOW}{-delta}"
        return f"{mult} ="
    if delta > 0:
        return f"{mult} [green]{MORE_ABOVE}{delta}[/green]"
    if delta < 0:
        return f"{mult} [red]{MORE_BELOW}{-delta}[/red]"
    return f"{mult} [dim]=[/dim]"


def _fmt_target_tool(diag: TargetToolDiag) -> str:
    if diag.cvmfs_id is None:
        return diag.requested_target
    if diag.cvmfs_id.lower() != diag.requested_target.strip().lower():
        return f"{diag.requested_target} ({diag.cvmfs_id})"
    return diag.cvmfs_id


def _fmt_param_val(val: Any) -> str:
    if isinstance(val, tuple):
        return ",".join(str(x) for x in val)
    return str(val)


def _fmt_active_params(params: RankParams) -> list[tuple[str, str, str, bool]]:
    """Return ``(field_name, value_str, default_str, is_override)`` rows."""
    defaults = RankParams()
    rows: list[tuple[str, str, str, bool]] = []
    for f in fields(RankParams):
        val = getattr(params, f.name)
        dflt = getattr(defaults, f.name)
        rows.append((f.name, _fmt_param_val(val), _fmt_param_val(dflt), val != dflt))
    return rows


def _fmt_pool_line(stats: PoolStats, candidate_pool: int | None) -> str:
    """Format candidate-pool sizes and semantic cutoff boundary as one line."""
    parts: list[str] = []
    cap = f"/{candidate_pool}" if candidate_pool is not None else ""
    if stats.lexical_pool_size is not None:
        parts.append(f"lex {stats.lexical_pool_size}{cap}")
    if stats.semantic_pool_size is not None:
        sem_desc = f"sem {stats.semantic_pool_size}{cap}"
        bounds: list[str] = []
        if stats.semantic_floor is not None:
            bounds.append(f"floor {stats.semantic_floor:.2f}")
        if stats.semantic_pool_cutoff is not None:
            bounds.append(f"cutoff {stats.semantic_pool_cutoff:.3f}")
        if bounds:
            sem_desc += f" ({', '.join(bounds)})"
        parts.append(sem_desc)
    return " | ".join(parts)


_VERBOSE_RIGHT_ALIGNED: frozenset[str] = frozenset(
    {"Coverage", "Lexical Only Rank", "RRF (lex+sem)", "Adopt (1+c+v)"}
)


def _verbose_headers(*, has_lex: bool, has_sem: bool, has_hyb: bool) -> list[str]:
    headers = ["Role", "Tool"]
    if has_lex:
        headers.extend(["Coverage", "Missed", "Matched Fields"])
    if has_hyb:
        headers.append("Lexical Only Rank")
    if has_sem:
        headers.append("SemGate")
    if has_hyb:
        headers.extend(["RRF (lex+sem)", "Adopt (1+c+v)"])
    return headers


def _fmt_verbose_row(
    role: str,
    cvmfs_id: str,
    v: ToolVerboseDetail,
    *,
    has_lex: bool,
    has_sem: bool,
    has_hyb: bool,
) -> list[str]:
    cells = [role, cvmfs_id]
    if has_lex:
        cells.extend(
            [
                f"{v.clauses_matched}/{v.clauses_total}"
                if v.clauses_total > 0
                else "—",
                ", ".join(v.missed_clauses) if v.missed_clauses else "—",
                ", ".join(_FTS_FIELD_LABELS.get(f, f) for f in v.matched_fields)
                if v.matched_fields
                else "—",
            ]
        )
    if has_hyb:
        cells.append(_fmt_rank(v.raw_lexical_rank, v.raw_lexical_in_pool))
    if has_sem:
        cells.append(v.semantic_gate or "—")
    if has_hyb:
        cells.extend(
            [
                f"{v.rrf_lex_contribution:.4f}+{v.rrf_sem_contribution:.4f}"
                if v.rrf_lex_contribution is not None
                and v.rrf_sem_contribution is not None
                else "—",
                f"1+{v.citation_boost_part:.2f}c+{v.version_boost_part:.2f}v"
                if v.citation_boost_part is not None
                and v.version_boost_part is not None
                else "—",
            ]
        )
    return cells


def _collect_verbose_entries(
    res: QueryBenchmarkResult, top_k: int
) -> list[tuple[str, str, ToolVerboseDetail]]:
    entries: list[tuple[str, str, ToolVerboseDetail]] = []
    for d in res.target_diags:
        if d.verbose is not None and d.cvmfs_id is not None:
            role = "target" if d.failure_reason == "PASS" else "target (MISS)"
            entries.append((role, d.cvmfs_id, d.verbose))
    for nt in res.top_non_target_diags:
        if nt.verbose is not None:
            entries.append((f"top-{top_k}", nt.cvmfs_id, nt.verbose))
    return entries


def _add_diag_metric_columns(
    table: Table, *, has_lex: bool, has_sem: bool, has_hyb: bool
) -> None:
    """Append shared diagnostic metric columns (Cites..RRFSc) to a Rich table."""
    table.add_column("Cites", justify="right", no_wrap=True)
    table.add_column("Vers", justify="right", no_wrap=True)
    if has_lex:
        table.add_column("Lex", justify="right", no_wrap=True)
        table.add_column("LexSc", justify="right", no_wrap=True)
    if has_sem:
        table.add_column("Sem", justify="right", no_wrap=True)
        table.add_column("Cos", justify="right", no_wrap=True)
    if has_hyb:
        table.add_column("Adopt", justify="right", no_wrap=True)
        table.add_column("RRF", justify="right", no_wrap=True)
        table.add_column("RRFSc", justify="right", no_wrap=True)


def _diag_metric_headers(*, has_lex: bool, has_sem: bool, has_hyb: bool) -> list[str]:
    headers = ["Cites", "Vers"]
    if has_lex:
        headers.extend(["Lex", "LexSc"])
    if has_sem:
        headers.extend(["Sem", "Cos"])
    if has_hyb:
        headers.extend(["Adopt", "RRF", "RRFSc"])
    return headers


def _diag_metric_cells(
    diag: TargetToolDiag | TopToolDiag,
    *,
    in_index: bool,
    has_lex: bool,
    has_sem: bool,
    has_hyb: bool,
    styled: bool = True,
) -> list[str]:
    """Format shared diagnostic metric cells for a target or top non-target row."""
    cells = [
        str(diag.citation_count) if in_index else "—",
        str(diag.version_count) if in_index else "—",
    ]
    if has_lex:
        cells.extend(
            [
                _fmt_rank(diag.lexical_rank, diag.lexical_in_pool),
                f"{diag.lexical_score:.3f}" if diag.lexical_score is not None else "—",
            ]
        )
    if has_sem:
        cells.extend(
            [
                _fmt_rank(diag.semantic_rank, diag.semantic_in_pool),
                f"{diag.semantic_cosine:.3f}"
                if diag.semantic_cosine is not None
                else "—",
            ]
        )
    if has_hyb:
        cells.extend(
            [
                _fmt_adoption(
                    diag.adoption_boost,
                    diag.base_rrf_rank,
                    diag.hybrid_rank,
                    styled=styled,
                ),
                f"#{diag.hybrid_rank}" if diag.hybrid_rank is not None else "—",
                f"{diag.hybrid_score:.4f}" if diag.hybrid_score is not None else "—",
            ]
        )
    return cells


_MODE_LABELS: dict[Literal["lexical", "semantic", "base_rrf", "hybrid"], str] = {
    "lexical": "lexical",
    "semantic": "semantic",
    "base_rrf": "hybrid (no boost)",
    "hybrid": "hybrid (+adopt)",
}
_SUMMARY_MODES: tuple[Literal["lexical", "semantic", "base_rrf", "hybrid"], ...] = (
    "lexical",
    "semantic",
    "base_rrf",
    "hybrid",
)


def render_report(
    results: list[QueryBenchmarkResult],
    top_k: int,
    *,
    params: RankParams | None = None,
    verbose: bool = False,
    console: Console | None = None,
) -> None:
    """Render side-by-side Top-K tables, target diagnostics, and suite summary."""
    out = console if console is not None else Console()

    if verbose and params is not None:
        param_table = Table(box=ROUNDED, title="Active Parameters")
        param_table.add_column("Parameter", no_wrap=True)
        param_table.add_column("Value")
        param_table.add_column("Default")
        for name, val_str, dflt_str, is_override in _fmt_active_params(params):
            val_cell = f"[yellow]{val_str} *[/yellow]" if is_override else val_str
            param_table.add_row(name, val_cell, dflt_str)
        out.print(param_table)

    for res in results:
        resolved_set = {d.cvmfs_id for d in res.target_diags if d.cvmfs_id is not None}
        has_lex = res.lexical_metrics is not None
        has_sem = res.semantic_metrics is not None
        has_hyb = res.hybrid_metrics is not None

        timing_parts: list[str] = []
        if res.lexical_ms is not None:
            timing_parts.append(f"lex {res.lexical_ms:.1f}ms")
        if res.semantic_ms is not None:
            timing_parts.append(f"sem {res.semantic_ms:.1f}ms")
        if res.hybrid_ms is not None:
            timing_parts.append(f"rrf {res.hybrid_ms:.1f}ms")
        timing = " | ".join(timing_parts)
        out.print(Rule(f"[bold]{res.query}[/bold]  ({timing})"))
        if has_lex:
            out.print(f"[dim]FTS5 clauses: {', '.join(res.clauses) or '(none)'}[/dim]")
        if verbose and res.pool_stats is not None:
            pool_text = _fmt_pool_line(
                res.pool_stats, params.candidate_pool if params is not None else None
            )
            if pool_text:
                out.print(f"[dim]Pools: {pool_text}[/dim]")

        top_table = Table(box=ROUNDED, title=f"Top-{top_k} Comparison")
        top_table.add_column("Rank", justify="right", no_wrap=True)
        if has_lex:
            top_table.add_column("Lexical (score)")
        if has_sem:
            top_table.add_column("Semantic (cos)")
        if has_hyb:
            top_table.add_column("Hybrid RRF (no adopt)")
            top_table.add_column("Hybrid RRF (+adopt)")

        for i in range(top_k):
            top_cells = [f"#{i + 1}"]
            if has_lex:
                lex_i = res.top_lexical[i] if i < len(res.top_lexical) else None
                top_cells.append(_fmt_item(lex_i, resolved_set))
            if has_sem:
                sem_i = res.top_semantic[i] if i < len(res.top_semantic) else None
                top_cells.append(_fmt_item(sem_i, resolved_set))
            if has_hyb:
                base_i = res.top_base_rrf[i] if i < len(res.top_base_rrf) else None
                top_cells.append(_fmt_item(base_i, resolved_set))
                hyb_i = res.top_hybrid[i] if i < len(res.top_hybrid) else None
                top_cells.append(_fmt_item(hyb_i, resolved_set))
            top_table.add_row(*top_cells)
        out.print(top_table)

        diag_caption = (
            f"Adopt: adoption boost multiplier (×) and rank shift vs unboosted RRF "
            f"({MORE_ABOVE} up, {MORE_BELOW} down, = same); RRF/RRFSc include adoption boost"
            if has_hyb
            else None
        )
        diag_table = Table(
            box=ROUNDED, title="Target Tool Diagnostics", caption=diag_caption
        )
        diag_table.add_column("Tool")
        _add_diag_metric_columns(
            diag_table, has_lex=has_lex, has_sem=has_sem, has_hyb=has_hyb
        )
        diag_table.add_column("Diagnosis")

        for d in res.target_diags:
            reason_style = "green" if d.failure_reason == "PASS" else "yellow"
            row_cells = [
                _fmt_target_tool(d),
                *_diag_metric_cells(
                    d,
                    in_index=d.in_index,
                    has_lex=has_lex,
                    has_sem=has_sem,
                    has_hyb=has_hyb,
                ),
                f"[{reason_style}]{d.failure_reason}[/{reason_style}]",
            ]
            diag_table.add_row(*row_cells)
        out.print(diag_table)

        if res.top_non_target_diags:
            non_target_table = Table(
                box=ROUNDED, title=f"Top-{top_k} Non-Target Diagnostics"
            )
            non_target_table.add_column("Tool")
            _add_diag_metric_columns(
                non_target_table, has_lex=has_lex, has_sem=has_sem, has_hyb=has_hyb
            )
            for nt in res.top_non_target_diags:
                non_target_table.add_row(
                    nt.cvmfs_id,
                    *_diag_metric_cells(
                        nt,
                        in_index=True,
                        has_lex=has_lex,
                        has_sem=has_sem,
                        has_hyb=has_hyb,
                    ),
                )
            out.print(non_target_table)

        if verbose:
            verbose_entries = _collect_verbose_entries(res, top_k)
            if verbose_entries:
                v_table = Table(box=ROUNDED, title="Verbose Breakdown")
                for col_name in _verbose_headers(
                    has_lex=has_lex, has_sem=has_sem, has_hyb=has_hyb
                ):
                    justify: Literal["left", "right"] = (
                        "right" if col_name in _VERBOSE_RIGHT_ALIGNED else "left"
                    )
                    v_table.add_column(col_name, justify=justify)
                for role, cvmfs_id, detail in verbose_entries:
                    v_table.add_row(
                        *_fmt_verbose_row(
                            role,
                            cvmfs_id,
                            detail,
                            has_lex=has_lex,
                            has_sem=has_sem,
                            has_hyb=has_hyb,
                        )
                    )
                out.print(v_table)

    summary_table = Table(box=ROUNDED, title=f"Suite Summary (K={top_k})")
    summary_table.add_column("Mode", no_wrap=True)
    summary_table.add_column(f"Mean Recall@{top_k}", justify="right")
    summary_table.add_column("Mean MRR", justify="right")
    summary_table.add_column(f"Mean NDCG@{top_k}", justify="right")
    summary_table.add_column("Passing Queries", justify="right")

    for mode_name in _SUMMARY_MODES:
        s = summarize_suite(results, mode_name)
        if s is None:
            continue
        summary_table.add_row(
            _MODE_LABELS[mode_name],
            f"{s.mean_recall_at_k:.3f}",
            f"{s.mean_mrr:.3f}",
            f"{s.mean_ndcg_at_k:.3f}",
            f"{s.queries_passing}/{s.total_queries}",
        )
    out.print(summary_table)


def _md_escape(text: str) -> str:
    return " ".join(text.splitlines()).replace("|", "\\|")


def _md_table(
    headers: list[str], rows: list[list[str]], alignments: list[str] | None = None
) -> str:
    aligns = alignments if alignments is not None else ["left"] * len(headers)
    sep_map = {"left": "---", "right": "---:", "center": ":---:"}
    lines = [
        "| " + " | ".join(_md_escape(h) for h in headers) + " |",
        "| " + " | ".join(sep_map.get(a, "---") for a in aligns) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(_md_escape(cell) for cell in row) + " |")
    return "\n".join(lines)


def render_markdown_report(
    results: list[QueryBenchmarkResult],
    top_k: int,
    *,
    params: RankParams | None = None,
    verbose: bool = False,
    db_path: Path | None = None,
) -> str:
    """Render benchmark results as GitHub-Flavored Markdown."""
    lines: list[str] = ["# Search Benchmark Report"]
    if db_path is not None:
        lines.extend(["", f"Index: `{db_path}`"])

    if verbose and params is not None:
        param_rows = [
            [
                f"`{name}`",
                f"`{val_str}` (override)" if is_override else f"`{val_str}`",
                f"`{dflt_str}`",
            ]
            for name, val_str, dflt_str, is_override in _fmt_active_params(params)
        ]
        lines.extend(
            [
                "",
                "## Active Parameters",
                "",
                _md_table(["Parameter", "Value", "Default"], param_rows),
            ]
        )

    summary_rows: list[list[str]] = []
    for mode_name in _SUMMARY_MODES:
        s = summarize_suite(results, mode_name)
        if s is None:
            continue
        summary_rows.append(
            [
                _MODE_LABELS[mode_name],
                f"{s.mean_recall_at_k:.3f}",
                f"{s.mean_mrr:.3f}",
                f"{s.mean_ndcg_at_k:.3f}",
                f"{s.queries_passing}/{s.total_queries}",
            ]
        )
    lines.extend(
        [
            "",
            f"## Suite Summary (K={top_k})",
            "",
            _md_table(
                [
                    "Mode",
                    f"Mean Recall@{top_k}",
                    "Mean MRR",
                    f"Mean NDCG@{top_k}",
                    "Passing Queries",
                ],
                summary_rows,
                ["left", "right", "right", "right", "right"],
            ),
        ]
    )

    for res in results:
        resolved_set = {d.cvmfs_id for d in res.target_diags if d.cvmfs_id is not None}
        has_lex = res.lexical_metrics is not None
        has_sem = res.semantic_metrics is not None
        has_hyb = res.hybrid_metrics is not None

        timing_parts: list[str] = []
        if res.lexical_ms is not None:
            timing_parts.append(f"lex {res.lexical_ms:.1f}ms")
        if res.semantic_ms is not None:
            timing_parts.append(f"sem {res.semantic_ms:.1f}ms")
        if res.hybrid_ms is not None:
            timing_parts.append(f"rrf {res.hybrid_ms:.1f}ms")
        timing = f" ({' | '.join(timing_parts)})" if timing_parts else ""
        lines.extend(["", f"## {res.query}{timing}"])
        if has_lex:
            lines.extend(
                ["", f"- FTS5 clauses: `{', '.join(res.clauses) or '(none)'}`"]
            )
        if verbose and res.pool_stats is not None:
            pool_text = _fmt_pool_line(
                res.pool_stats, params.candidate_pool if params is not None else None
            )
            if pool_text:
                lines.append(f"- Pools: {pool_text}")

        top_headers = ["Rank"]
        if has_lex:
            top_headers.append("Lexical (score)")
        if has_sem:
            top_headers.append("Semantic (cos)")
        if has_hyb:
            top_headers.extend(["Hybrid RRF (no adopt)", "Hybrid RRF (+adopt)"])
        top_rows: list[list[str]] = []
        for i in range(top_k):
            row = [f"#{i + 1}"]
            if has_lex:
                lex_i = res.top_lexical[i] if i < len(res.top_lexical) else None
                row.append(
                    _fmt_item(lex_i, resolved_set, styled=False, bold_target=True)
                )
            if has_sem:
                sem_i = res.top_semantic[i] if i < len(res.top_semantic) else None
                row.append(
                    _fmt_item(sem_i, resolved_set, styled=False, bold_target=True)
                )
            if has_hyb:
                base_i = res.top_base_rrf[i] if i < len(res.top_base_rrf) else None
                row.append(
                    _fmt_item(base_i, resolved_set, styled=False, bold_target=True)
                )
                hyb_i = res.top_hybrid[i] if i < len(res.top_hybrid) else None
                row.append(
                    _fmt_item(hyb_i, resolved_set, styled=False, bold_target=True)
                )
            top_rows.append(row)
        lines.extend(
            [
                "",
                f"### Top-{top_k} Comparison",
                "",
                _md_table(
                    top_headers, top_rows, ["right"] + ["left"] * (len(top_headers) - 1)
                ),
            ]
        )

        metric_headers = _diag_metric_headers(
            has_lex=has_lex, has_sem=has_sem, has_hyb=has_hyb
        )
        diag_headers = ["Tool", *metric_headers, "Diagnosis"]
        diag_aligns = ["left"] + ["right"] * len(metric_headers) + ["left"]
        diag_rows = [
            [
                _fmt_target_tool(d),
                *_diag_metric_cells(
                    d,
                    in_index=d.in_index,
                    has_lex=has_lex,
                    has_sem=has_sem,
                    has_hyb=has_hyb,
                    styled=False,
                ),
                d.failure_reason,
            ]
            for d in res.target_diags
        ]
        lines.extend(
            [
                "",
                "### Target Tool Diagnostics",
                "",
                _md_table(diag_headers, diag_rows, diag_aligns),
            ]
        )

        if res.top_non_target_diags:
            nt_headers = ["Tool", *metric_headers]
            nt_aligns = ["left"] + ["right"] * len(metric_headers)
            nt_rows = [
                [
                    nt.cvmfs_id,
                    *_diag_metric_cells(
                        nt,
                        in_index=True,
                        has_lex=has_lex,
                        has_sem=has_sem,
                        has_hyb=has_hyb,
                        styled=False,
                    ),
                ]
                for nt in res.top_non_target_diags
            ]
            lines.extend(
                [
                    "",
                    f"### Top-{top_k} Non-Target Diagnostics",
                    "",
                    _md_table(nt_headers, nt_rows, nt_aligns),
                ]
            )

        if verbose:
            verbose_entries = _collect_verbose_entries(res, top_k)
            if verbose_entries:
                v_headers = _verbose_headers(
                    has_lex=has_lex, has_sem=has_sem, has_hyb=has_hyb
                )
                v_aligns = [
                    "right" if h in _VERBOSE_RIGHT_ALIGNED else "left"
                    for h in v_headers
                ]
                v_rows = [
                    _fmt_verbose_row(
                        role,
                        cvmfs_id,
                        detail,
                        has_lex=has_lex,
                        has_sem=has_sem,
                        has_hyb=has_hyb,
                    )
                    for role, cvmfs_id, detail in verbose_entries
                ]
                lines.extend(
                    [
                        "",
                        "### Verbose Breakdown",
                        "",
                        _md_table(v_headers, v_rows, v_aligns),
                    ]
                )

    return "\n".join(lines).rstrip() + "\n"


def render_sweep_markdown(rows: list[SweepRow], top_k: int, *, limit: int = 10) -> str:
    """Render top parameter sweep configurations as GitHub-Flavored Markdown."""
    shown = rows[:limit]
    headers = [
        "#",
        "rrf_k",
        "beta",
        "w_lex",
        "w_sem",
        "pool",
        "Pass",
        f"Recall@{top_k}",
        "MRR",
        f"NDCG@{top_k}",
    ]
    md_rows = [
        [
            str(idx),
            str(row.rrf_k),
            f"{row.citation_beta:.2f}",
            f"{row.lex_weight:.1f}",
            f"{row.sem_weight:.1f}",
            str(row.candidate_pool),
            f"{row.summary.queries_passing}/{row.summary.total_queries}",
            f"{row.summary.mean_recall_at_k:.3f}",
            f"{row.summary.mean_mrr:.3f}",
            f"{row.summary.mean_ndcg_at_k:.3f}",
        ]
        for idx, row in enumerate(shown, start=1)
    ]
    return (
        f"# Top {len(shown)} Sweep Configurations\n\n"
        + _md_table(headers, md_rows, ["right"] * len(headers))
        + "\n"
    )


def render_sweep(
    rows: list[SweepRow],
    top_k: int,
    *,
    limit: int = 10,
    console: Console | None = None,
) -> None:
    """Render top parameter sweep configurations."""
    out = console if console is not None else Console()
    table = Table(
        box=ROUNDED, title=f"Top {min(limit, len(rows))} Sweep Configurations"
    )
    table.add_column("#", justify="right")
    table.add_column("rrf_k", justify="right")
    table.add_column("beta", justify="right")
    table.add_column("w_lex", justify="right")
    table.add_column("w_sem", justify="right")
    table.add_column("pool", justify="right")
    table.add_column("Pass", justify="right")
    table.add_column(f"Recall@{top_k}", justify="right")
    table.add_column("MRR", justify="right")
    table.add_column(f"NDCG@{top_k}", justify="right")

    for idx, row in enumerate(rows[:limit], start=1):
        s = row.summary
        table.add_row(
            str(idx),
            str(row.rrf_k),
            f"{row.citation_beta:.2f}",
            f"{row.lex_weight:.1f}",
            f"{row.sem_weight:.1f}",
            str(row.candidate_pool),
            f"{s.queries_passing}/{s.total_queries}",
            f"{s.mean_recall_at_k:.3f}",
            f"{s.mean_mrr:.3f}",
            f"{s.mean_ndcg_at_k:.3f}",
        )
    out.print(table)


def build_json_payload(
    corpus: LoadedCorpus,
    params: RankParams,
    top_k: int,
    results: list[QueryBenchmarkResult],
) -> dict[str, Any]:
    """Build a JSON-serialisable dictionary for ``--format json`` / ``--out``."""
    summary: dict[str, Any] = {}
    modes: tuple[Literal["lexical", "semantic", "base_rrf", "hybrid"], ...] = (
        "lexical",
        "semantic",
        "base_rrf",
        "hybrid",
    )
    for mode_name in modes:
        s = summarize_suite(results, mode_name)
        if s is not None:
            summary[mode_name] = asdict(s)
    return {
        "db_path": str(corpus.db_path),
        "index_meta": corpus.meta,
        "params": asdict(params),
        "top_k": top_k,
        "queries": [asdict(r) for r in results],
        "summary": summary,
    }


def _parse_bm25_weights(raw: str) -> tuple[float, float, float, float, float]:
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if len(parts) != 5:
        raise ValueError("--bm25-weights must have exactly 5 comma-separated floats")
    vals = tuple(float(p) for p in parts)
    return (vals[0], vals[1], vals[2], vals[3], vals[4])


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Developer search rank benchmark (Lexical vs Semantic vs Hybrid RRF)."
    )

    input_group = parser.add_argument_group("input and mode")
    input_group.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB_PATH,
        metavar="PATH",
        help="Path to search_index.db (default: %(default)s)",
    )
    input_group.add_argument(
        "--spec",
        type=Path,
        default=None,
        metavar="PATH",
        help="YAML/JSON query spec file (default: built-in 10-query suite)",
    )
    input_group.add_argument(
        "-q",
        "--query",
        type=str,
        default=None,
        metavar="TEXT",
        help="Evaluate a single query (requires --targets)",
    )
    input_group.add_argument(
        "-t",
        "--targets",
        type=str,
        default=None,
        metavar="IDS",
        help="Comma-separated expected tool IDs for --query",
    )
    input_group.add_argument(
        "-k",
        "--top-k",
        type=int,
        default=5,
        metavar="N",
        help="Cutoff K for tables, metrics, and diagnosis (default: %(default)s)",
    )
    input_group.add_argument(
        "--mode",
        choices=("hybrid", "lexical", "semantic"),
        default="hybrid",
        help="Ranking mode to evaluate (default: %(default)s)",
    )
    input_group.add_argument(
        "--sweep",
        action="store_true",
        help="Sweep hybrid RRF parameters instead of printing a report",
    )

    output_group = parser.add_argument_group("output")
    output_group.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Include active parameters, pool boundaries, and FTS5/RRF/boost breakdowns",
    )
    output_group.add_argument(
        "-f",
        "--format",
        choices=("terminal", "markdown", "json"),
        default="terminal",
        dest="output_format",
        help="Stdout report format (default: %(default)s)",
    )
    output_group.add_argument(
        "-o",
        "--out",
        type=Path,
        default=None,
        metavar="PATH",
        help="Write report to PATH (Markdown for .md/.markdown, JSON otherwise)",
    )

    lex_group = parser.add_argument_group("lexical parameters")
    lex_group.add_argument(
        "--bm25-weights",
        type=str,
        default=",".join(str(w) for w in _DEFAULT_LEXICAL.bm25_weights),
        metavar="W1..W5",
        help="Column weights: name,cvmfs_id,edam_op,edam_topic,desc (default: %(default)s)",
    )
    lex_group.add_argument(
        "--coverage-exp",
        type=float,
        default=_DEFAULT_LEXICAL.coverage_exp,
        metavar="X",
        help="Exponent on matched query clause fraction (default: %(default)s)",
    )
    lex_group.add_argument(
        "--lex-citation-weight",
        type=float,
        default=_DEFAULT_LEXICAL.citation_weight,
        metavar="X",
        help="Citation boost weight in lexical mode (default: %(default)s)",
    )
    lex_group.add_argument(
        "--lex-version-weight",
        type=float,
        default=_DEFAULT_LEXICAL.version_weight,
        metavar="X",
        help="Version count boost weight in lexical mode (default: %(default)s)",
    )

    hyb_group = parser.add_argument_group("hybrid and semantic parameters")
    hyb_group.add_argument(
        "--rrf-k",
        type=int,
        default=_DEFAULT_HYBRID.rrf_k,
        metavar="N",
        help="RRF rank smoothing constant (default: %(default)s)",
    )
    hyb_group.add_argument(
        "--lex-weight",
        type=float,
        default=_DEFAULT_HYBRID.lexical_weight,
        metavar="X",
        help="Weight of lexical rank in RRF (default: %(default)s)",
    )
    hyb_group.add_argument(
        "--sem-weight",
        type=float,
        default=_DEFAULT_HYBRID.semantic_weight,
        metavar="X",
        help="Weight of semantic rank in RRF (default: %(default)s)",
    )
    hyb_group.add_argument(
        "--citation-beta",
        type=float,
        default=_DEFAULT_HYBRID.citation_beta,
        metavar="X",
        help="Citation boost multiplier in hybrid mode (default: %(default)s)",
    )
    hyb_group.add_argument(
        "--version-gamma",
        type=float,
        default=_DEFAULT_HYBRID.version_gamma,
        metavar="X",
        help="Version count boost multiplier in hybrid mode (default: %(default)s)",
    )
    hyb_group.add_argument(
        "--candidate-pool",
        type=int,
        default=_DEFAULT_HYBRID.candidate_pool,
        metavar="N",
        help="Candidates kept per mode before fusion (default: %(default)s)",
    )
    hyb_group.add_argument(
        "--min-similarity",
        type=float,
        default=_DEFAULT_HYBRID.min_similarity,
        metavar="X",
        help="Minimum cosine similarity when lexical matches exist (default: %(default)s)",
    )
    hyb_group.add_argument(
        "--semantic-only-min-similarity",
        type=float,
        default=_DEFAULT_HYBRID.semantic_only_min_similarity,
        metavar="X",
        help="Minimum cosine similarity when lexical finds nothing (default: %(default)s)",
    )
    args = parser.parse_args(argv)

    if args.top_k < 1:
        parser.error("--top-k must be >= 1")
    if args.candidate_pool < 1:
        parser.error("--candidate-pool must be >= 1")
    if args.sweep and args.mode != "hybrid":
        parser.error("--sweep requires --mode hybrid")

    include_lexical = args.mode != "semantic"
    include_semantic = args.mode != "lexical"
    stdout_format = args.output_format
    out_is_md = args.out is not None and args.out.suffix.lower() in {".md", ".markdown"}

    try:
        bm25_weights = _parse_bm25_weights(args.bm25_weights)
    except ValueError as exc:
        parser.error(str(exc))

    if args.query:
        if not args.targets:
            parser.error("--targets is required when --query is set")
        targets = tuple(t.strip() for t in args.targets.split(",") if t.strip())
        if not targets:
            parser.error("--targets must list at least one tool ID")
        cases = [BenchmarkCase(query=args.query, targets=targets)]
    elif args.spec is not None:
        cases = load_spec(args.spec)
    else:
        cases = list(DEFAULT_SUITE)

    params = RankParams(
        bm25_weights=bm25_weights,
        coverage_exp=args.coverage_exp,
        lex_citation_weight=args.lex_citation_weight,
        lex_version_weight=args.lex_version_weight,
        rrf_k=args.rrf_k,
        citation_beta=args.citation_beta,
        version_gamma=args.version_gamma,
        lex_weight=args.lex_weight,
        sem_weight=args.sem_weight,
        candidate_pool=args.candidate_pool,
        min_similarity=args.min_similarity,
        semantic_only_min_similarity=args.semantic_only_min_similarity,
    )

    try:
        corpus = LoadedCorpus(args.db, load_vectors=include_semantic)
    except (FileNotFoundError, sqlite3.Error) as exc:
        print(f"Error opening search index {args.db}: {exc}", file=sys.stderr)
        sys.exit(1)

    try:
        if args.mode == "semantic" and not corpus.has_semantic:
            print(
                "Error: --mode semantic requires semantic embeddings "
                "(shelley[embeddings] + precomputed vectors in search_index.db).",
                file=sys.stderr,
            )
            sys.exit(1)

        if args.sweep:
            sweep_rows = run_sweep(corpus, cases, params, top_k=args.top_k)
            if stdout_format == "json":
                print(json.dumps([asdict(r) for r in sweep_rows[:20]], indent=2))
            elif stdout_format == "markdown":
                print(
                    render_sweep_markdown(sweep_rows, top_k=args.top_k, limit=20),
                    end="",
                )
            else:
                render_sweep(sweep_rows, top_k=args.top_k)
            if args.out is not None:
                if out_is_md:
                    args.out.write_text(
                        render_sweep_markdown(
                            sweep_rows, top_k=args.top_k, limit=len(sweep_rows)
                        ),
                        encoding="utf-8",
                    )
                else:
                    args.out.write_text(
                        json.dumps([asdict(r) for r in sweep_rows], indent=2),
                        encoding="utf-8",
                    )
            return

        results = [
            evaluate_query(
                corpus,
                case,
                params,
                top_k=args.top_k,
                include_lexical=include_lexical,
                include_semantic=include_semantic,
                verbose=args.verbose,
            )
            for case in cases
        ]
        need_json = stdout_format == "json" or (args.out is not None and not out_is_md)
        need_md = stdout_format == "markdown" or out_is_md
        payload = (
            build_json_payload(corpus, params, args.top_k, results)
            if need_json
            else None
        )
        markdown_text = (
            render_markdown_report(
                results,
                top_k=args.top_k,
                params=params,
                verbose=args.verbose,
                db_path=corpus.db_path,
            )
            if need_md
            else None
        )
        if args.out is not None:
            if out_is_md:
                assert markdown_text is not None
                args.out.write_text(markdown_text, encoding="utf-8")
            else:
                args.out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        if stdout_format == "json":
            print(json.dumps(payload, indent=2))
        elif stdout_format == "markdown":
            assert markdown_text is not None
            print(markdown_text, end="")
        else:
            render_report(
                results, top_k=args.top_k, params=params, verbose=args.verbose
            )
    finally:
        corpus.close()


if __name__ == "__main__":
    main()
