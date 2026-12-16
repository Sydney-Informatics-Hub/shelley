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
shelley search "variant calling"
shelley search "genome assembly"
shelley search "adapter trimming"
```

**Returns:** All matching CVMFS-available tools, ranked best first and paginated, using the installable `cvmfs_id` (e.g. `gatk`, `scanpy`, `bioconductor-singler`, `salmon`) so every result works directly in `shelley find <id>` and `shelley build <id>`.

### Tips for better results

- **Use specific task terms.** Adding keywords narrows and sharpens the results: `"bacterial genome assembly"` works better than `"assembly"`.
- **Plain-English questions need the embeddings extra.** With `shelley[embeddings]` installed, queries like `"check if my fastq data is good"` also work. Without it, stick to short technical phrases such as `"variant calling"` or `"scrnaseq clustering"`. The line under the results shows which mode ran (`Mode: hybrid` or `Mode: lexical`).
- **Tools that match every term rank first.** For `"genomics quality"`, `multiqc` and `quast` outrank tools that only match `"quality"`.

> **Caution:** Search results are suggestions, not recommendations. Ranking relies on tool metadata, which is incomplete for some tools, and a lower-ranked tool may suit your data better. Before choosing a tool, read its documentation and check that it fits your use case.

### Notes

- **Deterministic ranking:** identical queries always return the same tools in the same order.
- **Metadata is incomplete for some tools.** If `find` returns no description, check the tool's homepage directly or try `search` with related terms.

To learn how search modes and ranking work, see [Search design](../explanation/search-design.md).
