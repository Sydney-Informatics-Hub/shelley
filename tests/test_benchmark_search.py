"""Unit tests for shelley.scripts.benchmark_search."""

import contextlib
import gzip
import io
import json
import math
import sqlite3
import struct
from pathlib import Path
from typing import Any

import pytest
from rich.console import Console

from shelley.scripts import benchmark_search as sh_benchmark
from shelley.scripts import build_search_index as sh_build_index
from shelley.search import embeddings as sh_embeddings
from shelley.search import sqlite_source as sh_sqlite


@pytest.fixture
def vec_db(tmp_path: Path) -> Path:
    rsec_path = tmp_path / "rsec.json.gz"
    galaxy_path = tmp_path / "galaxy.json.gz"
    db_path = tmp_path / "search_index.db"

    rsec_entries = [
        {
            "id": "star",
            "name": "STAR",
            "description": "Ultrafast RNA-seq read aligner",
            "edam-operations": ["Read mapping"],
            "edam-topics": ["Transcriptomics"],
            "citation_count": 20000,
        },
        {
            "id": "salmon",
            "name": "Salmon",
            "description": "Transcript quantification from RNA-seq reads",
            "edam-operations": ["RNA-Seq quantification"],
            "edam-topics": ["Transcriptomics"],
            "citation_count": 6000,
        },
        {
            "id": "single-cell",
            "name": "Seurat",
            "description": "Single-cell clustering toolkit",
            "edam-operations": ["Clustering"],
            "edam-topics": ["Transcriptomics"],
            "citation_count": 9000,
        },
        {
            "id": "bwa",
            "name": "BWA",
            "description": "DNA sequence mapper",
            "edam-operations": ["Sequence alignment"],
            "edam-topics": ["Genomics"],
            "citation_count": 1000,
        },
    ]
    galaxy_entries = [
        {
            "tool_name": "single_cell" if e["id"] == "single-cell" else e["id"],
            "tag": "1.0--0",
            "mtime": 1.0,
        }
        for e in rsec_entries
    ]
    with gzip.open(rsec_path, "wt", encoding="utf-8") as f:
        json.dump({"source_commit": "test", "entries": rsec_entries}, f)
    with gzip.open(galaxy_path, "wt", encoding="utf-8") as f:
        json.dump({"generated_at": "test", "entries": galaxy_entries}, f)

    sh_build_index.build_index(
        rsec_path, galaxy_path, db_path, generate_embeddings=False
    )
    vectors = {
        "star": struct.pack("<4e", 1.0, 0.0, 0.0, 0.0),
        "salmon": struct.pack("<4e", 0.8, 0.6, 0.0, 0.0),
        "single_cell": struct.pack("<4e", 0.0, 1.0, 0.0, 0.0),
        "bwa": struct.pack("<4e", 0.0, 0.0, 1.0, 0.0),
    }
    conn = sqlite3.connect(db_path)
    for cvmfs_id, blob in vectors.items():
        conn.execute(
            "UPDATE tools SET embedding = ? WHERE cvmfs_id = ?", (blob, cvmfs_id)
        )
    conn.commit()
    conn.close()
    return db_path


def _item(cid: str, rank: int) -> sh_benchmark.RankedItem:
    return sh_benchmark.RankedItem(
        rowid=rank, cvmfs_id=cid, rank=rank, score=1.0 / rank, citation_count=0
    )


@pytest.mark.parametrize(
    ("ranked_ids", "targets", "top_k", "expect"),
    [
        (
            ["star", "salmon", "bwa"],
            {"star", "salmon"},
            5,
            (1.0, 2, 1.0, 1.0),
        ),
        (
            ["bwa", "star", "salmon"],
            {"star"},
            2,
            (1.0, 1, 0.5, pytest.approx(0.63092975, rel=1e-6)),
        ),
        (
            ["bwa", "single_cell"],
            {"star"},
            2,
            (0.0, 0, 0.0, 0.0),
        ),
    ],
)
def test_compute_metrics_exact_values(
    ranked_ids: list[str],
    targets: set[str],
    top_k: int,
    expect: tuple[float, int, float, Any],
) -> None:
    ranked = [_item(cid, idx) for idx, cid in enumerate(ranked_ids, start=1)]
    got = sh_benchmark.compute_metrics(ranked, targets, top_k)
    assert (got.recall_at_k, got.hits_at_k, got.mrr, got.ndcg_at_k) == expect


