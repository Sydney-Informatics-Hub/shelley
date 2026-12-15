"""Lexical search relevance, keyword narrowing, determinism, and latency tests."""

import gzip
import json
import sqlite3
import struct
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from shelley.scripts import build_search_index as sh_build_index
from shelley.search import embeddings as sh_embeddings
from shelley.search import sqlite_source as sh_sqlite

BENCHMARK_RSEC = [
    {
        "id": "multiqc",
        "name": "MultiQC",
        "description": "Aggregate bioinformatics genomics quality control reports",
        "edam-operations": ["Quality control"],
        "edam-topics": ["Genomics"],
        "citation_count": 4000,
    },
    {
        "id": "quast",
        "name": "QUAST",
        "description": "Quality assessment tool for genome assemblies in genomics",
        "edam-operations": ["Quality control"],
        "edam-topics": ["Genomics"],
        "citation_count": 5000,
    },
    {
        "id": "busco",
        "name": "BUSCO",
        "description": "Assessing genome assembly and genomics completeness quality",
        "edam-operations": ["Quality control"],
        "edam-topics": ["Genomics"],
        "citation_count": 7000,
    },
    {
        "id": "fastp",
        "name": "fastp",
        "description": "Ultra-fast all-in-one FASTQ quality preprocessing",
        "edam-operations": ["Quality control"],
        "edam-topics": ["Sequencing"],
        "citation_count": 20000,
    },
    {
        "id": "flye",
        "name": "Flye",
        "description": "De novo assembler for single-molecule bacterial genome reads",
        "edam-operations": ["Genome assembly"],
        "edam-topics": ["Microbiology"],
        "citation_count": 3000,
    },
    {
        "id": "canu",
        "name": "Canu",
        "description": "Assemble bacterial and eukaryotic genomes from long reads",
        "edam-operations": ["Genome assembly"],
        "edam-topics": ["Genomics"],
        "citation_count": 4500,
    },
    {
        "id": "unicycler",
        "name": "Unicycler",
        "description": "Hybrid assembly pipeline for bacterial genomes",
        "edam-operations": ["Genome assembly"],
        "edam-topics": ["Microbiology"],
        "citation_count": 5500,
    },
    {
        "id": "spades",
        "name": "SPAdes",
        "description": "Genome assembly toolkit for bacterial and single-cell reads",
        "edam-operations": ["Genome assembly"],
        "edam-topics": ["Genomics"],
        "citation_count": 15000,
    },
    {
        "id": "iqtree",
        "name": "IQ-TREE",
        "description": "Stochastic algorithm to make a phylogenetic tree",
        "edam-operations": ["Phylogenetic tree construction"],
        "edam-topics": ["Phylogenetics"],
        "citation_count": 12000,
    },
    {
        "id": "raxml-ng",
        "name": "RAxML-NG",
        "description": "Phylogenetic tree inference by maximum likelihood",
        "edam-operations": ["Phylogenetic tree construction"],
        "edam-topics": ["Phylogenetics"],
        "citation_count": 3500,
    },
    {
        "id": "beast2",
        "name": "BEAST2",
        "description": "Bayesian evolutionary analysis and phylogenetic tree inference",
        "edam-operations": ["Phylogenetic tree construction"],
        "edam-topics": ["Phylogenetics"],
        "citation_count": 6000,
    },
    {
        "id": "gatk",
        "name": "GATK",
        "description": "Genome Analysis Toolkit for variant discovery and calling",
        "edam-operations": ["Variant calling"],
        "edam-topics": ["Genomics"],
        "citation_count": 25000,
    },
    {
        "id": "bcftools",
        "name": "BCFtools",
        "description": "Utilities for variant calling and manipulating VCFs",
        "edam-operations": ["Variant calling"],
        "edam-topics": ["Genomics"],
        "citation_count": 14000,
    },
    {
        "id": "freebayes",
        "name": "FreeBayes",
        "description": "Bayesian haplotype-based genetic variant caller",
        "edam-operations": ["Variant calling"],
        "edam-topics": ["Genomics"],
        "citation_count": 4500,
    },
    {
        "id": "clair3",
        "name": "Clair3",
        "description": "Long-read variant caller with pileup and full-alignment",
        "edam-operations": ["Variant calling"],
        "edam-topics": ["Genomics"],
        "citation_count": 900,
    },
    {
        "id": "star",
        "name": "STAR",
        "description": "Ultrafast universal RNA-seq aligner",
        "edam-operations": ["Read mapping"],
        "edam-topics": ["Transcriptomics"],
        "citation_count": 28000,
    },
    {
        "id": "salmon",
        "name": "Salmon",
        "description": "Fast transcript quantification from RNA-seq data",
        "edam-operations": ["RNA-Seq quantification"],
        "edam-topics": ["Transcriptomics"],
        "citation_count": 10842,
    },
    {
        "id": "hisat2",
        "name": "HISAT2",
        "description": "Graph-based alignment of RNA-seq reads",
        "edam-operations": ["Read mapping"],
        "edam-topics": ["Transcriptomics"],
        "citation_count": 16000,
    },
    {
        "id": "kallisto",
        "name": "kallisto",
        "description": "Near-optimal RNA-seq transcript quantification",
        "edam-operations": ["RNA-Seq quantification"],
        "edam-topics": ["Transcriptomics"],
        "citation_count": 7500,
    },
    {
        "id": "seurat",
        "name": "Seurat",
        "description": "Single-cell RNA-seq clustering and analysis",
        "edam-operations": ["Clustering"],
        "edam-topics": ["Transcriptomics"],
        "citation_count": 18000,
    },
    {
        "id": "scanpy",
        "name": "SCANPY",
        "description": "Single-cell gene expression clustering in Python",
        "edam-operations": ["Clustering"],
        "edam-topics": ["Transcriptomics"],
        "citation_count": 9000,
    },
    {
        "id": "singler",
        "name": "SingleR",
        "description": "Reference-based single-cell RNA-seq cell type annotation",
        "edam-operations": ["Cell type annotation"],
        "edam-topics": ["Transcriptomics"],
        "citation_count": 2500,
    },
]

