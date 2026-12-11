"""Tests for shelley.scripts.build_search_index (schema, ID matching, CLI)."""

import gzip
import json
import math
import sqlite3
import sys
from pathlib import Path
from typing import Any

import pytest

from shelley.scripts import build_search_index as sh_build_index
from shelley.search import sqlite_source as sh_sqlite

RSEC_ENTRIES = [
    {
        "id": "gatk",
        "name": "GATK",
        "biotools_id": "GATK",
        "description": "Genome Analysis Toolkit",
        "homepage": "https://gatk.broadinstitute.org",
        "license": "BSD-3-Clause",
        "edam-operations": ["Variant calling"],
        "edam-topics": ["Genomics"],
        "edam-inputs": ["BAM"],
        "edam-outputs": ["VCF"],
        "citation_count": 15000,
    },
    {
        "id": "salmon",
        "name": "Salmon",
        "biotools_id": "salmon",
        "description": "Transcript quantification from RNA-seq",
        "homepage": "https://combine-lab.github.io/salmon",
        "license": "GPL-3.0",
        "edam-operations": ["RNA-Seq quantification", "Gene expression analysis"],
        "edam-topics": ["RNA-Seq", "Transcriptomics"],
        "edam-inputs": ["FASTQ"],
        "edam-outputs": ["TSV"],
        "citation_count": 6039,
    },
    {
        "id": "t_coffee",
        "name": "T-Coffee (underscore)",
        "biotools_id": "t_coffee",
        "description": "Multiple sequence alignment",
        "homepage": "http://tcoffee.org",
        "license": "GPL-2.0",
        "edam-operations": ["Multiple sequence alignment"],
        "edam-topics": ["Sequence analysis"],
        "edam-inputs": [],
        "edam-outputs": [],
        "citation_count": 100,
    },
    {
        "id": "t-coffee",
        "name": "T-Coffee (hyphen)",
        "biotools_id": "t-coffee",
        "description": "Multiple sequence alignment",
        "homepage": "http://tcoffee.org",
        "license": "GPL-2.0",
        "edam-operations": ["Multiple sequence alignment"],
        "edam-topics": ["Sequence analysis"],
        "edam-inputs": [],
        "edam-outputs": [],
        "citation_count": 200,
    },
    {
        "id": "integron-finder",
        "name": "Integron Finder",
        "biotools_id": "integron-finder",
        "description": "Find integrons in bacterial genomes",
        "homepage": "https://github.com/gem-pasteur/Integron_Finder",
        "license": "GPL-3.0",
        "edam-operations": ["Gene prediction"],
        "edam-topics": ["Microbiology"],
        "edam-inputs": [],
        "edam-outputs": [],
        "citation_count": 500,
    },
    {
        "id": "seurat",
        "name": "Seurat",
        "biotools_id": "seurat",
        "description": "Single-cell RNA-seq analysis",
        "homepage": "https://satijalab.org/seurat/",
        "license": "MIT",
        "edam-operations": ["Clustering"],
        "edam-topics": ["Transcriptomics"],
        "edam-inputs": [],
        "edam-outputs": [],
        "citation_count": 9000,
    },
    {
        "id": "singler",
        "name": "SingleR",
        "biotools_id": "singler",
        "description": "Reference-based single-cell RNA-seq annotation",
        "homepage": "https://bioconductor.org/packages/SingleR",
        "license": "GPL-3.0",
        "edam-operations": ["Cell type annotation"],
        "edam-topics": ["Transcriptomics"],
        "edam-inputs": [],
        "edam-outputs": [],
        "citation_count": 2500,
    },
    {
        "id": "bioperl",
        "name": "BioPerl",
        "biotools_id": "bioperl",
        "description": "Perl tools for bioinformatics",
        "homepage": "https://bioperl.org",
        "license": "Perl",
        "edam-operations": ["Sequence analysis"],
        "edam-topics": ["Bioinformatics"],
        "edam-inputs": [],
        "edam-outputs": [],
        "citation_count": 1200,
    },
    {
        "id": "eggnog",
        "name": "eggNOG",
        "biotools_id": "eggnog",
        "description": "Orthologous groups database",
        "homepage": "http://eggnogdb.embl.de",
        "license": "",
        "edam-operations": [],
        "edam-topics": [],
        "edam-inputs": [],
        "edam-outputs": [],
        "citation_count": 4000,
    },
    {
        "id": "gdtools",
        "name": "gdtools",
        "biotools_id": "gdtools",
        "description": "Genome diff utilities",
        "homepage": "https://example.org/gdtools",
        "license": "",
        "edam-operations": [],
        "edam-topics": [],
        "edam-inputs": [],
        "edam-outputs": [],
        "citation_count": 50,
    },
    {
        "id": "car",
        "name": "CAR",
        "biotools_id": "car",
        "description": "Some short-named tool",
        "homepage": "https://example.org/car",
        "license": "",
        "edam-operations": [],
        "edam-topics": [],
        "edam-inputs": [],
        "edam-outputs": [],
        "citation_count": 10,
    },
    {
        "id": "cgi",
        "name": "CGI",
        "biotools_id": "cgi",
        "description": "Cancer Genome Interpreter",
        "homepage": "https://www.cancergenomeinterpreter.org",
        "license": "",
        "edam-operations": [],
        "edam-topics": [],
        "edam-inputs": [],
        "edam-outputs": [],
        "citation_count": 300,
    },
    {
        "id": "macs",
        "name": "MACS",
        "biotools_id": "macs",
        "description": "Model-based Analysis of ChIP-Seq",
        "homepage": "https://github.com/macs3-project/MACS",
        "license": "BSD-3-Clause",
        "edam-operations": ["Peak calling"],
        "edam-topics": ["ChIP-seq"],
        "edam-inputs": [],
        "edam-outputs": [],
        "citation_count": 8000,
    },
    {
        "id": "magic",
        "name": "MAGIC",
        "biotools_id": "magic",
        "description": "Markov Affinity-based Graph Imputation of Cells",
        "homepage": "https://github.com/KrishnaswamyLab/MAGIC",
        "license": "GPL-2.0",
        "edam-operations": ["Imputation"],
        "edam-topics": ["Transcriptomics"],
        "edam-inputs": [],
        "edam-outputs": [],
        "citation_count": 1100,
    },
]

