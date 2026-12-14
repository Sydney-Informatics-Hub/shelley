# How to Benchmark and Tune Shelley Search

This guide explains **how `shelley search` ranks bioinformatics tools** and **how to use the search benchmarking tool** (`shelley/scripts/benchmark_search.py`) to inspect results, diagnose why expected tools appear (or miss) in the top 5, and safely test ranking parameter changes.

The benchmarking script runs the **exact same production search code** read-only against `shelley/data/search_index.db` — you can experiment with custom query sets and parameter overrides without modifying Shelley's code or data.

---

## Part 1 — How the Search Algorithm Works

### What data is indexed (`search_index.db`)

`shelley search` queries a pre-built, read-only SQLite database (`shelley/data/search_index.db`) containing ~2,968 CVMFS-installable bioinformatics containers joined from two sources:

- **RSEC bio.tools metadata (`rsec_meta.json.gz`):** tool display `name`, `description`, controlled-vocabulary EDAM operations and topics (`edam_operations`, `edam_topics`), and `citation_count` (the sum of Europe PMC citations across deduplicated publications).
- **Galaxy CVMFS Singularity cache (`galaxy_singularity_cache.json.gz`):** installable container identifier (`cvmfs_id`, e.g. `gatk`, `scanpy`, `bioconductor-singler`, `salmon`), `latest_mtime`, and `version_count` (the number of unique **release** versions per tool, extracted from container tags by stripping any leading `v` prefix and `--<build_hash>` suffix while excluding non-release tags such as `latest`, `broken`, and `date.*`).
- **Precomputed semantic embeddings:** each tool's name, ID, description, and EDAM terms are also encoded into a 384-dimensional vector using the CPU-friendly `BAAI/bge-small-en-v1.5` embedding model.

**Why popularity signals (`citation_count` and `version_count`) are used:**
Broad bioinformatics queries such as `"variant calling"` or `"transcriptomics"` match 200–400 tools on text alone. Combining text relevance with citations and CVMFS release counts helps community-standard tools (`STAR`, `GATK`, `Salmon`, `BCFtools`) rise above obscure or one-off packages. Including `version_count` alongside `citation_count` is especially important because several widely used tools (for example, `bcftools` with `0` citations in bio.tools but `29` CVMFS versions) have missing publication records upstream.

---

### Ranking pipeline overview

When `shelley[embeddings]` is installed (**hybrid mode**), `shelley search` runs keyword search and semantic search in parallel, fuses their ranks with Reciprocal Rank Fusion (RRF), and applies a popularity boost once at the end. On standard installs without `shelley[embeddings]` (**lexical-only mode**), it automatically falls back to keyword search with a smaller additive popularity boost and displays a warning (`Mode: lexical`).

```mermaid
flowchart TD
    Q["User Query"] --> LEX["Stage 1: Lexical Search (SQLite FTS5 BM25)\nStopwords -> Synonyms -> Clause coverage (m/M)^1.6"]
    Q --> SEM["Stage 2: Semantic Search (BAAI/bge-small-en-v1.5)\nquery_embed() -> Cosine similarity >= 0.45"]

    LEX -->|"Top 250 (pure lexical, no popularity boost)"| RRF["Stage 3: Reciprocal Rank Fusion (k = 25)\n+ Adoption Boost (citations & versions)"]
    SEM -->|"Top 250 (sim >= 0.45)"| RRF
    RRF --> OUT["Top 5 Results (Mode: hybrid)"]

    LEX -.->|"Fallback if shelley[embeddings] not installed\n(+0.07 citations, +0.07 versions)"| FALLBACK["Top 5 Results (Mode: lexical + warning)"]
```

---

### Stage 1 — Lexical Search (SQLite FTS5)

Lexical search finds exact and stemmed keyword matches using SQLite's Full-Text Search engine (`FTS5` with Porter stemming):