@pytest.mark.parametrize(
    ("kwargs", "expect"),
    [
        (
            dict(
                in_index=False,
                lexical_rank=None,
                lexical_in_pool=False,
                semantic_rank=None,
                semantic_in_pool=False,
                hybrid_rank=None,
                top_k=5,
                has_semantic=True,
            ),
            "NOT_IN_INDEX",
        ),
        (
            dict(
                in_index=True,
                lexical_rank=10,
                lexical_in_pool=True,
                semantic_rank=8,
                semantic_in_pool=True,
                hybrid_rank=3,
                top_k=5,
                has_semantic=True,
            ),
            "PASS",
        ),
        (
            dict(
                in_index=True,
                lexical_rank=None,
                lexical_in_pool=False,
                semantic_rank=4,
                semantic_in_pool=True,
                hybrid_rank=12,
                top_k=5,
                has_semantic=True,
            ),
            "LEX_ZERO_MATCH",
        ),
        (
            dict(
                in_index=True,
                lexical_rank=150,
                lexical_in_pool=False,
                semantic_rank=4,
                semantic_in_pool=True,
                hybrid_rank=12,
                top_k=5,
                has_semantic=True,
            ),
            "LEX_OUTSIDE_POOL",
        ),
        (
            dict(
                in_index=True,
                lexical_rank=4,
                lexical_in_pool=True,
                semantic_rank=150,
                semantic_in_pool=False,
                hybrid_rank=12,
                top_k=5,
                has_semantic=True,
            ),
            "SEM_OUTSIDE_POOL",
        ),
        (
            dict(
                in_index=True,
                lexical_rank=120,
                lexical_in_pool=False,
                semantic_rank=130,
                semantic_in_pool=False,
                hybrid_rank=None,
                top_k=5,
                has_semantic=True,
            ),
            "BOTH_OUTSIDE_POOL",
        ),
        (
            dict(
                in_index=True,
                lexical_rank=8,
                lexical_in_pool=True,
                semantic_rank=9,
                semantic_in_pool=True,
                hybrid_rank=7,
                top_k=5,
                has_semantic=True,
            ),
            "OUTRANKED_IN_RRF",
        ),
        (
            dict(
                in_index=True,
                lexical_rank=None,
                lexical_in_pool=False,
                semantic_rank=None,
                semantic_in_pool=False,
                hybrid_rank=None,
                top_k=5,
                has_semantic=False,
            ),
            "LEX_ZERO_MATCH",
        ),
        (
            dict(
                in_index=True,
                lexical_rank=None,
                lexical_in_pool=False,
                semantic_rank=3,
                semantic_in_pool=True,
                hybrid_rank=None,
                top_k=5,
                has_semantic=True,
                has_lexical=False,
            ),
            "PASS",
        ),
        (
            dict(
                in_index=True,
                lexical_rank=None,
                lexical_in_pool=False,
                semantic_rank=150,
                semantic_in_pool=False,
                hybrid_rank=None,
                top_k=5,
                has_semantic=True,
                has_lexical=False,
            ),
            "SEM_OUTSIDE_POOL",
        ),
        (
            dict(
                in_index=True,
                lexical_rank=None,
                lexical_in_pool=False,
                semantic_rank=12,
                semantic_in_pool=True,
                hybrid_rank=None,
                top_k=5,
                has_semantic=True,
                has_lexical=False,
            ),
            "OUTRANKED_IN_RRF",
        ),
    ],
)
def test_classify_target_miss_all_branches(
    kwargs: dict[str, Any], expect: sh_benchmark.FailureReason
) -> None:
    got = sh_benchmark.classify_target_miss(**kwargs)
    assert got == expect


def test_evaluate_query_reports_lexical_semantic_and_hybrid_ranks(
    vec_db: Path,
) -> None:
    corpus = sh_benchmark.LoadedCorpus(
        vec_db, load_vectors=True, embed_fn=lambda _: [1.0, 0.0, 0.0, 0.0]
    )
    try:
        case = sh_benchmark.BenchmarkCase(
            query="rnaseq", targets=("star", "salmon"), min_hits_at_5=2
        )
        got = sh_benchmark.evaluate_query(
            corpus, case, sh_benchmark.RankParams(), top_k=5
        )
        by_id = {d.cvmfs_id: d for d in got.target_diags}

        assert by_id["star"].lexical_rank == 2
        assert by_id["star"].semantic_rank == 1
        assert by_id["star"].hybrid_rank == 1
        assert by_id["star"].semantic_cosine == pytest.approx(1.0, abs=1e-3)
        assert by_id["star"].lexical_in_pool is True
        assert by_id["star"].semantic_in_pool is True
        assert by_id["star"].failure_reason == "PASS"

        assert by_id["salmon"].lexical_rank == 1
        assert by_id["salmon"].semantic_rank == 2
        assert by_id["salmon"].semantic_cosine == pytest.approx(0.8, abs=1e-2)
    finally:
        corpus.close()


