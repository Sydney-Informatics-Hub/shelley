"""Tests for shelley.scripts.build_search_index (schema, ID matching, CLI)."""

import gzip
import json
import math
import sqlite3
import struct
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from shelley.scripts import build_search_index as sh_build_index
from shelley.search import embeddings as sh_embeddings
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


def _write_vector_db(tmp_path: Path) -> Path:
    rsec_path = tmp_path / "rsec_vec.json.gz"
    galaxy_path = tmp_path / "galaxy_vec.json.gz"
    db_path = tmp_path / "search_vec.db"

    rsec_entries = [
        {
            "id": "alpha",
            "name": "Alpha",
            "description": "RNA-seq alignment tool",
            "edam-operations": ["Sequence alignment"],
            "edam-topics": ["RNA-Seq"],
            "citation_count": 1000,
        },
        {
            "id": "beta",
            "name": "Beta",
            "description": "RNA-seq alignment tool",
            "edam-operations": ["Sequence alignment"],
            "edam-topics": ["RNA-Seq"],
            "citation_count": 10,
        },
        {
            "id": "gamma",
            "name": "Gamma",
            "description": "Transcriptome explorer",
            "edam-operations": ["Visualization"],
            "edam-topics": ["Transcriptomics"],
            "citation_count": 500,
        },
    ]
    galaxy_entries = [
        {"tool_name": "alpha", "tag": "1.0--0", "mtime": 1.0},
        {"tool_name": "beta", "tag": "1.0--0", "mtime": 1.0},
        {"tool_name": "gamma", "tag": "1.0--0", "mtime": 1.0},
    ]
    with gzip.open(rsec_path, "wt", encoding="utf-8") as f:
        json.dump({"source_commit": "test", "entries": rsec_entries}, f)
    with gzip.open(galaxy_path, "wt", encoding="utf-8") as f:
        json.dump({"generated_at": "test", "entries": galaxy_entries}, f)

    sh_build_index.build_index(
        rsec_path, galaxy_path, db_path, generate_embeddings=False
    )
    vectors = {
        "alpha": struct.pack("<4e", 0.9, 0.43588989, 0.0, 0.0),
        "beta": struct.pack("<4e", 0.9, 0.43588989, 0.0, 0.0),
        "gamma": struct.pack("<4e", 1.0, 0.0, 0.0, 0.0),
    }
    conn = sqlite3.connect(db_path)
    for cvmfs_id, blob in vectors.items():
        conn.execute(
            "UPDATE tools SET embedding = ? WHERE cvmfs_id = ?", (blob, cvmfs_id)
        )
    conn.commit()
    conn.close()
    return db_path


@pytest.mark.parametrize("with_onnx", [True, False])
def test_resolve_model_cache_prefers_env_var(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, with_onnx: bool
) -> None:
    env_dir = tmp_path / "env_cache"
    env_dir.mkdir()
    if with_onnx:
        (env_dir / "model.onnx").write_bytes(b"onnx")
    monkeypatch.setenv("SHELLEY_MODEL_CACHE_DIR", str(env_dir))

    got = sh_embeddings.resolve_model_cache(system_dir=tmp_path / "missing_sys")
    expect = (env_dir, with_onnx)
    assert got == expect


def test_resolve_model_cache_uses_populated_system_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("SHELLEY_MODEL_CACHE_DIR", raising=False)
    sys_dir = tmp_path / "opt_models"
    (sys_dir / "sub").mkdir(parents=True)
    (sys_dir / "sub" / "model_optimized.onnx").write_bytes(b"onnx")

    got = sh_embeddings.resolve_model_cache(system_dir=sys_dir)
    expect = (sys_dir, True)
    assert got == expect


def test_not_resolve_model_cache_uses_unpopulated_system_dir_or_tmp(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("SHELLEY_MODEL_CACHE_DIR", raising=False)
    fake_home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(fake_home))
    empty_sys = tmp_path / "empty_sys"
    empty_sys.mkdir()

    got = sh_embeddings.resolve_model_cache(system_dir=empty_sys)
    expect = (fake_home / ".cache" / "shelley" / "fastembed", False)
    assert got == expect
    assert got[0] != Path("/tmp/fastembed_cache")


