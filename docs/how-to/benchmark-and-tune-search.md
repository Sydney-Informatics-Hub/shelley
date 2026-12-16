# How to benchmark and tune search

This guide is for shelley developers who want to measure how well `shelley search` ranks
tools, find out why a tool ranks poorly, or test a change to the ranking. For how ranking
works, see [Search design](../explanation/search-design.md). For every flag, default and
report column, see [Search benchmark reference](../reference/benchmark-search.md).

The benchmark runs shelley's own search code and opens the search index read-only, so you
can experiment without changing shelley or its data.

> **What is a benchmark here?** A list of search queries, each with the tools you expect
> to see near the top (its *targets*). The benchmark runs every query and scores how
> highly the targets rank, so you can compare rankings before and after a change.

## Set up

You need a development copy of shelley (see
[How to set up your development environment](developers.md)). If required, install the
embeddings extra alongside the development tools:

```bash
uv sync --extra dev --extra embeddings
```

List both extras each time: `uv sync` removes any extra you leave out. Without
`embeddings`, the benchmark still runs but covers keyword (lexical) search only.

The first run with embeddings downloads a model of about 65 MB. Later runs work offline.

## Run the built-in suite

```bash
uv run python -m shelley.scripts.benchmark_search
```

This runs 10 queries covering RNA-seq, variant calling, genome assembly, phylogenetics
and single-cell analysis. For each query you see:

- the top 5 tools from lexical, semantic and hybrid search, with targets in green;
- one row per target, ending in a **Diagnosis** of why it made or missed the top 5.

A suite summary comes last. Start with **Passing Queries**, the number of queries that
found enough of their targets, then compare **Mean Recall@5**, the average share of
targets in the top 5.

For example, this is the report for one query. `star` and `salmon` made the hybrid top 5,
and the other three targets missed it:

```
──────────────────────────────── transcriptomics  (lex 3.6ms | sem 87.8ms | rrf 27.3ms) ────────────────────────────────
FTS5 clauses: "transcriptomics"
                          Top-5 Comparison
╭──────┬───────────────────┬───────────────────┬────────────────────╮
│ Rank │ Lexical (score)   │ Semantic (cos)    │ Hybrid RRF (score) │
├──────┼───────────────────┼───────────────────┼────────────────────┤
│   #1 │ star (1.340)      │ manta (0.813)     │ star (0.155)       │
│   #2 │ trinity (1.314)   │ tag (0.794)       │ salmon (0.131)     │
│   #3 │ busco (1.311)     │ salmon (0.789)    │ manta (0.104)      │
│   #4 │ stringtie (1.300) │ trackplot (0.784) │ rnaquast (0.090)   │
│   #5 │ salmon (1.259)    │ star (0.782)      │ dammit (0.085)     │
╰──────┴───────────────────┴───────────────────┴────────────────────╯
                                          Target Tool Diagnostics
╭──────────┬──────────┬───────┬──────┬───────┬───────┬─────────┬───────┬─────┬────────┬───────────────────╮
│ Target   │ Resolved │ Cites │ Vers │   Lex │ LexSc │     Sem │   Cos │ RRF │  RRFSc │ Diagnosis         │
├──────────┼──────────┼───────┼──────┼───────┼───────┼─────────┼───────┼─────┼────────┼───────────────────┤
│ star     │ star     │ 28447 │   31 │  #1 √ │ 1.340 │    #5 √ │ 0.782 │  #1 │ 0.1551 │ PASS              │
│ salmon   │ salmon   │  6039 │   50 │  #5 √ │ 1.259 │    #3 √ │ 0.789 │  #2 │ 0.1309 │ PASS              │
│ kallisto │ kallisto │  5414 │   15 │ #11 √ │ 1.128 │  #905 × │ 0.661 │ #86 │ 0.0219 │ SEM_OUTSIDE_POOL  │
│ bowtie2  │ bowtie2  │ 35173 │   24 │     — │     — │ #2397 × │ 0.592 │   — │      — │ BOTH_OUTSIDE_POOL │
│ hisat2   │ hisat2   │     0 │   10 │     — │     — │  #379 × │ 0.694 │   — │      — │ BOTH_OUTSIDE_POOL │
╰──────────┴──────────┴───────┴──────┴───────┴───────┴─────────┴───────┴─────┴────────┴───────────────────╯
```

And this is the summary for the whole suite:

```
                          Suite Summary (K=5)
╭──────────┬───────────────┬──────────┬─────────────┬─────────────────╮
│ Mode     │ Mean Recall@5 │ Mean MRR │ Mean NDCG@5 │ Passing Queries │
├──────────┼───────────────┼──────────┼─────────────┼─────────────────┤
│ lexical  │         0.273 │    0.422 │       0.263 │            2/10 │
│ semantic │         0.127 │    0.195 │       0.110 │            0/10 │
│ hybrid   │         0.318 │    0.489 │       0.299 │            2/10 │
╰──────────┴───────────────┴──────────┴─────────────┴─────────────────╯
```

Your numbers will differ if the index or the defaults have changed since.

Save a baseline before you change anything, so you have something to compare against:

```bash
uv run python -m shelley.scripts.benchmark_search --out baseline.json
```

## Test a single query

Alternatively, you can test a single query against target tools.

```bash
uv run python -m shelley.scripts.benchmark_search \
  --query "align rnaseq reads" \
  --targets "star,salmon,kallisto,bowtie2,hisat2"
```

`--targets` accepts the container name, the bio.tools ID or the display name.

## Run one search mode

Use `--no-semantic` to see what users get without `shelley[embeddings]`. It takes a
second or two, so it is also the quickest way to try a lexical change.