def test_evaluate_query_resolves_biotools_alias_and_flags_missing(
    vec_db: Path,
) -> None:
    corpus = sh_benchmark.LoadedCorpus(vec_db, load_vectors=False)
    try:
        case = sh_benchmark.BenchmarkCase(
            query="clustering", targets=("single-cell", "unknown-tool")
        )
        got = sh_benchmark.evaluate_query(
            corpus, case, sh_benchmark.RankParams(), include_semantic=False
        )
        assert got.target_diags[0].requested_target == "single-cell"
        assert got.target_diags[0].cvmfs_id == "single_cell"
        assert got.target_diags[0].in_index is True
        assert got.target_diags[0].failure_reason == "PASS"

        assert got.target_diags[1].requested_target == "unknown-tool"
        assert got.target_diags[1].cvmfs_id is None
        assert got.target_diags[1].in_index is False
        assert got.target_diags[1].failure_reason == "NOT_IN_INDEX"
    finally:
        corpus.close()


def test_evaluate_query_lexical_only_mode(vec_db: Path) -> None:
    corpus = sh_benchmark.LoadedCorpus(vec_db, load_vectors=False)
    try:
        case = sh_benchmark.BenchmarkCase(query="rnaseq", targets=("star",))
        got = sh_benchmark.evaluate_query(
            corpus, case, sh_benchmark.RankParams(), include_semantic=False
        )
        assert got.semantic_metrics is None
        assert got.hybrid_metrics is None
        assert got.lexical_metrics is not None
        assert got.lexical_metrics.hits_at_k == 1
    finally:
        corpus.close()


def test_evaluate_query_semantic_only_mode(vec_db: Path) -> None:
    corpus = sh_benchmark.LoadedCorpus(
        vec_db, load_vectors=True, embed_fn=lambda _: [1.0, 0.0, 0.0, 0.0]
    )
    try:
        case = sh_benchmark.BenchmarkCase(query="rnaseq", targets=("star",))
        got = sh_benchmark.evaluate_query(
            corpus, case, sh_benchmark.RankParams(), include_lexical=False
        )
        assert got.lexical_metrics is None
        assert got.base_rrf_metrics is None
        assert got.hybrid_metrics is None
        assert got.lexical_ms is None
        assert got.semantic_metrics is not None
        assert got.semantic_metrics.hits_at_k == 1
        assert got.target_diags[0].failure_reason == "PASS"

        console = Console(record=True, width=160, height=50)
        sh_benchmark.render_report([got], top_k=5, console=console)
        rendered = console.export_text()
        assert "Semantic (cos)" in rendered
        assert "Lexical (score)" not in rendered
        assert "Hybrid RRF (no adopt)" not in rendered
        assert "Hybrid RRF (+adopt)" not in rendered
        assert "Adopt" not in rendered
        assert "hybrid (no boost)" not in rendered
    finally:
        corpus.close()