def test_hybrid_search_falls_back_to_lexical_when_null_embeddings(
    built_db: Path,
) -> None:
    engine = sh_embeddings.HybridSearchEngine(
        db_path=built_db,
        embed_fn=lambda _: [1.0, 0.0, 0.0, 0.0],
    )
    try:
        got = [h.cvmfs_id for h in engine.search("rna-seq")]
        assert engine.last_mode == "lexical"
        assert "salmon" in got
    finally:
        engine.close()


def test_hybrid_search_falls_back_to_lexical_when_unavailable_or_embed_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    vec_db = _write_vector_db(tmp_path)

    monkeypatch.setattr(sh_embeddings, "embeddings_available", lambda: False)
    no_ml_engine = sh_embeddings.HybridSearchEngine(db_path=vec_db)
    try:
        got_no_ml = [h.cvmfs_id for h in no_ml_engine.search("alignment")]
        assert no_ml_engine.last_mode == "lexical"
        assert got_no_ml == ["alpha", "beta"]
    finally:
        no_ml_engine.close()

    def failing_embed(_: str) -> list[float]:
        raise RuntimeError("offline")

    failing_engine = sh_embeddings.HybridSearchEngine(
        db_path=vec_db, embed_fn=failing_embed
    )
    try:
        got_err = [h.cvmfs_id for h in failing_engine.search("alignment")]
        assert failing_engine.last_mode == "lexical"
        assert got_err == ["alpha", "beta"]
    finally:
        failing_engine.close()


def test_hybrid_search_fuses_rrf_and_citation_boost(tmp_path: Path) -> None:
    vec_db = _write_vector_db(tmp_path)
    engine = sh_embeddings.HybridSearchEngine(
        db_path=vec_db,
        embed_fn=lambda _: [1.0, 0.0, 0.0, 0.0],
    )
    try:
        hits = engine.search("alignment", limit=5)
        assert engine.last_mode == "hybrid"
        got_ids = [h.cvmfs_id for h in hits]
        assert got_ids == ["alpha", "beta", "gamma"]

        expect_alpha = (1.0 / (25 + 1) + 1.0 / (25 + 2)) * (
            1.0 + 0.30 * math.log10(1 + 1000) + 0.35 * math.log10(1 + 1)
        )
        expect_gamma = (1.0 / (25 + 1)) * (
            1.0 + 0.30 * math.log10(1 + 500) + 0.35 * math.log10(1 + 1)
        )
        assert hits[0].score == pytest.approx(expect_alpha, rel=1e-6)
        assert hits[2].score == pytest.approx(expect_gamma, rel=1e-6)
    finally:
        engine.close()


def _write_version_tiebreak_db(tmp_path: Path) -> Path:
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
    vec = struct.pack("<4e", 1.0, 0.0, 0.0, 0.0)
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE tools SET embedding = ?", (vec,))
    conn.commit()
    conn.close()
    return db_path


def test_version_count_boosts_zero_citation_tool_in_lexical_and_hybrid(
    tmp_path: Path,
) -> None:
    db_path = _write_version_tiebreak_db(tmp_path)
    lex = sh_sqlite.SqliteSearchIndex(db_path)
    hyb = sh_embeddings.HybridSearchEngine(
        db_path=db_path, embed_fn=lambda _: [1.0, 0.0, 0.0, 0.0]
    )
    try:
        got_lex = [h.cvmfs_id for h in lex.search("variant calling", limit=5)]
        got_hyb = [h.cvmfs_id for h in hyb.search("variant calling", limit=5)]
        expect = ["tool-many", "tool-few"]
        assert got_lex == expect
        assert got_hyb == expect
    finally:
        lex.close()
        hyb.close()


def test_not_version_count_overrides_high_citation_when_versions_equal(
    tmp_path: Path,
) -> None:
    vec_db = _write_vector_db(tmp_path)
    lex = sh_sqlite.SqliteSearchIndex(vec_db)
    hyb = sh_embeddings.HybridSearchEngine(
        db_path=vec_db, embed_fn=lambda _: [1.0, 0.0, 0.0, 0.0]
    )
    try:
        got_lex = [h.cvmfs_id for h in lex.search("alignment", limit=5)]
        got_hyb = [h.cvmfs_id for h in hyb.search("alignment", limit=5)]
        assert got_lex == ["alpha", "beta"]
        assert got_hyb[:2] == ["alpha", "beta"]
    finally:
        lex.close()
        hyb.close()