GALAXY_ENTRIES = [
    {"tool_name": "gatk", "tag": "3.8--0", "mtime": 10.0},
    {"tool_name": "gatk4", "tag": "4.5.0.0--0", "mtime": 20.0},
    {"tool_name": "salmon", "tag": "1.10.0--0", "mtime": 10.0},
    {"tool_name": "salmon", "tag": "1.10.0--1", "mtime": 15.0},
    {"tool_name": "salmon", "tag": "1.10.2--0", "mtime": 25.0},
    {"tool_name": "t_coffee", "tag": "11.0.8--0", "mtime": 5.0},
    {"tool_name": "t-coffee", "tag": "13.46.0--0", "mtime": 6.0},
    {"tool_name": "integron_finder", "tag": "2.0.6--0", "mtime": 7.0},
    {"tool_name": "r-seurat", "tag": "5.0.1--0", "mtime": 8.0},
    {"tool_name": "bioconductor-singler", "tag": "2.4.0--0", "mtime": 9.0},
    {"tool_name": "perl-bioperl", "tag": "1.7.8--0", "mtime": 10.0},
    {"tool_name": "r-eggnog", "tag": "1.0--0", "mtime": 11.0},
    {"tool_name": "r-gdtools", "tag": "0.3.7--0", "mtime": 12.0},
    {"tool_name": "r-car", "tag": "3.1--0", "mtime": 13.0},
    {"tool_name": "perl-cgi", "tag": "4.59--0", "mtime": 14.0},
    {"tool_name": "macs3", "tag": "3.0.1--0", "mtime": 15.0},
    {"tool_name": "python-magic", "tag": "0.4.27--0", "mtime": 16.0},
    {"tool_name": "bin", "tag": None, "mtime": 1.0},
]


