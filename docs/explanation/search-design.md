# Search design

Why search is designed the way it is. For field schemas and coverage numbers, see [docs/reference/data-sources.md](../reference/data-sources.md).

## Pre-built SQLite FTS5 index (`search_index.db`)

`shelley search` reads from a pre-built, read-only SQLite database (`shelley/data/search_index.db`) constructed locally by `shelley-build-index` from `rsec_meta.json.gz` and `galaxy_singularity_cache.json.gz`:

- **Zero runtime JSON decompression for search**: queries open `search_index.db` with `mode=ro` using stdlib `sqlite3` (`<20 ms` cold CLI queries).
- **CVMFS-only results**: every indexed row corresponds to a tagged container in `galaxy_singularity_cache.json.gz`, so every `cvmfs_id` returned by `shelley search` can be passed directly to `shelley find <id>` and `shelley build <id>`.

## 2-pass CVMFS ↔ RSEC matching

`build_search_index.py` joins CVMFS containers to bio.tools entries in priority order:

1. **Pass A1 — Exact lowercase ID match**: preserves distinct `-` vs `_` containers (`t_coffee` vs `t-coffee`).
2. **Pass A2 — Separator-normalised ID match**: matches remaining hyphen/underscore variants (`integron_finder` ↔ `integron-finder`).

## Why `edam-inputs` and `edam-outputs` are excluded from FTS5

`edam-inputs` and `edam-outputs` are stored in `tools` for metadata completeness, but excluded from `tools_fts` because their coverage across RSEC is sparse (~10–12%).

## Query sanitization, synonyms & coordination-weighted BM25

`SqliteSearchIndex` (`shelley/search/sqlite_source.py`) processes queries in three steps:

1. **Normalise & strip stopwords**: lowercases, strips non-word punctuation (preserving hyphens), removes `STOP_WORDS`, and falls back to raw tokens if every token was a stopword.
2. **Syntax-safe FTS5 clauses & synonym OR-groups**: double-quotes every literal term/phrase so special characters (`rna-seq`, `c++`, `NOT`, `NEAR`) never trigger FTS5 syntax errors, while preserving Porter stemming (`tokenize='porter unicode61'`). Common bioinformatics forms (`rnaseq`/`rna-seq`, `scrnaseq`, `single-cell`/`singlecell`, `bacterial`/`bacteria`, `phylogenetics`/`phylogenetic`/`phylogeny`/`phylogenies`) expand to compact OR-groups, and unmapped hyphenated tokens (`a-b`) expand to `("a b" OR "ab")`.
3. **Coordination-weighted BM25 + optional popularity boost**: counts how many deduplicated query clauses $m(d)$ out of $M$ matched each tool and computes column-weighted BM25 with weights `(10.0, 3.0, 4.5, 3.5, 2.0)` over `(name, cvmfs_id, edam_operations, edam_topics, description)`:

   - **Lexical-only mode (`apply_popularity=True`, default when `shelley[embeddings]` is not installed):**

     $$\text{score}(d) = \left(\frac{m(d)}{M}\right)^{1.6} \cdot \left(\text{bm25\_norm}(d) + 0.07 \cdot \log_{10}(1 + \text{citation\_count}(d)) + 0.07 \cdot \log_{10}(1 + \text{version\_count}(d))\right)$$

   - **Hybrid candidate stage (`apply_popularity=False`, called by `HybridSearchEngine`):** omits the additive popularity terms (`(m/M)^1.6 * bm25_norm`) so citations and version counts are not double-counted when RRF applies the adoption boost.

   `version_count` counts distinct release versions per CVMFS tool (`Tag.is_release` only, excluding non-release tags such as `latest`, `broken`, and `date.*`). Results are sorted deterministically by `(-round(score, 6), cvmfs_id)`. All matches are returned and the CLI paginates them in pages of 10.

## Optional semantic search (`shelley[embeddings]` — Hybrid RRF)

When installed with `shelley[embeddings]` (`numpy` + CPU-only `fastembed`), `HybridSearchEngine` (`shelley/search/embeddings.py`) upgrades queries to hybrid retrieval while keeping standard `shelley` installs completely ML-free:

- **Precomputed vectors & query embedding**: `search_index.db` stores L2-normalised `float16[384]` vectors (`BAAI/bge-small-en-v1.5`) per tool, so opting into `shelley[embeddings]` works immediately without rebuilding the index. Queries are embedded with `TextEmbedding.query_embed()` (BGE retrieval instruction prefix, falling back to `embed()` if unavailable).
- **Two-tier similarity floor & deterministic tie-breaking**: when lexical search returns at least one match, semantic candidates with cosine similarity below `SEMANTIC_MIN_SIMILARITY = 0.45` are discarded; when lexical search returns zero matches, the stricter `SEMANTIC_ONLY_MIN_SIMILARITY = 0.72` floor applies (`max(min_similarity, semantic_only_min_similarity)`) so gibberish or off-topic queries still return `"No Results"` despite `BAAI/bge-small-en-v1.5`'s high baseline cosine similarity. Surviving candidates are ranked deterministically by `(-round(sim, 6), cvmfs_id)`.
- **Lazy & multi-user safe**: `numpy` and `fastembed` are imported lazily only during Hybrid searches (`0 ms` overhead on `--help`, `build`, `clean`, and `find`), and the ONNX cache resolves `SHELLEY_MODEL_CACHE_DIR` → `/opt/uv/shelley-models` → `~/.cache/shelley/fastembed` (never `/tmp/fastembed_cache`).
- **Reciprocal Rank Fusion + adoption boost**: fuses up to top `250` pure lexical candidates (`apply_popularity=False`) and up to top `250` semantic candidates (passing the active floor) using `RRF_K = 25` (`LEXICAL_WEIGHT = 1.0`, `SEMANTIC_WEIGHT = 1.0`), then applies a multiplicative adoption boost once:

  $$\text{score}(d) = \left(\frac{1.0}{25 + \text{rank}_{\text{lex}}(d)} + \frac{1.0}{25 + \text{rank}_{\text{sem}}(d)}\right) \cdot \left(1 + 0.30 \cdot \log_{10}(1 + \text{citation\_count}(d)) + 0.35 \cdot \log_{10}(1 + \text{version\_count}(d))\right)$$

  When `shelley[embeddings]` is absent, `embedding` is `NULL`, or offline ONNX loading fails, search falls back automatically to Lexical-only mode and `shelley search` displays a warning along with the active mode (`Mode: hybrid` or `Mode: lexical`).

## Composable search configuration

All tunable search defaults live in two frozen production dataclasses — `LexicalConfig` (`shelley/search/sqlite_source.py`) and `HybridConfig` (`shelley/search/embeddings.py`). `HybridSearchEngine.search()` executes the composable retrieval stages (`SqliteSearchIndex.search()`, `HybridSearchEngine.rank_semantic()`, and `fuse_rrf()`), and each stage also accepts per-call config overrides.
