# How to find and search for tools

This guide covers the two read-only commands: `find` and `search`.

## Find a tool by name — `find`

Use `find` when you know the tool's name.

```bash
shelley find fastqc
shelley find STAR          # case-insensitive
shelley find bwa-mem2      # hyphens and underscores handled automatically
```

**Returns:**
- Tool description, homepage, and EDAM operations
- A table of the most recent container versions with buildable status and install state
- An install prompt with the `shelley build` command

If no exact match is found, shelley suggests close alternatives.

### List every build — `find -v`

By default `find` shows only the five most recent versions, in the order `build` uses:
the top row is what `shelley build <tool>` installs. Add `-v` (or `--verbose`) to list
every build instead, newest first and paginated:

```bash
shelley find samtools -v
shelley find bwa --verbose
```

This lists one row per build (a version may have several `--hash` builds) with its date,
whether it is installed (✓), and the full `/cvmfs/...` image path. Use it when you need
to pin an exact build for reproducibility. `-vv` is accepted and means the same as `-v`.

> **Note:** `find` is case-insensitive. `shelley find Arriba` and `shelley find arriba` return the same result.

## Search by function — `search`

Use `search` when you know what you want to do but not which tool does it.

```bash
shelley search "quality control"
shelley search "variant calling" -n 10
shelley search "genome assembly"
shelley search "adapter trimming" --limit 20
```

**Returns:** The top 5 ranked CVMFS-available tools by default (adjust with `-n N` / `--limit N`), using the installable `cvmfs_id` (e.g. `gatk`, `scanpy`, `bioconductor-singler`, `salmon`) so every result works directly in `shelley find <id>` and `shelley build <id>`.

### Tips for better results

`shelley search` runs in **hybrid mode** when `shelley[embeddings]` is installed (combining coordination-weighted FTS5 BM25 with semantic embeddings via Reciprocal Rank Fusion, plus Europe PMC citation and CVMFS release version boosts) and automatically falls back to **lexical-only mode** (FTS5 BM25 + citation/version boosts, with a warning) on standard installs. The active mode (`Mode: hybrid` or `Mode: lexical`) is shown below the results table.

In both modes, **adding specific keywords narrows and sharpens the top results** rather than expanding them. Concise domain terms work best in lexical-only mode, while hybrid mode (`shelley[embeddings]`) also handles conversational natural-language queries:

| Lexical-only (prefer specific terms) | Hybrid (`shelley[embeddings]`) also handles |
|---|---|
| `"genomics quality"` | `"check if my fastq data is good"` |
| `"variant calling"` | `"tool that finds where mutations are"` |
| `"bacterial genome assembly"` | `"assembling a bacterial genome from scratch"` |
| `"scrnaseq clustering"` | `"cluster and annotate single-cell rnaseq"` |

### Notes

- **Multi-concept queries rank higher:** tools matching all query concepts outrank tools matching only one (e.g. `"genomics quality"` ranks `multiqc` and `quast` above tools matching only `"quality"`).
- **Deterministic ranking:** identical queries always return the same tools in the same order.
- **Metadata is incomplete for some tools.** If `find` returns no description, check the tool's homepage directly or try `search` with related terms.

For the design rationale, see [docs/explanation/search-design.md](../explanation/search-design.md).