@pytest.fixture
def built_db(tmp_path: Path) -> Path:
    rsec_path = tmp_path / "rsec_meta.json.gz"
    galaxy_path = tmp_path / "galaxy_singularity_cache.json.gz"
    db_path = tmp_path / "search_index.db"

    with gzip.open(rsec_path, "wt", encoding="utf-8") as f:
        json.dump({"source_commit": "abc123", "entries": RSEC_ENTRIES}, f)
    with gzip.open(galaxy_path, "wt", encoding="utf-8") as f:
        json.dump(
            {"generated_at": "2026-12-04T00:00:00Z", "entries": GALAXY_ENTRIES}, f
        )

    sh_build_index.build_index(
        rsec_path, galaxy_path, db_path, generate_embeddings=False
    )
    return db_path


def test_build_index_writes_index_meta(built_db: Path) -> None:
    conn = sqlite3.connect(built_db)
    got = dict(conn.execute("SELECT key, value FROM index_meta").fetchall())
    conn.close()

    assert got["schema_version"] == "1"
    assert got["rsec_source_commit"] == "abc123"
    assert got["galaxy_generated_at"] == "2026-12-04T00:00:00Z"
    assert got["tool_count"] == "5"
    assert got["embedding_model"] == ""
    assert got["embedding_dim"] == "0"


@pytest.mark.parametrize(
    ("cvmfs_id", "expect_biotools_id"),
    [
        ("gatk", "gatk"),
        ("salmon", "salmon"),
        ("t_coffee", "t_coffee"),
        ("t-coffee", "t-coffee"),
        ("integron_finder", "integron-finder"),
    ],
)
def test_build_index_matches_expected_tools(
    built_db: Path, cvmfs_id: str, expect_biotools_id: str
) -> None:
    conn = sqlite3.connect(built_db)
    row = conn.execute(
        "SELECT biotools_id FROM tools WHERE cvmfs_id = ?", (cvmfs_id,)
    ).fetchone()
    conn.close()

    assert row is not None
    assert row[0] == expect_biotools_id


@pytest.mark.parametrize(
    "cvmfs_id",
    [
        "gatk4",
        "macs3",
        "r-seurat",
        "bioconductor-singler",
        "perl-bioperl",
        "r-eggnog",
        "r-gdtools",
        "r-car",
        "perl-cgi",
        "python-magic",
        "bin",
    ],
)
def test_not_build_index_includes_unmatched_or_prefixed_tools(
    built_db: Path, cvmfs_id: str
) -> None:
    conn = sqlite3.connect(built_db)
    got = conn.execute("SELECT 1 FROM tools WHERE cvmfs_id = ?", (cvmfs_id,)).fetchone()
    conn.close()

    assert got is None


def test_build_index_populates_tool_fields_and_fts5(built_db: Path) -> None:
    conn = sqlite3.connect(built_db)
    got = conn.execute(
        """
        SELECT version_count, citation_count, edam_operations, embedding
        FROM tools
        WHERE cvmfs_id = 'salmon'
        """
    ).fetchone()
    fts_hits = conn.execute(
        "SELECT t.cvmfs_id FROM tools_fts f JOIN tools t ON t.rowid = f.rowid "
        "WHERE tools_fts MATCH '\"salmon\"'"
    ).fetchall()
    conn.close()

    assert got == (2, 6039, "RNA-Seq quantification; Gene expression analysis", None)
    assert fts_hits == [("salmon",)]