```bash
uv run python -m shelley.scripts.benchmark_search --no-semantic     # lexical only
uv run python -m shelley.scripts.benchmark_search --semantic-only   # embeddings only
```

## Write your own query suite

The built-in suite covers only a few fields. To test another, list your queries in a YAML
or JSON file:

```yaml
# my_queries.yaml
queries:
  - query: "metagenomic taxonomic classification"
    targets: [kraken2, metaphlan, centrifuge, kaiju, bracken]
    min_hits_at_5: 3
    notes: "Standard shotgun metagenomics profilers"

  - query: "chip-seq peak calling"
    targets: [macs, homer, peakzilla]
```

```bash
uv run python -m shelley.scripts.benchmark_search --spec my_queries.yaml
```

`min_hits_at_5` is how many targets must appear for the query to pass. See
[Spec file fields](../reference/benchmark-search.md#spec-file-fields) for the rest.

> **Note:** The top 5 cutoff needs to change, for example to the top 20. It matches
> the 5 results `shelley search` used to show by default, but search now returns every
> match, in pages of 10.
> Until then, add `--top-k 20` to measure the top 20. `min_hits_at_5` follows `--top-k`,
> despite its name.

We recommend trying a few different types of queries to test both short, technical
queries, and more verbose "natural-language" queries.

- **Short keywords:** `"variant calling"`
- **Several concepts at once:** `"genomics quality"`
- **Plain-English questions:** `"what tools are available to cluster and annotate single-cell rnaseq"`

## Find out why a tool missed the top 5

> **Note:** This cutoff needs to change too (see
> [Write your own query suite](#write-your-own-query-suite)). With `--top-k 20`, the
> diagnosis explains why a tool missed the top 20 instead.

Read the **Diagnosis** column before changing any weights. It shows which stage lost the
tool, and some causes can't be fixed by tuning:

| Diagnosis | What to do next |
|---|---|
| `NOT_IN_INDEX` | Run `uv run shelley find <tool>`. If it lists versions, the container exists but has no matching bio.tools entry. Tuning can't fix this |
| `LEX_ZERO_MATCH` | Compare the `FTS5 clauses` line above the tables with the tool's description. Consider adding a synonym to `_SYNONYM_GROUPS` in [`sqlite_source.py`](../../shelley/search/sqlite_source.py) |
| `LEX_OUTSIDE_POOL` | Try a lower `--coverage-exp`, different `--bm25-weights` or a larger `--candidate-pool` |
| `SEM_OUTSIDE_POOL` | Try a larger `--candidate-pool`. If the tool ranks far outside it, check whether its description covers the task |
| `BOTH_OUTSIDE_POOL` | Check the tool's description and EDAM terms, which are often sparse or worded differently from the query |
| `OUTRANKED_IN_RRF` | Compare the tool's citations, versions and ranks with those of the tools above it, then try `--rrf-k`, `--citation-beta`, `--version-gamma`, `--lex-weight` or `--sem-weight` |

Benchmarking [diagnosis codes](../reference/benchmark-search.md#diagnosis-codes) defines each outcome. If
the cause is missing metadata or a synonym, fix that instead of adjusting the weights,
which affect every query.

## Test a parameter change

Pass the new value as a flag. It applies to that run only:

```bash
# Penalise missing words less, and rely less on tool names
uv run python -m shelley.scripts.benchmark_search \
  --coverage-exp 1.2 --bm25-weights "6.0,2.0,4.5,3.5,2.0"

# Trust semantic search more, and favour tools found by both searches
uv run python -m shelley.scripts.benchmark_search --rrf-k 40 --sem-weight 1.5

# Reduce the popularity boost
uv run python -m shelley.scripts.benchmark_search \
  --citation-beta 0.25 --version-gamma 0.30
```

Change one group of parameters at a time, and compare each run with your baseline. All
the flags are listed under
[Ranking parameters](../reference/benchmark-search.md#ranking-parameters).

## Conduct a parameter sweep

To search for good hybrid settings instead of guessing, add `--sweep`:

```bash
uv run python -m shelley.scripts.benchmark_search --sweep --out sweep.json
```

This tries 180 combinations and shows the best 10. It takes about a minute for the
built-in suite. `--out` saves all of them.

Compare the winner with your baseline, not just with the other rows: the sweep doesn't
include the current defaults. It also leaves some parameters fixed, which you can set
yourself on the same command. See
[Sweep grid](../reference/benchmark-search.md#sweep-grid).

## Propose a new default

A setting that wins on 10 queries may only fit those 10. Before changing the default values:

1. Check that it improves both the built-in suite and your own.
2. Check that `--no-semantic` results are no worse.
3. If you changed a similarity floor, check that a nonsense query still finds nothing. The
   **Hybrid RRF** column should be empty:
   ```bash
   uv run python -m shelley.scripts.benchmark_search \
     --query "asdfghjkl zxcvbnm" --targets "star"
   ```
4. Change the default in [`sqlite_source.py`](../../shelley/search/sqlite_source.py)
   (lexical) or [`embeddings.py`](../../shelley/search/embeddings.py) (hybrid), and
   update the [reference table](../reference/benchmark-search.md#ranking-parameters).
5. [Open a pull request](developers.md#open-a-pull-request) with your query suite, the
   flags you tested, and the summaries from before and after.

## Troubleshooting

### The Diagnosis column is cut off

The table doesn't fit your terminal. Widen the window or set the width for one run:

```bash
COLUMNS=160 uv run python -m shelley.scripts.benchmark_search
```

### `Parameter sweep requires semantic embeddings`

A sweep tunes hybrid search, so it needs the embeddings extra and can't be combined with
`--no-semantic`. Install the extra as in [Set up](#set-up).