@pytest.mark.parametrize(
    "argv",
    [
        ["--mode", "semantic", "--sweep"],
        ["--mode", "lexical", "--sweep"],
        ["--mode", "invalid"],
        ["--format", "invalid"],
    ],
)
def test_not_main_accepts_conflicting_mode_flags(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        sh_benchmark.main(argv)
    assert exc_info.value.code == 2


@pytest.mark.parametrize(
    ("filename", "content"),
    [
        (
            "spec.yaml",
            "queries:\n  - query: variant calling\n    targets: [gatk, bcftools]\n    min_hits_at_5: 2\n",
        ),
        (
            "spec.json",
            '{"queries": [{"query": "variant calling", "targets": ["gatk", "bcftools"], "min_hits_at_5": 2}]}',
        ),
    ],
)
def test_load_spec_yaml_and_json(tmp_path: Path, filename: str, content: str) -> None:
    spec_path = tmp_path / filename
    spec_path.write_text(content, encoding="utf-8")

    got = sh_benchmark.load_spec(spec_path)
    expect = [
        sh_benchmark.BenchmarkCase(
            query="variant calling",
            targets=("gatk", "bcftools"),
            min_hits_at_5=2,
        )
    ]
    assert got == expect


@pytest.mark.parametrize(
    "content",
    [
        "[]",
        "queries: []",
        "queries:\n  - query: ''\n    targets: [star]\n",
        "queries:\n  - query: rnaseq\n    targets: []\n",
    ],
)
def test_not_load_spec_accepts_malformed_files(tmp_path: Path, content: str) -> None:
    spec_path = tmp_path / "bad.yaml"
    spec_path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        sh_benchmark.load_spec(spec_path)


def test_run_sweep_returns_sorted_configs(vec_db: Path) -> None:
    corpus = sh_benchmark.LoadedCorpus(
        vec_db, load_vectors=True, embed_fn=lambda _: [1.0, 0.0, 0.0, 0.0]
    )
    try:
        cases = [sh_benchmark.BenchmarkCase(query="rnaseq", targets=("star", "salmon"))]
        rows = sh_benchmark.run_sweep(
            corpus,
            cases,
            sh_benchmark.RankParams(),
            rrf_ks=(10, 25),
            citation_betas=(0.0, 0.2),
            weight_pairs=((1.0, 1.0),),
            candidate_pools=(50,),
        )
        assert len(rows) == 4
        assert rows[0].summary.mean_recall_at_k >= rows[-1].summary.mean_recall_at_k
    finally:
        corpus.close()


def test_rank_hybrid_filters_semantic_below_min_similarity(vec_db: Path) -> None:
    corpus = sh_benchmark.LoadedCorpus(
        vec_db, load_vectors=True, embed_fn=lambda _: [0.0, 0.0, 0.0, 1.0]
    )
    try:
        params = sh_benchmark.RankParams()
        _, lex_ranked = sh_benchmark.rank_lexical(
            corpus, "zzznonexistentgibberish", params, apply_popularity=False
        )
        sem_ranked = sh_benchmark.rank_semantic(
            corpus, "zzznonexistentgibberish", params
        )
        got = sh_benchmark.rank_hybrid(corpus, lex_ranked, sem_ranked, params)
        assert got == []
    finally:
        corpus.close()


def test_rank_params_defaults_match_production_configs() -> None:
    params = sh_benchmark.RankParams()
    assert params.to_hybrid_config() == sh_embeddings.HybridConfig()
    assert params.to_lexical_config() == sh_sqlite.LexicalConfig()


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"bm25_weights": (1.0, 2.0)}, "bm25_weights"),
        ({"rrf_k": 0}, "rrf_k"),
        ({"candidate_pool": 0}, "candidate_pool"),
    ],
)
def test_not_rank_params_accepts_invalid_production_overrides(
    kwargs: dict[str, Any], match: str
) -> None:
    params = sh_benchmark.RankParams(**kwargs)
    with pytest.raises(ValueError, match=match):
        params.to_hybrid_config()


@pytest.mark.parametrize(
    ("query", "params"),
    [
        ("rnaseq", sh_benchmark.RankParams()),
        ("alignment", sh_benchmark.RankParams()),
        (
            "rnaseq",
            sh_benchmark.RankParams(
                rrf_k=10,
                lex_weight=1.5,
                sem_weight=0.5,
                citation_beta=0.1,
                version_gamma=0.2,
                min_similarity=0.5,
            ),
        ),
        (
            "zzznonexistentgibberish",
            sh_benchmark.RankParams(min_similarity=1.1),
        ),
    ],
)
def test_benchmark_hybrid_matches_production_engine(
    vec_db: Path, query: str, params: sh_benchmark.RankParams
) -> None:
    def embed(_: str) -> list[float]:
        return [1.0, 0.0, 0.0, 0.0]

    corpus = sh_benchmark.LoadedCorpus(vec_db, load_vectors=True, embed_fn=embed)
    engine = sh_embeddings.HybridSearchEngine(db_path=vec_db, embed_fn=embed)
    try:
        case = sh_benchmark.BenchmarkCase(query=query, targets=("star", "salmon"))
        res = sh_benchmark.evaluate_query(corpus, case, params, top_k=5)
        prod = engine.search(query, limit=5, config=params.to_hybrid_config())
    finally:
        corpus.close()
        engine.close()

    got = [(item.cvmfs_id, round(item.score, 6)) for item in res.top_hybrid]
    expect = [(hit.cvmfs_id, round(hit.score, 6)) for hit in prod]
    assert got == expect