def test_cli_require_embeddings_exits_when_unavailable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(sh_build_index, "_embeddings_available", lambda: False)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "shelley-build-index",
            "--require-embeddings",
            "--out",
            str(tmp_path / "search_index.db"),
        ],
    )

    with pytest.raises(SystemExit) as exc:
        sh_build_index.main()
    assert exc.value.code == 1


def test_build_index_sets_world_readable_permissions(built_db: Path) -> None:
    got = built_db.stat().st_mode & 0o777
    expect = 0o644
    assert got == expect


def test_group_cvmfs_entries_counts_only_release_versions() -> None:
    entries = [
        {"tool_name": "trinity", "tag": "2.15.1--h0_0", "mtime": 10.0},
        {"tool_name": "trinity", "tag": "v2.15.1--h1_1", "mtime": 15.0},
        {"tool_name": "trinity", "tag": "2.14.0--h0_0", "mtime": 5.0},
        {"tool_name": "trinity", "tag": "latest", "mtime": 20.0},
        {"tool_name": "trinity", "tag": "broken---2.5.1--0", "mtime": 2.0},
        {"tool_name": "trinity", "tag": "date.2011_11_26--0", "mtime": 1.0},
        {"tool_name": "trinity", "tag": "_1.1--0", "mtime": 1.0},
    ]
    grouped = sh_build_index._group_cvmfs_entries(entries)
    got = grouped["trinity"].version_count
    expect = 2
    assert got == expect


def test_not_group_cvmfs_entries_counts_non_release_only_tool() -> None:
    entries = [
        {"tool_name": "oddtool", "tag": "latest", "mtime": 10.0},
        {"tool_name": "oddtool", "tag": "broken", "mtime": 5.0},
    ]
    grouped = sh_build_index._group_cvmfs_entries(entries)
    got = grouped["oddtool"].version_count
    expect = 0
    assert got == expect


@pytest.mark.parametrize(
    ("query", "expect"),
    [
        ("rnaseq", ['("rna seq" OR "rnaseq" OR "rna sequencing")']),
        ("rna-seq", ['("rna seq" OR "rnaseq" OR "rna sequencing")']),
        ("scrnaseq", ['("single cell" OR "scrnaseq")']),
        ("single-cell", ['("single cell" OR "singlecell")']),
        ("bacterial", ['("bacterial" OR "bacteria")']),
        ("calling", ['"calling"']),
        ("phylogenetics", ['("phylogenetics" OR "phylogeny")']),
        ("annotation", ['"annotation"']),
        ("short-read", ['("short read" OR "shortread")']),
        ("fastqc", ['"fastqc"']),
    ],
)
def test_build_fts_clauses_expands_synonyms_and_hyphens(
    query: str, expect: list[str]
) -> None:
    got = sh_sqlite.build_fts_clauses(sh_sqlite.normalise_query(query))
    assert got == expect


@pytest.mark.parametrize(
    ("query", "expect"),
    [
        ("find best tools for variant calling!", ["variant", "calling"]),
        ("the and of", ["the", "and", "of"]),
        ("", []),
        ("!!! ---", []),
    ],
)
def test_normalise_query_strips_stopwords_and_falls_back(
    query: str, expect: list[str]
) -> None:
    got = sh_sqlite.normalise_query(query)
    assert got == expect


@pytest.mark.parametrize(
    "query",
    [
        "rna-seq",
        "c++",
        '"unclosed',
        "NOT",
        "NEAR",
        "foo:bar^2*",
        "the and of",
    ],
)
def test_sqlite_search_handles_fts5_special_characters(
    built_db: Path, query: str
) -> None:
    index = sh_sqlite.SqliteSearchIndex(built_db)
    try:
        got = index.search(query)
        assert isinstance(got, list)
    finally:
        index.close()