BENCHMARK_GALAXY = [
    {
        "tool_name": e["id"],
        "tag": "1.0--0",
        "mtime": 1.0,
    }
    for e in BENCHMARK_RSEC
]


@pytest.fixture(scope="module")
def benchmark_index(
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[sh_sqlite.SqliteSearchIndex]:
    tmp = tmp_path_factory.mktemp("relevance")
    rsec_path = tmp / "rsec.json.gz"
    galaxy_path = tmp / "galaxy.json.gz"
    db_path = tmp / "search_index.db"

    with gzip.open(rsec_path, "wt", encoding="utf-8") as f:
        json.dump({"source_commit": "test", "entries": BENCHMARK_RSEC}, f)
    with gzip.open(galaxy_path, "wt", encoding="utf-8") as f:
        json.dump({"generated_at": "test", "entries": BENCHMARK_GALAXY}, f)

    sh_build_index.build_index(
        rsec_path, galaxy_path, db_path, generate_embeddings=False
    )
    index = sh_sqlite.SqliteSearchIndex(db_path)
    yield index
    index.close()


@pytest.mark.parametrize(
    "query",
    [
        "variant calling",
        "Bacterial assembly",
        "genomics quality",
        "scrnaseq clustering",
    ],
)
def test_lexical_search_is_deterministic(
    benchmark_index: sh_sqlite.SqliteSearchIndex, query: str
) -> None:
    runs = [
        [h.cvmfs_id for h in benchmark_index.search(query, limit=5)] for _ in range(10)
    ]
    assert all(run == runs[0] for run in runs)


def test_keyword_narrowing_ranks_dual_concept_above_single_concept(
    benchmark_index: sh_sqlite.SqliteSearchIndex,
) -> None:
    got = [h.cvmfs_id for h in benchmark_index.search("genomics quality", limit=5)]
    expect_dual = {"multiqc", "quast", "busco"}
    assert set(got[:3]) == expect_dual
    if "fastp" in got:
        assert got.index("fastp") > max(got.index(t) for t in expect_dual)


def test_not_keyword_narrowing_hides_single_concept_on_single_term(
    benchmark_index: sh_sqlite.SqliteSearchIndex,
) -> None:
    got = [h.cvmfs_id for h in benchmark_index.search("quality", limit=5)]
    assert "fastp" in got


@pytest.mark.parametrize(
    ("query", "pool", "min_hits"),
    [
        ("Bacterial assembly", {"flye", "canu", "unicycler", "spades"}, 3),
        ("assemble a bacterial genome", {"flye", "canu", "unicycler", "spades"}, 3),
        ("make a phylogenetic tree", {"iqtree", "raxml-ng", "beast2"}, 2),
        ("phylogenetics", {"iqtree", "raxml-ng", "beast2"}, 2),
        ("variant calling", {"gatk", "bcftools", "freebayes", "clair3"}, 3),
        ("transcriptomics", {"star", "salmon", "hisat2", "kallisto"}, 3),
        ("scrnaseq clustering", {"seurat", "scanpy", "singler"}, 2),
    ],
)
def test_lexical_recall_hits_expected_families(
    benchmark_index: sh_sqlite.SqliteSearchIndex,
    query: str,
    pool: set[str],
    min_hits: int,
) -> None:
    got = [h.cvmfs_id for h in benchmark_index.search(query, limit=5)]
    assert len(set(got) & pool) >= min_hits


def test_lexical_search_latency_under_50ms(
    benchmark_index: sh_sqlite.SqliteSearchIndex,
) -> None:
    benchmark_index.search("variant calling", limit=5)
    t0 = time.perf_counter()
    benchmark_index.search("align rnaseq reads", limit=5)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 50.0


def test_bundled_index_determinism_and_latency() -> None:
    if not sh_sqlite.DEFAULT_DB_PATH.is_file():
        pytest.skip("search_index.db not built")
    index = sh_sqlite.SqliteSearchIndex()
    try:
        runs = [
            [h.cvmfs_id for h in index.search("variant calling", limit=5)]
            for _ in range(5)
        ]
        assert all(run == runs[0] for run in runs)
        t0 = time.perf_counter()
        index.search("align rnaseq reads", limit=5)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert elapsed_ms < 50.0
    finally:
        index.close()


def test_hybrid_conversational_scrnaseq_recall_with_fake_embedder(
    tmp_path: Path,
) -> None:
    rsec_path = tmp_path / "rsec.json.gz"
    galaxy_path = tmp_path / "galaxy.json.gz"
    db_path = tmp_path / "hybrid_bench.db"

    with gzip.open(rsec_path, "wt", encoding="utf-8") as f:
        json.dump({"source_commit": "test", "entries": BENCHMARK_RSEC}, f)
    with gzip.open(galaxy_path, "wt", encoding="utf-8") as f:
        json.dump({"generated_at": "test", "entries": BENCHMARK_GALAXY}, f)

    sh_build_index.build_index(
        rsec_path, galaxy_path, db_path, generate_embeddings=False
    )
    conn = sqlite3.connect(db_path)
    scrna_vec = struct.pack("<4e", 1.0, 0.0, 0.0, 0.0)
    other_vec = struct.pack("<4e", 0.0, 1.0, 0.0, 0.0)
    for (cvmfs_id,) in conn.execute("SELECT cvmfs_id FROM tools").fetchall():
        blob = scrna_vec if cvmfs_id in {"seurat", "scanpy", "singler"} else other_vec
        conn.execute(
            "UPDATE tools SET embedding = ? WHERE cvmfs_id = ?", (blob, cvmfs_id)
        )
    conn.commit()
    conn.close()

    engine = sh_embeddings.HybridSearchEngine(
        db_path=db_path,
        embed_fn=lambda _: [1.0, 0.0, 0.0, 0.0],
    )
    try:
        got = [
            h.cvmfs_id
            for h in engine.search(
                "what tools are available to cluster and annotate single-cell rnaseq",
                limit=5,
            )
        ]
        assert engine.last_mode == "hybrid"
        assert len(set(got) & {"seurat", "scanpy", "singler"}) >= 2
    finally:
        engine.close()


@pytest.mark.parametrize(
    "query",
    [
        "align rnaseq reads",
        "transcriptomics",
        "variant calling",
        "Bacterial assembly",
        "assemble a bacterial genome",
        "make a phylogenetic tree",
        "phylogenetics",
        "what tools are available to cluster and annotate single-cell rnaseq",
    ],
)
def test_bundled_hybrid_search_returns_deterministic_hits(query: str) -> None:
    if not sh_embeddings.embeddings_available():
        pytest.skip("shelley[embeddings] not installed")
    if not sh_sqlite.DEFAULT_DB_PATH.is_file():
        pytest.skip("search_index.db not built")

    engine = sh_embeddings.HybridSearchEngine()
    try:
        if not engine._load_vectors():
            pytest.skip("search_index.db has no precomputed embeddings")
        run1 = [h.cvmfs_id for h in engine.search(query, limit=5)]
        assert engine.last_mode == "hybrid"
        run2 = [h.cvmfs_id for h in engine.search(query, limit=5)]
        assert engine.last_mode == "hybrid"
        assert len(run1) == 5
        assert run1 == run2
    finally:
        engine.close()


def test_not_bundled_hybrid_search_returns_hits_below_similarity_floor() -> None:
    if not sh_embeddings.embeddings_available():
        pytest.skip("shelley[embeddings] not installed")
    if not sh_sqlite.DEFAULT_DB_PATH.is_file():
        pytest.skip("search_index.db not built")

    cfg = sh_embeddings.HybridConfig(min_similarity=0.80)
    engine = sh_embeddings.HybridSearchEngine()
    try:
        if not engine._load_vectors():
            pytest.skip("search_index.db has no precomputed embeddings")
        got = [
            h.cvmfs_id
            for h in engine.search("zzznonexistentgibberishxyz", limit=5, config=cfg)
        ]
        assert engine.last_mode == "hybrid"
        assert got == []
    finally:
        engine.close()