@pytest.mark.parametrize(
    ("query", "params"),
    [
        ("rnaseq", sh_benchmark.RankParams()),
        (
            "rnaseq",
            sh_benchmark.RankParams(
                bm25_weights=(1.0, 1.0, 1.0, 1.0, 1.0),
                coverage_exp=0.5,
                lex_citation_weight=0.2,
                lex_version_weight=0.1,
            ),
        ),
    ],
)
def test_benchmark_lexical_matches_production_index(
    vec_db: Path, query: str, params: sh_benchmark.RankParams
) -> None:
    corpus = sh_benchmark.LoadedCorpus(vec_db, load_vectors=False)
    index = sh_sqlite.SqliteSearchIndex(vec_db)
    try:
        case = sh_benchmark.BenchmarkCase(query=query, targets=("star", "salmon"))
        res = sh_benchmark.evaluate_query(
            corpus, case, params, top_k=5, include_semantic=False
        )
        prod = index.search(query, limit=5, config=params.to_lexical_config())
    finally:
        corpus.close()
        index.close()

    got = [(item.cvmfs_id, round(item.score, 6)) for item in res.top_lexical]
    expect = [(hit.cvmfs_id, round(hit.score, 6)) for hit in prod]
    assert got == expect


@pytest.mark.parametrize(
    ("sem_only_floor", "expect_ids", "expect_in_pool"),
    [
        (0.72, [], False),
        (0.60, ["star"], True),
    ],
)
def test_benchmark_hybrid_applies_semantic_only_floor_for_zero_lexical(
    vec_db: Path,
    sem_only_floor: float,
    expect_ids: list[str],
    expect_in_pool: bool,
) -> None:
    mid_vec = [0.65, 0.0, 0.0, math.sqrt(1.0 - 0.65**2)]
    params = sh_benchmark.RankParams(semantic_only_min_similarity=sem_only_floor)
    corpus = sh_benchmark.LoadedCorpus(
        vec_db, load_vectors=True, embed_fn=lambda _: mid_vec
    )
    engine = sh_embeddings.HybridSearchEngine(
        db_path=vec_db, embed_fn=lambda _: mid_vec
    )
    try:
        case = sh_benchmark.BenchmarkCase(
            query="zzznonexistentgibberish", targets=("star",)
        )
        res = sh_benchmark.evaluate_query(corpus, case, params, top_k=5)
        prod = engine.search(case.query, limit=5, config=params.to_hybrid_config())
    finally:
        corpus.close()
        engine.close()

    got = [(item.cvmfs_id, round(item.score, 6)) for item in res.top_hybrid]
    expect = [(hit.cvmfs_id, round(hit.score, 6)) for hit in prod]
    assert got == expect
    assert [cid for cid, _ in got] == expect_ids
    assert res.target_diags[0].semantic_in_pool is expect_in_pool


@pytest.mark.parametrize(
    ("citations", "versions", "config", "expect"),
    [
        (0, 0, None, 1.0),
        (9, 9, None, pytest.approx(1.65, rel=1e-9)),
        (
            99,
            9,
            sh_embeddings.HybridConfig(citation_beta=0.25, version_gamma=0.10),
            pytest.approx(1.6, rel=1e-9),
        ),
        (-5, -1, None, 1.0),
    ],
)
def test_compute_adoption_boost_values(
    citations: int,
    versions: int,
    config: sh_embeddings.HybridConfig | None,
    expect: Any,
) -> None:
    got = sh_embeddings.compute_adoption_boost(citations, versions, config)
    assert got == expect


@pytest.mark.parametrize(
    ("boost", "base_rank", "hybrid_rank", "expect"),
    [
        (None, None, None, "—"),
        (1.50, None, None, "1.50×"),
        (2.86, 6, 3, "2.86× [green]▲3[/green]"),
        (1.38, 7, 14, "1.38× [red]▼7[/red]"),
        (1.0, 2, 2, "1.00× [dim]=[/dim]"),
    ],
)
def test_fmt_adoption_formats_multiplier_and_rank_shift(
    boost: float | None,
    base_rank: int | None,
    hybrid_rank: int | None,
    expect: str,
) -> None:
    got = sh_benchmark._fmt_adoption(boost, base_rank, hybrid_rank)
    assert got == expect