def test_sqlite_search_ranks_multi_concept_above_single_concept(tmp_path: Path) -> None:
    rsec_path = tmp_path / "rsec.json.gz"
    galaxy_path = tmp_path / "galaxy.json.gz"
    db_path = tmp_path / "search.db"

    rsec_entries = [
        {
            "id": "multiqc",
            "name": "MultiQC",
            "description": "Aggregate genomics quality control reports",
            "edam-operations": ["Quality control"],
            "edam-topics": ["Genomics"],
            "citation_count": 500,
        },
        {
            "id": "fastp",
            "name": "fastp",
            "description": "Ultra-fast FASTQ quality preprocessing",
            "edam-operations": ["Quality control"],
            "edam-topics": ["Sequencing"],
            "citation_count": 20000,
        },
    ]
    galaxy_entries = [
        {"tool_name": "multiqc", "tag": "1.21--0", "mtime": 1.0},
        {"tool_name": "fastp", "tag": "0.23.4--0", "mtime": 1.0},
    ]
    with gzip.open(rsec_path, "wt", encoding="utf-8") as f:
        json.dump({"source_commit": "test", "entries": rsec_entries}, f)
    with gzip.open(galaxy_path, "wt", encoding="utf-8") as f:
        json.dump({"generated_at": "test", "entries": galaxy_entries}, f)

    sh_build_index.build_index(
        rsec_path, galaxy_path, db_path, generate_embeddings=False
    )
    index = sh_sqlite.SqliteSearchIndex(db_path)
    try:
        got = [hit.cvmfs_id for hit in index.search("genomics quality")]
        expect = ["multiqc", "fastp"]
        assert got == expect
    finally:
        index.close()


def test_sqlite_search_citation_breaks_bm25_ties(tmp_path: Path) -> None:
    rsec_path = tmp_path / "rsec.json.gz"
    galaxy_path = tmp_path / "galaxy.json.gz"
    db_path = tmp_path / "search.db"

    rsec_entries = [
        {
            "id": "tool-a",
            "name": "AlphaAlign",
            "description": "Sequence alignment utility",
            "edam-operations": ["Sequence alignment"],
            "edam-topics": ["Genomics"],
            "citation_count": 10,
        },
        {
            "id": "tool-b",
            "name": "BetaAlign",
            "description": "Sequence alignment utility",
            "edam-operations": ["Sequence alignment"],
            "edam-topics": ["Genomics"],
            "citation_count": 5000,
        },
    ]
    galaxy_entries = [
        {"tool_name": "tool-a", "tag": "1.0--0", "mtime": 1.0},
        {"tool_name": "tool-b", "tag": "1.0--0", "mtime": 1.0},
    ]
    with gzip.open(rsec_path, "wt", encoding="utf-8") as f:
        json.dump({"source_commit": "test", "entries": rsec_entries}, f)
    with gzip.open(galaxy_path, "wt", encoding="utf-8") as f:
        json.dump({"generated_at": "test", "entries": galaxy_entries}, f)

    sh_build_index.build_index(
        rsec_path, galaxy_path, db_path, generate_embeddings=False
    )
    index = sh_sqlite.SqliteSearchIndex(db_path)
    try:
        got = [hit.cvmfs_id for hit in index.search("sequence alignment")]
        expect = ["tool-b", "tool-a"]
        assert got == expect
    finally:
        index.close()


def test_sqlite_search_is_deterministic_and_respects_limit(built_db: Path) -> None:
    index = sh_sqlite.SqliteSearchIndex(built_db)
    try:
        runs = [
            [h.cvmfs_id for h in index.search("rna-seq", limit=5)] for _ in range(10)
        ]
        assert all(run == runs[0] for run in runs)
        assert len(index.search("rna-seq", limit=1)) == 1
    finally:
        index.close()


