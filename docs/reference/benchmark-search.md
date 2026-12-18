# Search benchmark reference

Flags, defaults, file formats and report contents for
`shelley/scripts/benchmark_search.py`, including the default value of every search ranking
parameter. For how to use it, see
[How to benchmark and tune search](../how-to/benchmark-and-tune-search.md). For why the
defaults were chosen, see [Search design](../explanation/search-design.md).

```bash
uv run python -m shelley.scripts.benchmark_search [options]
```

---

## Input and output

| Flag | Type | Default | Description |
|---|---|---|---|
| `--db` | path | `shelley/data/search_index.db` | Search index to read |
| `--spec` | path | built-in 10-query suite | [Spec file](#spec-file-fields) of queries. Ignored when `--query` is given |
| `--query` | string | — | Run one query. Requires `--targets` |
| `--targets` | comma-separated list | — | Expected tools for `--query` |
| `--top-k` | int, ≥ 1 | `5` | Cutoff `K` for the tables, metrics and diagnosis |
| `--no-semantic` | flag | off | Lexical search only |
| `--semantic-only`, `--no-lexical` | flag | off | Semantic search only. Cannot be combined with `--no-semantic` or `--sweep` |
| `--sweep` | flag | off | Evaluate the [sweep grid](#sweep-grid) instead of printing a report. Requires embeddings |
| `-v`, `--verbose` | flag | off | Show active parameters, pool boundaries and FTS5/RRF/boost breakdowns |
| `--format` | `terminal`, `markdown`, `json` | `terminal` | Stdout report format (defaults to `json` when `--json` is set) |
| `--json` | flag | off | Print JSON instead of tables. With `--sweep`, prints the best 20 combinations |
| `--out` | path | — | Write the report to a file (Markdown for `.md`/`.markdown`, JSON otherwise). With `--sweep`, writes every combination |

Without `shelley[embeddings]`, the benchmark runs lexical search only.

---

## Ranking parameters

The defaults are those `shelley search` uses. They are set in `LexicalConfig`
([`sqlite_source.py`](../../shelley/search/sqlite_source.py)) and `HybridConfig`
([`embeddings.py`](../../shelley/search/embeddings.py)); a flag overrides one for a single
benchmark run.

| Flag | Config field | Type | Default | Description |
|---|---|---|---|---|
| `--bm25-weights` | `LexicalConfig.bm25_weights` | 5 comma-separated floats | `10.0,3.0,4.5,3.5,2.0` | Column weights, in the order `name`, `cvmfs_id`, `edam_operations`, `edam_topics`, `description` |
| `--coverage-exp` | `LexicalConfig.coverage_exp` | float | `1.6` | Exponent on the fraction of query clauses matched. `0` turns the penalty off |
| `--lex-citation-weight` | `LexicalConfig.citation_weight` | float | `0.07` | Citation boost, lexical mode only |
| `--lex-version-weight` | `LexicalConfig.version_weight` | float | `0.07` | Version count boost, lexical mode only |
| `--candidate-pool` | `HybridConfig.candidate_pool` | int, ≥ 1 | `250` | Candidates taken from each of the lexical and semantic rankings |
| `--min-similarity` | `HybridConfig.min_similarity` | float | `0.45` | Minimum cosine similarity when lexical search finds a match |
| `--semantic-only-min-similarity` | `HybridConfig.semantic_only_min_similarity` | float | `0.72` | Minimum cosine similarity when lexical search finds nothing. The higher of the two floors applies |
| `--rrf-k` | `HybridConfig.rrf_k` | int, ≥ 1 | `25` | Rank fusion smoothing constant |
| `--lex-weight` | `HybridConfig.lexical_weight` | float | `1.0` | Weight of the lexical rank in fusion |
| `--sem-weight` | `HybridConfig.semantic_weight` | float | `1.0` | Weight of the semantic rank in fusion |
| `--citation-beta` | `HybridConfig.citation_beta` | float | `0.30` | Citation boost, hybrid mode |
| `--version-gamma` | `HybridConfig.version_gamma` | float | `0.35` | Version count boost, hybrid mode |
| `--use-query-embed`, `--no-use-query-embed` | `HybridConfig.use_query_embed` | flag | on | Embed queries with fastembed's `query_embed()` or `embed()`. Both give the same vector for the current model (fastembed 0.9.1) |

---

## Spec file fields

A YAML or JSON file with a top-level `queries` list. Files ending in `.json` are read as
JSON, all others as YAML.

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `query` | string | Yes | — | Search text |
| `targets` | list of strings | Yes | — | Expected tools, each a `cvmfs_id`, `biotools_id` or display name. Case-insensitive; `-` and `_` are interchangeable |
| `min_hits_at_5` | int | No | `1` | Targets that must be in the top `K` for the query to pass. Uses `--top-k`, despite the name |
| `notes` | string | No | empty | Free text. Not shown in the report |

---

## Report

### Top-K comparison

One column per search mode, each showing the tool and its score. Hybrid runs show both
`Hybrid RRF (no adopt)` (without the adoption boost) and `Hybrid RRF (+adopt)` (with
the citation and version boost applied). The line above it, `FTS5 clauses`, lists the
query after stopword removal and synonym expansion. Targets are green in terminal output
and bold in Markdown.

### Target tool diagnostics

| Column | Contents |
|---|---|
| `Tool` | The target as written in the spec, with its resolved `cvmfs_id` in parentheses when different |
| `Cites`, `Vers` | `citation_count` and `version_count` |
| `Lex`, `LexSc` | Rank and score in lexical mode, popularity boost included. Hybrid mode fuses the ranking without the boost, so the rank it uses can differ |
| `Sem`, `Cos` | Semantic rank among all tools, and cosine similarity |
| `Adopt` | Adoption boost multiplier (`×`) and rank shift from base RRF (`▲` up, `▼` down, `=` unchanged) |
| `RRF`, `RRFSc` | Final boosted hybrid rank and score |
| `Diagnosis` | A [diagnosis code](#diagnosis-codes) |

After a rank, `√` means the tool is inside the candidate pool and `×` that it is outside.
For `Sem`, the tool must also reach the similarity floor.

### Top-K non-target diagnostics

Lists the tools from the resulting top `K` that are not already in the target list,
using the same columns as [Target tool diagnostics](#target-tool-diagnostics) (without
`Diagnosis`). Omitted when every top `K` result is already a target or when there are no
results.

### Verbose breakdown

Enabled with `-v` / `--verbose`. Adds an `Active Parameters` table at the start of the
report (marking non-default values), a `Pools` line per query (lexical and semantic
candidate-pool counts, similarity floor and lowest similarity inside the semantic pool)
and a `Verbose Breakdown` table for each target and top non-target.

| Column | Contents |
|---|---|
| `Role` | `target` (in top `K`), `target (MISS)` (outside top `K`) or `top-K` (non-target in the resulting top `K`) |
| `Tool` | Tool `cvmfs_id` |
| `Coverage` | Fraction of query FTS5 clauses matched (`m/M`) |
| `Missed` | Query FTS5 clauses absent from the tool's indexed fields, or `—` |
| `Matched Fields` | Indexed FTS5 fields that matched at least one clause (`name`, `id`, `edam_op`, `edam_topic`, `desc`), or `—` |
| `Lexical Only Rank` | Unboosted lexical rank (`apply_popularity=False`) fed into hybrid RRF, with `√` / `×` for the lexical pool |
| `SemGate` | Semantic pool gate outcome: `OK`, `OUTSIDE_POOL` (rank beyond `--candidate-pool`) or `BELOW_FLOOR` (cosine below floor) |
| `RRF (lex+sem)` | Lexical and semantic additive terms of the unboosted RRF score (`w_lex/(k + r_lex) + w_sem/(k + r_sem)`) |
| `Adopt (1+c+v)` | Adoption multiplier split into `1`, citation term (`c`) and version term (`v`) |

### Suite summary

Each metric is averaged over all queries, for each search mode. Hybrid runs also include
`hybrid (no boost)` alongside `lexical`, `semantic` and `hybrid (+adopt)` (written as
`base_rrf` and `hybrid` in `--json` / `--out`).

| Metric | Definition |
|---|---|
| `Mean Recall@K` | Share of the targets that are in the top `K` |
| `Mean MRR` | `1 / rank` of the highest-ranked target, at any depth; `0` if none is ranked |
| `Mean NDCG@K` | Targets in the top `K`, weighted so that higher positions count more, relative to the best possible order. `1` is ideal |
| `Passing Queries` | Queries with at least `min_hits_at_5` targets in the top `K` |

Targets that are `NOT_IN_INDEX` are left out of recall and NDCG, so they don't lower the
score.

---

## Diagnosis codes

| Code | Meaning |
|---|---|
| `PASS` | In the top `K` of the hybrid ranking |
| `NOT_IN_INDEX` | No such tool in the search index |
| `LEX_ZERO_MATCH` | Matches no query clause, but is in the semantic pool |
| `LEX_OUTSIDE_POOL` | Matches a clause but ranks outside the lexical pool; is in the semantic pool |
| `SEM_OUTSIDE_POOL` | In the lexical pool, but outside the semantic pool or below the similarity floor |
| `BOTH_OUTSIDE_POOL` | In neither pool |
| `OUTRANKED_IN_RRF` | In both pools, but below the top `K` |

With `--no-semantic` or `--semantic-only`, the code is based on that mode's ranking and
pool alone.

---

## Sweep grid

`--sweep` evaluates every combination of these values, 180 in total:

| Parameter | Values |
|---|---|
| `rrf_k` | `10`, `25`, `60` |
| `citation_beta` | `0.0`, `0.05`, `0.15`, `0.25`, `0.40` |
| `(lex_weight, sem_weight)` | `(1.0, 1.0)`, `(1.5, 1.0)`, `(1.0, 1.5)`, `(0.5, 1.0)` |
| `candidate_pool` | `50`, `100`, `250` |

The grid replaces any value given for these flags, and does not include the default
`citation_beta`. The other hybrid parameters, `--coverage-exp` and `--bm25-weights` keep
their default or the value given on the command line.

Results are sorted by passing queries, then recall, MRR and NDCG.

---

## JSON output

| Key | Contents |
|---|---|
| `db_path`, `index_meta` | The index used, and its build details |
| `params`, `top_k` | The parameters of this run |
| `queries` | One entry per query: clauses, top `K` per mode, target diagnostics, top-`K` non-target diagnostics, metrics and timings |
| `summary` | Suite summary per mode |

With `--verbose`, each entry in `queries` also includes `pool_stats`, and each entry in
`target_diags` and `top_non_target_diags` includes `verbose`. With `--sweep`, the output
is instead a list of parameter combinations, each with its `summary`.

---

## Embedding model

Semantic search uses `BAAI/bge-small-en-v1.5` (384 dimensions, about 65 MB). The model is
read from the first of these that applies:

| Location | Used when |
|---|---|
| `$SHELLEY_MODEL_CACHE_DIR` | The variable is set |
| `/opt/uv/shelley-models` | It already contains the model |
| `~/.cache/shelley/fastembed` | Otherwise |

A missing model is downloaded to the first or last location.