def test_evaluate_query_and_report_show_adoption_effect_on_rrf(
    vec_db: Path,
) -> None:
    corpus = sh_benchmark.LoadedCorpus(
        vec_db, load_vectors=True, embed_fn=lambda _: [1.0, 0.0, 0.0, 0.0]
    )
    try:
        case = sh_benchmark.BenchmarkCase(
            query="rnaseq", targets=("star", "salmon"), min_hits_at_5=2
        )
        got = sh_benchmark.evaluate_query(
            corpus, case, sh_benchmark.RankParams(), top_k=5
        )
        by_id = {d.cvmfs_id: d for d in got.target_diags}

        assert got.top_base_rrf
        assert got.base_rrf_metrics is not None
        for cid in ("star", "salmon"):
            diag = by_id[cid]
            assert diag.base_rrf_rank is not None
            assert diag.base_rrf_score is not None
            assert diag.adoption_boost is not None
            assert diag.hybrid_score == pytest.approx(
                diag.base_rrf_score * diag.adoption_boost, rel=1e-6
            )

        zero_boost_params = sh_benchmark.RankParams(
            citation_beta=0.0, version_gamma=0.0
        )
        zero_got = sh_benchmark.evaluate_query(corpus, case, zero_boost_params, top_k=5)
        assert [d.adoption_boost for d in zero_got.target_diags] == [1.0, 1.0]
        assert zero_got.top_base_rrf == zero_got.top_hybrid

        console = Console(record=True, width=160, height=50)
        sh_benchmark.render_report([got], top_k=5, console=console)
        rendered = console.export_text()
        assert "Hybrid RRF (no adopt)" in rendered
        assert "Hybrid RRF (+adopt)" in rendered
        assert "Adopt" in rendered
        assert "hybrid (no boost)" in rendered
        assert "hybrid (+adopt)" in rendered
        assert "Tool" in rendered
        assert "Resolved" not in rendered

        payload = sh_benchmark.build_json_payload(
            corpus, sh_benchmark.RankParams(), 5, [got]
        )
        assert "base_rrf" in payload["summary"]
    finally:
        corpus.close()


def test_not_render_report_shows_adoption_without_hybrid(vec_db: Path) -> None:
    corpus = sh_benchmark.LoadedCorpus(vec_db, load_vectors=False)
    try:
        case = sh_benchmark.BenchmarkCase(query="rnaseq", targets=("star",))
        got = sh_benchmark.evaluate_query(
            corpus, case, sh_benchmark.RankParams(), include_semantic=False
        )
        assert got.base_rrf_metrics is None
        assert got.top_base_rrf == ()
        assert got.target_diags[0].base_rrf_rank is None
        assert got.target_diags[0].base_rrf_score is None
        assert got.target_diags[0].adoption_boost is None

        console = Console(record=True, width=160, height=50)
        sh_benchmark.render_report([got], top_k=5, console=console)
        rendered = console.export_text()
        assert "Hybrid RRF (no adopt)" not in rendered
        assert "Hybrid RRF (+adopt)" not in rendered
        assert "Adopt" not in rendered
        assert "hybrid (no boost)" not in rendered
    finally:
        corpus.close()


def test_evaluate_query_and_report_show_top_non_target_diagnostics(
    vec_db: Path,
) -> None:
    corpus = sh_benchmark.LoadedCorpus(
        vec_db, load_vectors=True, embed_fn=lambda _: [1.0, 0.0, 0.0, 0.0]
    )
    try:
        case = sh_benchmark.BenchmarkCase(query="rnaseq", targets=("star",))
        got = sh_benchmark.evaluate_query(
            corpus, case, sh_benchmark.RankParams(), top_k=5
        )
        non_target_ids = [nt.cvmfs_id for nt in got.top_non_target_diags]
        assert "star" not in non_target_ids
        assert "salmon" in non_target_ids

        salmon = next(nt for nt in got.top_non_target_diags if nt.cvmfs_id == "salmon")
        assert salmon.citation_count == 6000
        assert salmon.version_count == 1
        assert salmon.base_rrf_rank == 1
        assert salmon.hybrid_rank == 2
        assert salmon.adoption_boost is not None
        assert salmon.base_rrf_score is not None
        assert salmon.hybrid_score == pytest.approx(
            salmon.base_rrf_score * salmon.adoption_boost, rel=1e-6
        )

        console = Console(record=True, width=160, height=50)
        sh_benchmark.render_report([got], top_k=5, console=console)
        rendered = console.export_text()
        assert "Top-5 Non-Target Diagnostics" in rendered
        assert "salmon" in rendered

        payload = sh_benchmark.build_json_payload(
            corpus, sh_benchmark.RankParams(), 5, [got]
        )
        assert "top_non_target_diags" in payload["queries"][0]

        alias_case = sh_benchmark.BenchmarkCase(
            query="clustering", targets=("single-cell",)
        )
        alias_got = sh_benchmark.evaluate_query(
            corpus, alias_case, sh_benchmark.RankParams(), top_k=5
        )
        assert "single_cell" not in [
            nt.cvmfs_id for nt in alias_got.top_non_target_diags
        ]
    finally:
        corpus.close()