1. **Clean & remove stopwords:** lowercases the query, strips non-word punctuation (keeping hyphens), and drops common filler words (`STOP_WORDS`, e.g. `"find"`, `"tool"`, `"analysis"`, `"data"`). If every word in the query is a stopword, the original words are kept so the query isn't emptied.
2. **Expand synonyms & hyphens:**
   - Common bioinformatics variants expand into `OR` clauses:
     - `rnaseq` / `rna-seq` → `("rna seq" OR "rnaseq" OR "rna sequencing")`
     - `scrnaseq` → `("single cell" OR "scrnaseq")`
     - `single-cell` / `singlecell` → `("single cell" OR "singlecell")`
     - `bacterial` / `bacteria` → `("bacterial" OR "bacteria")`
     - `phylogenetics` / `phylogenetic` / `phylogeny` / `phylogenies` → `("phylogenetics" OR "phylogeny")`
   - Any other hyphenated token `a-b` expands to `("a b" OR "ab")`.
   - Duplicate clauses are collapsed (so `"bacterial bacteria"` counts as 1 concept, not 2).
3. **Apply BM25 column weights:**
   - `(10.0, 3.0, 4.5, 3.5, 2.0)` across `(name, cvmfs_id, edam_operations, edam_topics, description)`.
   - A match in `name` is worth **5×** a match in `description`. Because `name` and `cvmfs_id` are often identical or very similar, exact name matches carry strong weight.
4. **Score with clause coverage:**

$$\text{lexical score} = \left(\frac{m}{M}\right)^{1.6} \times \frac{\text{BM25}}{\text{BM25}_{\max}}$$

- **$\text{BM25} / \text{BM25}_{\max}$** normalises SQLite's column-weighted BM25 score into `0.0 – 1.0`.
- **$m / M$** is the fraction of query clauses matched. For `"align rnaseq reads"` ($M = 3$), a tool matching `"align"` and `"rnaseq"` but not `"reads"` has $m / M = 2 / 3$.
- **Why raise $m / M$ to `1.6`?** Standard BM25 sums term scores without penalising missing words, so a single high-weight `name` match can beat a tool matching every word in its `description`. Raising $m / M \le 1$ to an exponent $> 1$ enforces **keyword narrowing** (adding words sharpens results):

  | Exponent (`--coverage-exp`) | 3/3 matched | 2/3 matched | 1/3 matched | Effect |
  | :--- | ---: | ---: | ---: | :--- |
  | `0.0` *(off)* | `1.00` | `1.00` | `1.00` | Pure BM25 (no coverage penalty) |
  | `1.0` *(linear)* | `1.00` | `0.67` | `0.33` | Proportional penalty |
  | **`1.6` *(default)*** | **`1.00`** | **`0.52`** | **`0.17`** | Steep penalty — strongly favours full-query matches |

  *Trade-off:* `1.6` is fairly strict — missing a single casual word such as `"reads"` cuts a tool's lexical score nearly in half.

- **Popularity in lexical mode:**
  - Inside **hybrid mode**, lexical search runs **without** popularity boost (`apply_popularity=False`) and sends its **top 250** hits to RRF, preventing citations and version counts from being counted twice.
  - In **lexical-only fallback** (standard install without `shelley[embeddings]`), an additive boost is applied directly:

    $$\text{lexical-only score} = \left(\frac{m}{M}\right)^{1.6} \times \left(\frac{\text{BM25}}{\text{BM25}_{\max}} + 0.07 \cdot \log_{10}(1 + \text{citation\_count}) + 0.07 \cdot \log_{10}(1 + \text{version\_count})\right)$$

---

### Stage 2 — Semantic Search (Embeddings)

Keyword search struggles when a user paraphrases a task (e.g. `"tool that finds where mutations are"` instead of `"variant calling"`, or `"cluster and annotate single-cell rnaseq"`). Semantic search bridges vocabulary gaps:

1. **Query embedding:** embeds the raw query (without stopword stripping) using `BAAI/bge-small-en-v1.5` via `query_embed()` (which prepends BGE's retrieval instruction prefix).
2. **Cosine similarity:** computes the dot product (cosine similarity, since vectors are L2-normalised) against all ~2,968 precomputed tool vectors.
3. **Two-tier minimum similarity floor (`0.45` / `0.72`):** when lexical search finds at least one match, semantic candidates with cosine similarity below `0.45` (`--min-similarity`) are discarded; when lexical search finds zero matches, the stricter `0.72` floor (`--semantic-only-min-similarity`) applies so gibberish or off-topic queries return `"No Results"` despite `BAAI/bge-small-en-v1.5`'s high baseline cosine similarity (~`0.55`–`0.70`).
4. **Candidate pool & tie-breaking:** sorts surviving candidates deterministically by `(-round(sim, 6), cvmfs_id)` and keeps the **top 250**.

---

### Stage 3 — Combination (Hybrid RRF + Adoption Boost)

Hybrid mode takes up to **250** lexical candidates and up to **250** semantic candidates, ignores their incompatible raw score scales, and combines their **1-based ranks** via **Reciprocal Rank Fusion (RRF)**:

$$\text{RRF} = \frac{w_{\text{lexical}}}{k + \text{rank}_{\text{lexical}}} + \frac{w_{\text{semantic}}}{k + \text{rank}_{\text{semantic}}}$$

*(If a tool appears in only one list, the missing term is `0.0`.)*

- **$w_{\text{lexical}} = 1.0$ and $w_{\text{semantic}} = 1.0$** give equal weight to keyword and semantic rankings by default.
- **How `k` (`--rrf-k`) behaves:** `k = 25` is the smoothing constant controlling how much `#1` dominates lower ranks:
  - **Small `k` (e.g. `10`):** Top ranks dominate heavily (`#1` = `1/11 = 0.091` vs `#10` = `1/20 = 0.050`, nearly **2×**). Being `#1` in a *single* list easily beats `#8` in *both* lists.
  - **Large `k` (e.g. `60`):** Flatter curve (`#1` = `1/61 = 0.0164` vs `#10` = `1/70 = 0.0143`, only **1.15×**). **Consensus** (appearing decently in *both* lexical and semantic) beats being `#1` in only one list.
  - **`k = 25` *(default)*:** Middle ground — `#1` (`0.0385`) is **1.35×** `#10` (`0.0286`), so strong top hits still stand out while rewarding consensus across both modalities.

Finally, RRF is multiplied **once** by the **adoption boost**:

$$\text{Final score} = \text{RRF} \times \left(1 + w_{\text{citation}} \cdot \log_{10}(1 + \text{citation\_count}) + w_{\text{version}} \cdot \log_{10}(1 + \text{version\_count})\right)$$

- **Defaults:** $w_{\text{citation}} = 0.30$ (`--citation-beta`) and $w_{\text{version}} = 0.35$ (`--version-gamma`).
- **Why $\log_{10}(1 + x)$ is used:**
  - Citations span orders of magnitude (`0` to `35,000+`). Raw counts would let heavily cited tools completely override text relevance.
  - $\log_{10}$ compresses every **10× jump** into roughly **`+1.0`** (`0 → 0.00`, `10 → 1.04`, `100 → 2.00`, `1,000 → 3.00`, `10,000 → 4.00`), and the `+ 1` ensures `0` citations adds `0.0` boost.
- **How the multiplier behaves in practice:**
  - **Niche tool** (`0` citations, `1` version): `1 + 0.30(0) + 0.35(0.30)` = **`1.11×`** RRF
  - **`bcftools`** (`0` citations, `29` versions): `1 + 0.30(0) + 0.35(1.48)` = **`1.52×`** RRF *(versions rescue missing citations)*
  - **`STAR`** (`28,447` citations, `31` versions): `1 + 0.30(4.45) + 0.35(1.51)` = **`2.86×`** RRF
  - Flagship tools receive roughly a **2.5×–3×** boost over 0-citation/1-version tools — enough to break ties in favour of community standards without making an irrelevant tool beat a relevant one.

All final results are sorted deterministically by `(-round(score, 6), cvmfs_id)` and truncated to the top `5` (`-n N` / `--limit N` on the CLI).

---

### Summary of Tunable Defaults

All production defaults live in `LexicalConfig` (`shelley/search/sqlite_source.py`) and `HybridConfig` (`shelley/search/embeddings.py`). The benchmarking script imports them automatically and only changes values you explicitly override on the command line:

| Parameter | Default | Benchmark CLI Flag | What It Controls |
| :--- | :--- | :--- | :--- |
| BM25 column weights | `10.0,3.0,4.5,3.5,2.0` | `--bm25-weights` | Relative weight of `(name, cvmfs_id, edam_ops, edam_topics, description)` |
| Coverage exponent | `1.6` | `--coverage-exp` | Steepness of missing-term penalty `(m/M)^exp` |
| Lexical-only citation weight | `0.07` | `--lex-citation-weight` | Additive citation weight in lexical-only fallback mode |
| Lexical-only version weight | `0.07` | `--lex-version-weight` | Additive version weight in lexical-only fallback mode |
| RRF smoothing constant (`k`) | `25` | `--rrf-k` | Top-rank dominance vs lexical+semantic consensus |
| Lexical RRF weight | `1.0` | `--lex-weight` | Trust in keyword ranking during hybrid fusion |
| Semantic RRF weight | `1.0` | `--sem-weight` | Trust in embedding ranking during hybrid fusion |
| Citation boost (`beta`) | `0.30` | `--citation-beta` | Multiplicative citation weight in hybrid mode |
| Version boost (`gamma`) | `0.35` | `--version-gamma` | Multiplicative CVMFS release version weight in hybrid mode |
| Candidate pool | `250` | `--candidate-pool` | Top-N lexical and top-N semantic candidates fused by RRF |
| Semantic similarity floor | `0.45` | `--min-similarity` | Minimum cosine similarity required to enter semantic pool when lexical hits exist |
| Semantic-only floor | `0.72` | `--semantic-only-min-similarity` | Stricter cosine floor when lexical search returns zero matches (filters gibberish) |
| BGE query prefix | Enabled (`True`) | `--[no-]use-query-embed` | Use `query_embed()` retrieval instruction prefix vs raw `embed()` |

---

## Part 2 — Using the Benchmarking Tool

### Prerequisites

From a local clone of the `shelley` repository:

```bash
# Full setup (Lexical + Semantic + Hybrid RRF benchmarking):
uv sync --extra embeddings

# Lightweight setup (Lexical-only benchmarking, zero ML packages):
uv sync
```

> **Note on model download:** The first time you run semantic/hybrid benchmarking, `fastembed` downloads the ~33 MB `BAAI/bge-small-en-v1.5` ONNX model into `~/.cache/shelley/fastembed` (or `SHELLEY_MODEL_CACHE_DIR` / `/opt/uv/shelley-models` if pre-populated on a shared VM). Subsequent runs are completely offline.

---

### Quick Start

#### 1. Run the built-in 10-query bioinformatics benchmark suite

```bash
uv run python -m shelley.scripts.benchmark_search
```

The built-in suite covers RNA-seq alignment (`"align rnaseq reads"`), transcriptomics, variant calling, bacterial genome assembly (keyword and natural-language), phylogenetics (keyword and natural-language), and single-cell RNA-seq clustering/annotation (conversational and keyword).

#### 2. Test a single ad-hoc query

Pass `--query` and a comma-separated list of expected `--targets` (you can use `cvmfs_id`, `biotools_id`, or display name — e.g. `integron-finder` automatically resolves to `integron_finder`):

```bash
uv run python -m shelley.scripts.benchmark_search \
  --query "align rnaseq reads" \
  --targets "star,salmon,kallisto,bowtie2,hisat2"
```

#### 3. Run Lexical-only or Semantic-only

```bash
# Compare lexical-only (works without shelley[embeddings]):
uv run python -m shelley.scripts.benchmark_search --no-semantic

# Inspect pure semantic embeddings without lexical or RRF:
uv run python -m shelley.scripts.benchmark_search --semantic-only
```

#### 4. Save results to JSON for before/after comparisons

```bash
uv run python -m shelley.scripts.benchmark_search --out bench_baseline.json
```

Add `--json` to print the JSON payload to stdout instead of Rich tables.

---

### Creating Your Own Benchmark Suite (YAML or JSON)

Bioinformaticians can evaluate domain-specific queries (metagenomics, ChIP-seq, proteomics, long-read QC, etc.) by writing a YAML or JSON spec file and passing `--spec`:

```yaml
# my_bio_queries.yaml
queries:
  - query: "metagenomic taxonomic classification"
    targets: [kraken2, metaphlan, centrifuge, kaiju, bracken]
    min_hits_at_5: 3
    notes: "Standard shotgun metagenomics profilers"

  - query: "trim adapters and filter low quality fastq reads"
    targets: [fastp, trimmomatic, cutadapt, trim-galore]
    min_hits_at_5: 3

  - query: "chip-seq peak calling"
    targets: [macs, homer, sissrs]
    min_hits_at_5: 1

  - query: "long read nanopore quality control"
    targets: [nanoplot, pycoqc, chopper, filtlong]
    min_hits_at_5: 2
```

Run your custom suite:

```bash
uv run python -m shelley.scripts.benchmark_search --spec my_bio_queries.yaml
```

**Spec field reference:**
- `query` *(required)*: the search string exactly as a user would type it into `shelley search`.
- `targets` *(required)*: non-empty list of expected tool IDs (`cvmfs_id`, `biotools_id`, or display name).
- `min_hits_at_5` *(optional, default `1`)*: minimum number of target tools that must appear in the top `K` for this query to count as **passing**.
- `notes` *(optional)*: free-text description for your own record.

---

### Reading the Report

For each query, the tool prints two tables, followed by an overall **Suite Summary**:

1. **Top-K Comparison (`Rank`, `Lexical (score)`, `Semantic (cos)`, `Hybrid RRF (score)`):**
   - Shows the top 5 (or `--top-k N`) tools side by side for each mode.
   - Expected target tools are highlighted in **green**.
   - Above the table, `FTS5 clauses:` shows the exact query clauses after stopword removal and synonym expansion, alongside per-stage latency in milliseconds.

2. **Target Tool Diagnostics:**
   - One row per expected target tool showing:
     - `Target` → `Resolved` (`cvmfs_id` in `search_index.db`, or `—` if absent)
     - `Cites` (`citation_count`) and `Vers` (`version_count`)
     - `Lex` / `LexSc`: full-corpus lexical rank (`√` if within `candidate_pool`, `×` if outside) and lexical score
     - `Sem` / `Cos`: full-corpus semantic rank (`√` if `cos >= active floor` and within `candidate_pool`, `×` otherwise) and cosine similarity
     - `RRF` / `RRFSc`: final hybrid rank and score
     - `Diagnosis`: automatic classification of why a target passed or missed Top-K (see table below)

3. **Suite Summary (`Mean Recall@K`, `Mean MRR`, `Mean NDCG@K`, `Passing Queries`):**
   - **Mean Recall@K:** average fraction of your expected target tools found in the top `K` (`1.000` = every target appeared in Top-K).
   - **Mean MRR (Mean Reciprocal Rank):** average of `1 / rank` of the *highest-ranked* expected tool (`1.000` means an expected tool was `#1` on every query; `0.500` means `#2`).
   - **Mean NDCG@K:** position-sensitive ranking quality from `0.000` to `1.000` — penalises expected tools buried at `#4`–`#5` compared to `#1`–`#2`.
   - **Passing Queries:** count of queries where `hits_at_k >= min_hits_at_5`.

---

### Diagnosing Why a Tool Missed the Top 5

Use the `Diagnosis` column to pinpoint **which layer** caused a miss before changing any weights:

| Diagnosis | What It Means | What to Check / Try |
| :--- | :--- | :--- |
| `PASS` | Target landed inside Top-K | No action needed |
| `NOT_IN_INDEX` | Container isn't in `search_index.db` (either absent from CVMFS, absent from RSEC bio.tools, or skipped by CVMFS↔RSEC matching) | Check `shelley find <tool>` or RSEC coverage (`python3 shelley/scripts/assess_coverage.py`). Tuning ranking weights cannot fix a missing tool |
| `LEX_ZERO_MATCH` | Tool's metadata didn't match any FTS5 clause | Check `FTS5 clauses:` above the table — often a missing synonym or overly specific wording; semantic search may still retrieve it |
| `LEX_OUTSIDE_POOL` | Matched FTS5, but ranked below `--candidate-pool` (`250`) | Try softening `--coverage-exp` (e.g. `1.2` or `1.0`), adjusting `--bm25-weights`, or increasing `--candidate-pool` |
| `SEM_OUTSIDE_POOL` | Cosine similarity `< --min-similarity` (`0.45`) or ranked below `--candidate-pool` (`250`) | Check the `Cos` column: if cosines are healthy (`> 0.55`) but rank `> 250`, try larger `--candidate-pool`; if `Cos < 0.45`, test `--min-similarity` or inspect the tool's bio.tools description |
| `BOTH_OUTSIDE_POOL` | Tool missed both lexical and semantic pools | Inspect the tool's bio.tools `description` and EDAM tags — metadata is often sparse or uses unexpected terminology |
| `OUTRANKED_IN_RRF` | Tool entered the candidate pool(s), but other tools scored higher in final Top-K | Compare `Cites`, `Vers`, `Lex`, and `Sem` against the tools that beat it; test `--rrf-k`, `--citation-beta`, `--version-gamma`, `--lex-weight`, or `--sem-weight` |

---

### Testing Parameter Changes & Grid Sweeps

#### Override individual parameters on the CLI

Test hypotheses safely in seconds without editing any files:

```bash
# Example 1: Soften the missing-word penalty and reduce name weight dominance
uv run python -m shelley.scripts.benchmark_search \
  --coverage-exp 1.2 \
  --bm25-weights "6.0,2.0,4.5,3.5,2.0"

# Example 2: Favour semantic search slightly and test a larger RRF k (more consensus)
uv run python -m shelley.scripts.benchmark_search \
  --rrf-k 40 --lex-weight 1.0 --sem-weight 1.5

# Example 3: Compare popularity boost weights
uv run python -m shelley.scripts.benchmark_search \
  --citation-beta 0.25 --version-gamma 0.30

# Example 4: Compare BGE query_embed() vs raw embed() and adjust similarity floor
uv run python -m shelley.scripts.benchmark_search \
  --no-use-query-embed --min-similarity 0.40
```

#### Run an automated parameter sweep (`--sweep`)

`--sweep` computes the lexical and semantic candidate lists once per query, then evaluates a grid of Hybrid RRF combinations entirely in memory (taking only a few seconds):

```bash
uv run python -m shelley.scripts.benchmark_search --sweep

# Sweep against your own domain spec and save all configurations to JSON:
uv run python -m shelley.scripts.benchmark_search \
  --spec my_bio_queries.yaml \
  --sweep \
  --out sweep_results.json
```

By default, `--sweep` searches across:
- `rrf_k`: `(10, 25, 60)`
- `citation_beta`: `(0.0, 0.05, 0.15, 0.25, 0.40)`
- `(lex_weight, sem_weight)`: `(1.0, 1.0)`, `(1.5, 1.0)`, `(1.0, 1.5)`, `(0.5, 1.0)`
- `candidate_pool`: `(50, 100, 250)`

*(Other parameters such as `--version-gamma`, `--min-similarity`, `--coverage-exp`, and `--bm25-weights` can be fixed on the CLI alongside `--sweep`.)*

---

### Recommended Tuning Workflow for Bioinformaticians

1. **Record a baseline first:** run the default suite (plus your custom `--spec`) and save `--out baseline.json`.
2. **Test a balanced query mix:** include all four real-world query styles so improvements in one don't hurt another:
   - Short keyword queries (`"variant calling"`, `"phylogenetics"`)
   - Multi-concept narrowing queries (`"genomics quality"` — tools matching *both* concepts like `quast` and `multiqc` should outrank single-concept tools)
   - Natural-language questions (`"what tools are available to cluster and annotate single-cell rnaseq"`)
   - Off-topic / nonsense sanity checks (`--query "asdfghjkl zxcvbnm" --targets "star"` — verify Top-5 Hybrid stays **empty**, confirming `--semantic-only-min-similarity` / `--min-similarity` isn't set too low)
3. **Inspect `Diagnosis` before turning knobs:** if a flagship tool shows `NOT_IN_INDEX` or `LEX_ZERO_MATCH`, flag it as a metadata/matching/synonym issue rather than distorting global RRF weights to compensate.
4. **Watch for overfitting:** prefer simple, well-justified parameter sets that improve **both** the built-in 10-query suite and your custom domain spec without degrading lexical-only (`--no-semantic`) results.
5. **Share your findings:** send your YAML spec file, the exact CLI flags you tested, and your before/after `--out` JSON files to the Shelley maintainers. Production defaults are centralised in `LexicalConfig` (`shelley/search/sqlite_source.py`) and `HybridConfig` (`shelley/search/embeddings.py`), so verified improvements can be adopted cleanly in one place.

---

### Complete CLI Flag Reference

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--db PATH` | `shelley/data/search_index.db` | Path to SQLite search index |
| `--spec PATH` | *(built-in 10-query suite)* | YAML or JSON file of custom benchmark queries |
| `--query TEXT` | `None` | Run a single ad-hoc query (requires `--targets`) |
| `--targets ID1,ID2,...` | `None` | Comma-separated expected tool IDs for `--query` |
| `--top-k N` | `5` | Cutoff `K` for Top-K tables, Recall@K, and NDCG@K |
| `--no-semantic` | `False` | Run lexical-only benchmarking (no embeddings needed) |
| `--no-lexical` / `--semantic-only` | `False` | Run semantic-only benchmarking (cannot combine with `--sweep`) |
| `--use-query-embed` / `--no-use-query-embed` | `--use-query-embed` | Toggle BGE `query_embed()` retrieval prefix |
| `--bm25-weights W1,W2,W3,W4,W5` | `10.0,3.0,4.5,3.5,2.0` | FTS5 BM25 weights for `(name, cvmfs_id, edam_ops, edam_topics, description)` |
| `--coverage-exp FLOAT` | `1.6` | Exponent for clause coverage `(m/M)^exp` |
| `--lex-citation-weight FLOAT` | `0.07` | Lexical-only additive citation weight |
| `--lex-version-weight FLOAT` | `0.07` | Lexical-only additive version count weight |
| `--rrf-k INT` | `25` | RRF smoothing constant `k` |
| `--citation-beta FLOAT` | `0.30` | Hybrid multiplicative citation boost weight |
| `--version-gamma FLOAT` | `0.35` | Hybrid multiplicative version boost weight |
| `--lex-weight FLOAT` | `1.0` | Lexical rank weight in RRF |
| `--sem-weight FLOAT` | `1.0` | Semantic rank weight in RRF |
| `--candidate-pool INT` | `250` | Max lexical and semantic candidates fused by RRF |
| `--min-similarity FLOAT` | `0.45` | Minimum cosine similarity for semantic candidates when lexical hits exist |
| `--semantic-only-min-similarity FLOAT` | `0.72` | Stricter cosine floor when lexical search finds zero matches |
| `--sweep` | `False` | Run in-memory Hybrid RRF parameter grid sweep |
| `--json` | `False` | Print JSON output to stdout instead of Rich tables |
| `--out PATH` | `None` | Write full JSON benchmark or sweep results to a file |