@pytest.mark.parametrize(
    ("query", "expect"),
    [
        ("salmon", "salmon"),
        ("Salmon", "salmon"),
        ("gatk", "gatk"),
        ("GATK", "gatk"),
        ("integron-finder", "integron_finder"),
        ("integron_finder", "integron_finder"),
    ],
)
def test_lookup_tool_resolves_cvmfs_biotools_name_and_separator(
    built_db: Path, query: str, expect: str
) -> None:
    index = sh_sqlite.SqliteSearchIndex(built_db)
    try:
        got = index.lookup_tool(query)
        assert got is not None
        assert got.cvmfs_id == expect
    finally:
        index.close()


@pytest.mark.parametrize("query", ["nonexistent-tool", "", "   "])
def test_not_lookup_tool_finds_unknown(built_db: Path, query: str) -> None:
    index = sh_sqlite.SqliteSearchIndex(built_db)
    try:
        got = index.lookup_tool(query)
        assert got is None
    finally:
        index.close()


@pytest.mark.parametrize("method", ["search", "lookup_tool", "suggest"])
def test_sqlite_missing_db_raises_file_not_found(tmp_path: Path, method: str) -> None:
    index = sh_sqlite.SqliteSearchIndex(tmp_path / "missing.db")
    with pytest.raises(FileNotFoundError):
        getattr(index, method)("salmon")


def test_lookup_tool_breaks_name_lower_ties_by_citations_and_id(
    tmp_path: Path,
) -> None:
    rsec_path = tmp_path / "rsec_ties.json.gz"
    galaxy_path = tmp_path / "galaxy_ties.json.gz"
    db_path = tmp_path / "search_ties.db"

    rsec_entries = [
        {
            "id": "star-low",
            "name": "STAR",
            "description": "Less-cited STAR",
            "citation_count": 5,
        },
        {
            "id": "star-high",
            "name": "STAR",
            "description": "Canonical STAR",
            "citation_count": 10000,
        },
        {
            "id": "dup-b",
            "name": "DupTool",
            "description": "B",
            "citation_count": 0,
        },
        {
            "id": "dup-a",
            "name": "DupTool",
            "description": "A",
            "citation_count": 0,
        },
    ]
    galaxy_entries = [
        {"tool_name": e["id"], "tag": "1.0--0", "mtime": 1.0} for e in rsec_entries
    ]
    with gzip.open(rsec_path, "wt", encoding="utf-8") as f:
        json.dump({"source_commit": "test", "entries": rsec_entries}, f)
    with gzip.open(galaxy_path, "wt", encoding="utf-8") as f:
        json.dump({"generated_at": "test", "entries": galaxy_entries}, f)

    sh_build_index.build_index(
        rsec_path, galaxy_path, db_path, generate_embeddings=False
    )
    index = sh_sqlite.SqliteSearchIndex(db_path)
    try:
        star = index.lookup_tool("star")
        dup = index.lookup_tool("duptool")
        assert star is not None
        assert star.cvmfs_id == "star-high"
        assert dup is not None
        assert dup.cvmfs_id == "dup-a"
    finally:
        index.close()


@pytest.mark.parametrize(
    ("query", "expect_id"),
    [
        ("salmn", "salmon"),
        ("integron-findr", "integron_finder"),
        ("t_coffe", "t_coffee"),
    ],
)
def test_suggest_returns_deduplicated_close_matches(
    built_db: Path, query: str, expect_id: str
) -> None:
    index = sh_sqlite.SqliteSearchIndex(built_db)
    try:
        got = index.suggest(query)
        ids = [cid for cid, _ in got]
        assert expect_id in ids
        assert len(ids) == len(set(ids))
    finally:
        index.close()


@pytest.mark.parametrize("query", ["zzzzzzzzzz", "", "   "])
def test_not_suggest_matches_unrelated_or_empty_query(
    built_db: Path, query: str
) -> None:
    index = sh_sqlite.SqliteSearchIndex(built_db)
    try:
        got = index.suggest(query)
        assert got == ()
    finally:
        index.close()