def test_warm_models_raises_when_embeddings_unavailable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(sh_embeddings, "embeddings_available", lambda: False)
    with pytest.raises(RuntimeError, match=r"shelley\[embeddings\]"):
        sh_embeddings.warm_models(cache_dir=tmp_path / "models")


def test_resolve_model_cache_sets_local_files_only_for_populated_user_cache(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("SHELLEY_MODEL_CACHE_DIR", raising=False)
    fake_home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(fake_home))
    user_dir = fake_home / ".cache" / "shelley" / "fastembed"
    user_dir.mkdir(parents=True)
    (user_dir / "model.onnx").write_bytes(b"onnx")

    got = sh_embeddings.resolve_model_cache(system_dir=tmp_path / "absent")
    expect = (user_dir, True)
    assert got == expect


def test_compute_embeddings_preserves_row_order_when_length_sorted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pytest.importorskip("numpy")

    class FakeTextEmbedding:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def embed(self, texts: list[str], batch_size: int = 16) -> list[list[float]]:
            assert batch_size == 16
            return [[float(len(t)), 1.0, 0.0, 0.0] for t in texts]

    monkeypatch.setitem(
        sys.modules,
        "fastembed",
        types.SimpleNamespace(TextEmbedding=FakeTextEmbedding),
    )
    monkeypatch.setenv("SHELLEY_MODEL_CACHE_DIR", str(tmp_path))

    rows = [
        sh_build_index.IndexedToolRow(
            cvmfs_id="long-tool",
            biotools_id="long-tool",
            name="LongTool",
            name_lower="longtool",
            description="x" * 100,
            homepage="",
            license="",
            edam_operations="",
            edam_topics="",
            edam_inputs="",
            edam_outputs="",
            version_count=1,
            citation_count=0,
            latest_mtime=0.0,
        ),
        sh_build_index.IndexedToolRow(
            cvmfs_id="med-tool",
            biotools_id="med-tool",
            name="MedTool",
            name_lower="medtool",
            description="y" * 20,
            homepage="",
            license="",
            edam_operations="",
            edam_topics="",
            edam_inputs="",
            edam_outputs="",
            version_count=1,
            citation_count=0,
            latest_mtime=0.0,
        ),
        sh_build_index.IndexedToolRow(
            cvmfs_id="short-tool",
            biotools_id="short-tool",
            name="S",
            name_lower="s",
            description="z",
            homepage="",
            license="",
            edam_operations="",
            edam_topics="",
            edam_inputs="",
            edam_outputs="",
            version_count=1,
            citation_count=0,
            latest_mtime=0.0,
        ),
    ]
    blobs = sh_build_index._compute_embeddings(rows)
    assert len(blobs) == 3
    vals = [struct.unpack("<4e", b)[1] for b in blobs]
    assert vals[0] < vals[1] < vals[2]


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