def test_not_render_report_shows_non_target_table_when_all_top_k_are_targets(
    vec_db: Path,
) -> None:
    corpus = sh_benchmark.LoadedCorpus(
        vec_db, load_vectors=True, embed_fn=lambda _: [1.0, 0.0, 0.0, 0.0]
    )
    try:
        case = sh_benchmark.BenchmarkCase(
            query="rnaseq", targets=("star", "salmon")
        )
        hyb_got = sh_benchmark.evaluate_query(
            corpus, case, sh_benchmark.RankParams(), top_k=2
        )
        assert hyb_got.top_non_target_diags == ()

        lex_got = sh_benchmark.evaluate_query(
            corpus, case, sh_benchmark.RankParams(), top_k=2, include_semantic=False
        )
        assert lex_got.top_non_target_diags == ()

        for res in (hyb_got, lex_got):
            console = Console(record=True, width=160, height=50)
            sh_benchmark.render_report([res], top_k=2, console=console)
            assert "Non-Target Diagnostics" not in console.export_text()
    finally:
        corpus.close()


@pytest.mark.parametrize(
    ("requested_target", "cvmfs_id", "expect"),
    [
        ("star", "star", "star"),
        ("single-cell", "single_cell", "single-cell (single_cell)"),
        ("unknown-tool", None, "unknown-tool"),
    ],
)
def test_fmt_target_tool_formats_exact_alias_and_missing(
    requested_target: str, cvmfs_id: str | None, expect: str
) -> None:
    diag = sh_benchmark.TargetToolDiag(
        requested_target=requested_target,
        cvmfs_id=cvmfs_id,
        in_index=cvmfs_id is not None,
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
        failure_reason="PASS" if cvmfs_id is not None else "NOT_IN_INDEX",
    )
    got = sh_benchmark._fmt_target_tool(diag)
    assert got == expect


def test_evaluate_query_verbose_populates_breakdowns_and_exact_identities(
    vec_db: Path,
) -> None:
    corpus = sh_benchmark.LoadedCorpus(
        vec_db, load_vectors=True, embed_fn=lambda _: [1.0, 0.0, 0.0, 0.0]
    )
    try:
        case = sh_benchmark.BenchmarkCase(
            query="rnaseq quantification", targets=("star", "salmon")
        )
        params = sh_benchmark.RankParams(rrf_k=40)
        got = sh_benchmark.evaluate_query(
            corpus, case, params, top_k=5, verbose=True
        )
        assert got.pool_stats is not None
        assert got.pool_stats.lexical_pool_size == 2
        assert got.pool_stats.semantic_pool_size == 2
        assert got.pool_stats.semantic_floor == pytest.approx(0.45, rel=1e-6)
        assert got.pool_stats.semantic_pool_cutoff == pytest.approx(0.8, abs=1e-2)

        by_id = {d.cvmfs_id: d for d in got.target_diags}
        star = by_id["star"]
        assert star.verbose is not None
        assert star.verbose.clauses_matched == 1
        assert star.verbose.clauses_total == 2
        assert star.verbose.missed_clauses == ('"quantification"',)
        assert "description" in star.verbose.matched_fields
        assert star.verbose.raw_lexical_rank is not None
        assert star.verbose.semantic_gate == "OK"

        salmon = by_id["salmon"]
        assert salmon.verbose is not None
        assert salmon.verbose.clauses_matched == 2
        assert salmon.verbose.clauses_total == 2
        assert salmon.verbose.missed_clauses == ()

        for d in got.target_diags:
            assert d.verbose is not None
            assert d.base_rrf_score is not None
            assert d.adoption_boost is not None
            assert d.verbose.rrf_lex_contribution is not None
            assert d.verbose.rrf_sem_contribution is not None
            assert d.verbose.citation_boost_part is not None
            assert d.verbose.version_boost_part is not None
            assert (
                d.verbose.rrf_lex_contribution + d.verbose.rrf_sem_contribution
                == pytest.approx(d.base_rrf_score, rel=1e-6)
            )
            assert (
                1.0
                + d.verbose.citation_boost_part
                + d.verbose.version_boost_part
                == pytest.approx(d.adoption_boost, rel=1e-6)
            )

        assert all(nt.verbose is not None for nt in got.top_non_target_diags)
    finally:
        corpus.close()