def test_version_count_boosts_zero_citation_tool_in_lexical_search(
    tmp_path: Path,
) -> None:
    rsec_path = tmp_path / "rsec_ver.json.gz"
    galaxy_path = tmp_path / "galaxy_ver.json.gz"
    db_path = tmp_path / "search_ver.db"

    rsec_entries = [
        {
            "id": "tool-few",
            "name": "ToolFew",
            "description": "Variant calling utility for sequencing data",
            "edam-operations": ["Variant calling"],
            "edam-topics": ["Genomics"],
            "citation_count": 0,
        },
        {
            "id": "tool-many",
            "name": "ToolMany",
            "description": "Variant calling utility for sequencing data",
            "edam-operations": ["Variant calling"],
            "edam-topics": ["Genomics"],
            "citation_count": 0,
        },
    ]
    galaxy_entries = [
        {"tool_name": "tool-few", "tag": "1.0--0", "mtime": 1.0},
        *[
            {"tool_name": "tool-many", "tag": f"1.{i}--0", "mtime": float(i + 1)}
            for i in range(20)
        ],
    ]
    with gzip.open(rsec_path, "wt", encoding="utf-8") as f:
        json.dump({"source_commit": "test", "entries": rsec_entries}, f)
    with gzip.open(galaxy_path, "wt", encoding="utf-8") as f:
        json.dump({"generated_at": "test", "entries": galaxy_entries}, f)

    sh_build_index.build_index(
        rsec_path, galaxy_path, db_path, generate_embeddings=False
    )
    index = sh_sqlite.SqliteSearchIndex(db_path)
    try:
        got = [h.cvmfs_id for h in index.search("variant calling", limit=5)]
        expect = ["tool-many", "tool-few"]
        assert got == expect
    finally:
        index.close()


def test_sqlite_search_apply_popularity_adds_citation_and_version_boost(
    built_db: Path,
) -> None:
    index = sh_sqlite.SqliteSearchIndex(built_db)
    try:
        with_pop = index.search("salmon", limit=5, apply_popularity=True)
        without_pop = index.search("salmon", limit=5, apply_popularity=False)
    finally:
        index.close()

    assert with_pop[0].cvmfs_id == "salmon"
    assert without_pop[0].cvmfs_id == "salmon"
    assert without_pop[0].score == pytest.approx(1.0, abs=1e-6)
    assert with_pop[0].score > 1.0


def test_lexical_config_overrides_scoring_on_init_and_per_call(
    built_db: Path,
) -> None:
    init_cfg = sh_sqlite.LexicalConfig(citation_weight=0.5, version_weight=0.0)
    call_cfg = sh_sqlite.LexicalConfig(
        bm25_weights=(1.0, 1.0, 1.0, 1.0, 1.0),
        coverage_exp=0.0,
        citation_weight=0.0,
        version_weight=0.0,
    )
    index = sh_sqlite.SqliteSearchIndex(built_db, config=init_cfg)
    try:
        from_init = index.search("salmon", limit=5)
        from_call = index.search("salmon", limit=5, config=call_cfg)
    finally:
        index.close()

    expect_init = 1.0 + 0.5 * math.log10(1 + 6039)
    assert from_init[0].cvmfs_id == "salmon"
    assert from_init[0].score == pytest.approx(expect_init, rel=1e-6)
    assert from_call[0].cvmfs_id == "salmon"
    assert from_call[0].score == pytest.approx(1.0, abs=1e-6)
    assert index.config == init_cfg


@pytest.mark.parametrize(
    "bad_weights",
    [
        (10.0, 3.0, 4.5),
        (10.0, 3.0, 4.5, 3.5, float("nan")),
        (10.0, 3.0, 4.5, 3.5, float("inf")),
    ],
)
def test_not_lexical_config_accepts_invalid_bm25_weights(
    bad_weights: Any,
) -> None:
    with pytest.raises(ValueError, match="bm25_weights"):
        sh_sqlite.LexicalConfig(bm25_weights=bad_weights)