def test_hybrid_search_does_not_apply_popularity_in_lexical_stage(
    built_db: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = sqlite3.connect(built_db)
    blob = struct.pack("<4e", 1.0, 0.0, 0.0, 0.0)
    conn.execute("UPDATE tools SET embedding = ?", (blob,))
    conn.commit()
    conn.close()

    index = sh_sqlite.SqliteSearchIndex(built_db)
    seen_apply_popularity: list[bool] = []
    real_search = index.search

    def recording_search(
        query: str,
        limit: int | None = None,
        *,
        apply_popularity: bool = True,
    ) -> list[sh_sqlite.SearchHit]:
        seen_apply_popularity.append(apply_popularity)
        return real_search(query, limit=limit, apply_popularity=apply_popularity)

    monkeypatch.setattr(index, "search", recording_search)
    engine = sh_embeddings.HybridSearchEngine(
        lexical=index, embed_fn=lambda _: [1.0, 0.0, 0.0, 0.0]
    )
    try:
        hits = engine.search("salmon", limit=5)
        assert hits
        assert engine.last_mode == "hybrid"
    finally:
        engine.close()

    got = seen_apply_popularity
    expect = [False]
    assert got == expect


def test_hybrid_search_returns_empty_below_similarity_threshold(tmp_path: Path) -> None:
    vec_db = _write_vector_db(tmp_path)
    engine = sh_embeddings.HybridSearchEngine(
        db_path=vec_db,
        embed_fn=lambda _: [0.0, 0.0, 1.0, 0.0],
    )
    try:
        got = engine.search("zzznonexistentgibberish", limit=5)
        assert engine.last_mode == "hybrid"
        assert got == []
    finally:
        engine.close()


def test_not_hybrid_search_drops_semantic_hit_at_or_above_threshold(
    tmp_path: Path,
) -> None:
    vec_db = _write_vector_db(tmp_path)
    engine = sh_embeddings.HybridSearchEngine(
        db_path=vec_db,
        embed_fn=lambda _: [0.75, 0.0, math.sqrt(1.0 - 0.75**2), 0.0],
    )
    try:
        got = [h.cvmfs_id for h in engine.search("zzznonexistentgibberish", limit=5)]
        assert engine.last_mode == "hybrid"
        expect = ["gamma"]
        assert got == expect
    finally:
        engine.close()


def test_hybrid_search_respects_lexical_and_semantic_weights(tmp_path: Path) -> None:
    vec_db = _write_vector_db(tmp_path)
    engine = sh_embeddings.HybridSearchEngine(
        db_path=vec_db,
        embed_fn=lambda _: [1.0, 0.0, 0.0, 0.0],
        lexical_weight=2.0,
        semantic_weight=0.5,
    )
    try:
        hits = engine.search("alignment", limit=5)
        expect_alpha = (2.0 / (25 + 1) + 0.5 / (25 + 2)) * (
            1.0 + 0.30 * math.log10(1 + 1000) + 0.35 * math.log10(1 + 1)
        )
        assert hits[0].cvmfs_id == "alpha"
        assert hits[0].score == pytest.approx(expect_alpha, rel=1e-6)
    finally:
        engine.close()


def test_hybrid_semantic_tiebreak_uses_rounded_sim_and_cvmfs_id(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "tiebreak.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(sh_build_index._SCHEMA_SQL)
    vec = struct.pack("<4e", 1.0, 0.0, 0.0, 0.0)
    # Insert z-tool at rowid 1 and a-tool at rowid 2 (reverse alphabetical)
    for cid in ("z-tool", "a-tool"):
        conn.execute(
            """
            INSERT INTO tools (
                cvmfs_id, biotools_id, name, name_lower, description,
                homepage, license, edam_operations, edam_topics,
                edam_inputs, edam_outputs, version_count, citation_count,
                latest_mtime, embedding
            ) VALUES (?, ?, ?, ?, ?, '', '', '', '', '', '', 1, 0, 0.0, ?)
            """,
            (cid, cid, cid, cid, "tool", vec),
        )
    conn.execute("INSERT INTO tools_fts(tools_fts) VALUES('rebuild')")
    conn.commit()
    conn.close()

    engine = sh_embeddings.HybridSearchEngine(
        db_path=db_path,
        embed_fn=lambda _: [1.0, 0.0, 0.0, 0.0],
    )
    try:
        hits = engine.search("unmatchedquery", limit=5)
        got = [h.cvmfs_id for h in hits]
        expect = ["a-tool", "z-tool"]
        assert got == expect
    finally:
        engine.close()


def test_hybrid_embed_query_uses_query_embed_when_available(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[str] = []

    class FakeTextEmbedding:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def query_embed(self, texts: list[str]) -> list[list[float]]:
            calls.append(f"query_embed:{texts[0]}")
            return [[1.0, 0.0, 0.0, 0.0]]

        def embed(self, texts: list[str]) -> list[list[float]]:
            calls.append(f"embed:{texts[0]}")
            return [[0.0, 1.0, 0.0, 0.0]]

    monkeypatch.setitem(
        sys.modules,
        "fastembed",
        types.SimpleNamespace(TextEmbedding=FakeTextEmbedding),
    )
    monkeypatch.setenv("SHELLEY_MODEL_CACHE_DIR", str(tmp_path))

    engine = sh_embeddings.HybridSearchEngine(db_path=tmp_path / "unused.db")
    got_vec = engine._embed_query("align rnaseq reads")
    assert got_vec == [1.0, 0.0, 0.0, 0.0]
    assert calls == ["query_embed:align rnaseq reads"]


def test_not_hybrid_embed_query_fails_when_query_embed_absent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[str] = []

    class LegacyTextEmbedding:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def embed(self, texts: list[str]) -> list[list[float]]:
            calls.append(f"embed:{texts[0]}")
            return [[1.0, 0.0, 0.0, 0.0]]

    monkeypatch.setitem(
        sys.modules,
        "fastembed",
        types.SimpleNamespace(TextEmbedding=LegacyTextEmbedding),
    )
    monkeypatch.setenv("SHELLEY_MODEL_CACHE_DIR", str(tmp_path))

    engine = sh_embeddings.HybridSearchEngine(db_path=tmp_path / "unused.db")
    got_vec = engine._embed_query("align rnaseq reads")
    assert got_vec == [1.0, 0.0, 0.0, 0.0]
    assert calls == ["embed:align rnaseq reads"]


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


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"rrf_k": 0}, "rrf_k"),
        ({"rrf_k": -5}, "rrf_k"),
        ({"candidate_pool": 0}, "candidate_pool"),
    ],
)
def test_not_hybrid_config_accepts_non_positive_limits(
    kwargs: dict[str, Any], match: str
) -> None:
    with pytest.raises(ValueError, match=match):
        sh_embeddings.HybridConfig(**kwargs)