def test_not_evaluate_query_populates_verbose_by_default(vec_db: Path) -> None:
    corpus = sh_benchmark.LoadedCorpus(
        vec_db, load_vectors=True, embed_fn=lambda _: [1.0, 0.0, 0.0, 0.0]
    )
    try:
        case = sh_benchmark.BenchmarkCase(query="rnaseq", targets=("star",))
        got = sh_benchmark.evaluate_query(
            corpus, case, sh_benchmark.RankParams(), top_k=5
        )
        assert got.pool_stats is None
        assert all(d.verbose is None for d in got.target_diags)
        assert all(nt.verbose is None for nt in got.top_non_target_diags)
    finally:
        corpus.close()


def test_render_report_and_markdown_verbose_output(vec_db: Path) -> None:
    corpus = sh_benchmark.LoadedCorpus(
        vec_db, load_vectors=True, embed_fn=lambda _: [1.0, 0.0, 0.0, 0.0]
    )
    try:
        case = sh_benchmark.BenchmarkCase(
            query="rnaseq reads", targets=("star", "salmon")
        )
        params = sh_benchmark.RankParams(rrf_k=40)
        got = sh_benchmark.evaluate_query(
            corpus, case, params, top_k=5, verbose=True
        )

        console = Console(record=True, width=160, height=50)
        sh_benchmark.render_report(
            [got], top_k=5, params=params, verbose=True, console=console
        )
        rendered = console.export_text()
        assert "Active Parameters" in rendered
        assert "40 *" in rendered
        assert "Pools:" in rendered
        assert "Verbose Breakdown" in rendered
        assert "Coverage" in rendered
        assert "Matched Fields" in rendered
        assert "Lexical Only Rank" in rendered
        assert "RawLex" not in rendered
        assert "Indexed DB Entries" not in rendered

        md = sh_benchmark.render_markdown_report(
            [got], top_k=5, params=params, verbose=True, db_path=vec_db
        )
        assert md.startswith("# Search Benchmark Report\n")
        assert "## Active Parameters" in md
        assert "`40` (override)" in md
        assert "## Suite Summary (K=5)" in md
        assert "### Verbose Breakdown" in md
        assert "Coverage" in md
        assert "Matched Fields" in md
        assert "Lexical Only Rank" in md
        assert "RawLex" not in md
        assert "Indexed DB Entries" not in md
        assert "Resolved" not in md
        assert "| ---" in md
        for tag in ("[green]", "[/green]", "[red]", "[dim]", "[yellow]"):
            assert tag not in md
    finally:
        corpus.close()


def test_main_format_and_out_extension_inference(
    vec_db: Path, tmp_path: Path
) -> None:
    md_out = tmp_path / "report.md"
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        sh_benchmark.main(
            [
                "--db",
                str(vec_db),
                "--mode",
                "lexical",
                "--query",
                "rnaseq",
                "--targets",
                "star",
                "--verbose",
                "--format",
                "markdown",
                "--out",
                str(md_out),
            ]
        )
    stdout_md = buf.getvalue()
    assert md_out.is_file()
    assert md_out.read_text(encoding="utf-8") == stdout_md
    assert stdout_md.startswith("# Search Benchmark Report\n")
    assert "### Verbose Breakdown" in stdout_md

    json_out = tmp_path / "report.json"
    buf_json = io.StringIO()
    with contextlib.redirect_stdout(buf_json):
        sh_benchmark.main(
            [
                "--db",
                str(vec_db),
                "--mode",
                "lexical",
                "--query",
                "rnaseq",
                "--targets",
                "star",
                "--verbose",
                "--format",
                "json",
                "--out",
                str(json_out),
            ]
        )
    payload = json.loads(json_out.read_text(encoding="utf-8"))
    assert json.loads(buf_json.getvalue()) == payload
    assert payload["queries"][0]["pool_stats"] is not None
    assert payload["queries"][0]["target_diags"][0]["verbose"] is not None