def test_rank_semantic_supports_full_corpus_and_similarity_threshold(
    tmp_path: Path,
) -> None:
    vec_db = _write_vector_db(tmp_path)
    engine = sh_embeddings.HybridSearchEngine(
        db_path=vec_db,
        embed_fn=lambda _: [0.0, 0.0, 1.0, 0.0],
    )
    try:
        filtered = engine.rank_semantic("alignment")
        full = engine.rank_semantic("alignment", limit=None, min_similarity=-math.inf)
    finally:
        engine.close()

    assert filtered == []
    assert [h.cvmfs_id for h in full] == ["alpha", "beta", "gamma"]
    assert all(h.score == pytest.approx(0.0, abs=1e-6) for h in full)


def test_fuse_rrf_matches_hybrid_engine_search_and_respects_config(
    tmp_path: Path,
) -> None:
    vec_db = _write_vector_db(tmp_path)
    cfg = sh_embeddings.HybridConfig(
        rrf_k=10,
        lexical_weight=1.5,
        semantic_weight=0.5,
        citation_beta=0.2,
        version_gamma=0.1,
    )
    engine = sh_embeddings.HybridSearchEngine(
        db_path=vec_db,
        embed_fn=lambda _: [1.0, 0.0, 0.0, 0.0],
    )
    try:
        via_search = engine.search("alignment", limit=5, config=cfg)
        lex_hits = engine.lexical.search(
            "alignment", limit=None, apply_popularity=False, config=cfg.lexical
        )
        sem_hits = engine.rank_semantic(
            "alignment", limit=None, min_similarity=-math.inf
        )
        via_fuse = sh_embeddings.fuse_rrf(lex_hits, sem_hits, config=cfg, limit=5)
    finally:
        engine.close()

    got = [(h.cvmfs_id, round(h.score, 6)) for h in via_fuse]
    expect = [(h.cvmfs_id, round(h.score, 6)) for h in via_search]
    assert got == expect
    assert engine.config == sh_embeddings.HybridConfig()


def test_not_fuse_rrf_returns_hits_below_min_similarity(tmp_path: Path) -> None:
    vec_db = _write_vector_db(tmp_path)
    engine = sh_embeddings.HybridSearchEngine(
        db_path=vec_db,
        embed_fn=lambda _: [0.0, 0.0, 1.0, 0.0],
    )
    try:
        sem_hits = engine.rank_semantic(
            "zzznonexistent", limit=None, min_similarity=-math.inf
        )
        got = sh_embeddings.fuse_rrf([], sem_hits, limit=5)
    finally:
        engine.close()

    assert len(sem_hits) == 3
    assert got == []


def test_fuse_rrf_handles_empty_pools_and_limit(tmp_path: Path) -> None:
    assert sh_embeddings.fuse_rrf([], [], limit=5) == []

    vec_db = _write_vector_db(tmp_path)
    engine = sh_embeddings.HybridSearchEngine(
        db_path=vec_db,
        embed_fn=lambda _: [1.0, 0.0, 0.0, 0.0],
    )
    try:
        lex_hits = engine.lexical.search(
            "alignment", limit=None, apply_popularity=False
        )
        sem_hits = engine.rank_semantic("alignment", limit=None)
        got = sh_embeddings.fuse_rrf(lex_hits, sem_hits, limit=1)
    finally:
        engine.close()

    assert [h.cvmfs_id for h in got] == ["alpha"]


def test_hybrid_embed_query_respects_use_query_embed_false(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[str] = []

    class FakeTextEmbedding:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def query_embed(self, texts: list[str]) -> list[list[float]]:
            calls.append(f"query_embed:{texts[0]}")
            return [[1.0, 0.0, 0.0, 0.0]]

        def embed(self, texts: list[str]) -> list[list[float]]:
            calls.append(f"embed:{texts[0]}")
            return [[0.0, 1.0, 0.0, 0.0]]

    monkeypatch.setitem(
        sys.modules,
        "fastembed",
        types.SimpleNamespace(TextEmbedding=FakeTextEmbedding),
    )
    monkeypatch.setenv("SHELLEY_MODEL_CACHE_DIR", str(tmp_path))

    cfg = sh_embeddings.HybridConfig(use_query_embed=False)
    engine = sh_embeddings.HybridSearchEngine(
        db_path=tmp_path / "unused.db", config=cfg
    )
    got_vec = engine._embed_query("align rnaseq reads")
    assert got_vec == [0.0, 1.0, 0.0, 0.0]
    assert calls == ["embed:align rnaseq reads"]


def test_fuse_rrf_keeps_mid_similarity_semantic_hit_when_lexical_matches(
    tmp_path: Path,
) -> None:
    vec_db = _write_vector_db(tmp_path)
    mid_vec = [0.65, 0.0, math.sqrt(1.0 - 0.65**2), 0.0]
    engine = sh_embeddings.HybridSearchEngine(
        db_path=vec_db, embed_fn=lambda _: mid_vec
    )
    try:
        lex_hits = engine.lexical.search(
            "alignment", limit=None, apply_popularity=False
        )
        sem_hits = engine.rank_semantic(
            "alignment", limit=None, min_similarity=-math.inf
        )
        via_fuse = sh_embeddings.fuse_rrf(lex_hits, sem_hits, limit=5)
        via_search = engine.search("alignment", limit=5)
    finally:
        engine.close()

    assert [h.cvmfs_id for h in via_fuse] == ["alpha", "beta", "gamma"]
    assert [h.cvmfs_id for h in via_search] == ["alpha", "beta", "gamma"]


def test_not_fuse_rrf_returns_semantic_hit_below_semantic_only_floor(
    tmp_path: Path,
) -> None:
    vec_db = _write_vector_db(tmp_path)
    mid_vec = [0.65, 0.0, math.sqrt(1.0 - 0.65**2), 0.0]
    high_vec = [0.75, 0.0, math.sqrt(1.0 - 0.75**2), 0.0]

    engine_mid = sh_embeddings.HybridSearchEngine(
        db_path=vec_db, embed_fn=lambda _: mid_vec
    )
    engine_high = sh_embeddings.HybridSearchEngine(
        db_path=vec_db, embed_fn=lambda _: high_vec
    )
    try:
        sem_mid = engine_mid.rank_semantic(
            "zzznonexistent", limit=None, min_similarity=-math.inf
        )
        assert sem_mid[0].score == pytest.approx(0.65, abs=1e-4)
        assert sh_embeddings.fuse_rrf([], sem_mid, limit=5) == []
        assert engine_mid.search("zzznonexistent", limit=5) == []

        sem_high = engine_high.rank_semantic(
            "zzznonexistent", limit=None, min_similarity=-math.inf
        )
        assert [h.cvmfs_id for h in sh_embeddings.fuse_rrf([], sem_high, limit=5)] == [
            "gamma"
        ]
        assert [h.cvmfs_id for h in engine_high.search("zzznonexistent", limit=5)] == [
            "gamma"
        ]
        strict_cfg = sh_embeddings.HybridConfig(min_similarity=0.80)
        assert sh_embeddings.fuse_rrf([], sem_high, config=strict_cfg, limit=5) == []
        assert engine_high.search("zzznonexistent", limit=5, config=strict_cfg) == []
    finally:
        engine_mid.close()
        engine_high.close()
