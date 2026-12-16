# Search design

Design choices for `shelley search`: what it searches, how results are ranked, and why.
For how to use it, see [How to find and search for tools](../how-to/find-and-search.md).
For how to measure or change the ranking, see
[How to benchmark and tune search](../how-to/benchmark-and-tune-search.md). Every default
is listed in
[Search benchmark reference](../reference/benchmark-search.md#ranking-parameters), and the
index schema in
[Data sources reference](../reference/data-sources.md#search_indexdb).

## The index is built ahead of time and holds only installable tools

`shelley search` reads `search_index.db`, a read-only SQLite database that ships with
shelley. It joins the containers on CVMFS to their bio.tools descriptions. Doing the join
ahead of time means a search doesn't have to decompress and parse both source files, and
SQLite's built-in full-text search (FTS5) needs no extra dependency.

Only tools with a container on CVMFS are indexed, so every result can be passed straight
to `shelley find` or `shelley build`. A container with no matching bio.tools entry is left
out, because it has no description to search.

Containers are matched to bio.tools entries by exact ID first, and then with hyphens and
underscores treated as the same. The order matters: `t_coffee` and `t-coffee` are separate
containers, and matching loosely first could give one the other's entry.

EDAM inputs and outputs are stored but not searched, because too few tools have them
([field coverage](../reference/data-sources.md#rsec_metajsongz)).

## Two searches are combined when embeddings are installed

```mermaid
flowchart TD
    Q["Query"] --> LEX["Lexical search<br/>matches keywords"]
    Q --> SEM["Semantic search<br/>matches meaning"]
    LEX -->|"best candidates"| RRF["Rank fusion"]
    SEM -->|"best candidates"| RRF
    RRF --> POP["Popularity boost"]
    POP --> HYB["Results (Mode: hybrid)"]
    LEX -.->|"without embeddings"| LPOP["Smaller popularity boost"]
    LPOP --> LEXOUT["Results (Mode: lexical)"]
```

Lexical search finds tools whose metadata contains the query's words. It is precise, but
misses a tool described in different words: `"tool that finds where mutations are"` shares
almost nothing with "variant calling". Semantic search compares meanings instead, so it
can bridge that gap, but it is weaker on exact names and terms. Hybrid mode uses both.

Semantic search needs the optional `shelley[embeddings]` extra, so that a standard install
has no machine learning dependencies. Its packages are loaded only when a search needs
them, which keeps other commands fast. If the extra or its model is unavailable, search
falls back to lexical mode with a warning instead of failing.

## Lexical search rewards matching the whole query

The query is lowercased, and filler words such as "find", "tool" and "analysis" are
removed, unless nothing else would be left. Each remaining word becomes one clause. Common
variants are grouped into a single clause, so `rnaseq` also finds "RNA-seq" and "RNA
sequencing", and repeating a concept doesn't count twice. Punctuation is dropped and
terms are quoted, so a word such as `near` can't be read as an FTS5 operator.

Each matching tool is then scored:

$$\text{lexical} = \left(\frac{m}{M}\right)^{1.6} \times \frac{\text{BM25}}{\text{BM25}_{\max}}$$

- $m / M$ is the fraction of the query's clauses that the tool matches.
- $\text{BM25}$ is FTS5's relevance score, divided by the highest score for the query so
  that it falls between 0 and 1.

**BM25 is weighted by column.** A match in the tool's name counts five times as much as
one in its description, because a name match usually means the user is looking for that
tool. Descriptions are longer and mention many things in passing.

**The coverage term makes extra words narrow the results.** BM25 adds up the score of each
matching word and doesn't penalise missing ones, so a tool with one query word in its name
could beat a tool that matches the whole query. With an exponent of 1.6, a tool matching
two of three clauses keeps 52 % of its score, and one matching a single clause keeps 17 %.
A plain fraction (an exponent of 1) would keep 67 % and 33 %. The cost is strictness: one
casual word that a tool's metadata lacks, such as "reads", nearly halves its score.

## Semantic search is limited by rank and similarity

Each tool's name, description and EDAM terms are stored in the index as a vector,
computed in advance with a small model that runs on a CPU. The query is turned into a
vector the same way, with its filler words kept because the model reads it as a sentence.
Tools are ranked by cosine similarity to the query.

Every tool has some similarity to every query, so semantic search on its own always
returns something. Two limits control this:

- **A candidate pool.** Only the 250 closest tools go forward. This is the main limit.
- **A similarity floor.** It is 0.45 when lexical search also found something, and 0.72
  when it found nothing.

The second floor is strict because this model gives high similarities even to unrelated
text. The closest tool to the nonsense query `"asdfghjkl zxcvbnm"` scores 0.68 (measured
2026-12-16), so 0.72 lets shelley report no results. The lower floor has little effect in
practice, since nearly every tool scores above 0.45 on a typical bioinformatics query. It
can be lenient because a keyword match already suggests that the query is meaningful.

## Ranks are fused, not scores

Lexical scores and cosine similarities are on different scales, so adding them would let
one dominate. Reciprocal Rank Fusion (RRF) uses only each tool's position in the two
lists:

$$\text{RRF} = \frac{w_{\text{lex}}}{k + \text{rank}_{\text{lex}}} + \frac{w_{\text{sem}}}{k + \text{rank}_{\text{sem}}}$$

A tool missing from a list gets nothing for that term. The weights $w$ are equal, so
neither search is favoured.

The constant $k$ sets how much first place is worth compared with being in both lists. With
equal weights, a tool that is first in one list ties with a tool at rank $k + 2$ in both.
At $k = 10$, that is rank 12, so a single strong result counts for a lot. At the commonly
used $k = 60$, it is rank 62, so tools of middling rank in both lists beat the best match
in either. shelley uses $k = 25$ as a compromise: agreement between the searches counts,
but a strong match from one can still reach the top.

## Popularity favours established tools

A broad query matches many tools about equally well: `"variant calling"` matches 321 by
keyword alone (measured 2026-12-16). To bring widely used tools forward, the fused score is
multiplied by a boost:

$$\text{score} = \text{RRF} \times \left(1 + 0.30 \log_{10}(1 + c) + 0.35 \log_{10}(1 + v)\right)$$

- $c$ is the tool's citation count.
- $v$ is its number of release versions on CVMFS. Tags such as `latest` don't count.

**Two signals are used because citations are patchy.** About two thirds of indexed tools
have none recorded, including `bcftools` and `samtools`. A tool that keeps being released
is probably in use, so the version count fills the gap.

> **Note:** The citation source needs to be revised. Counts come from Europe PMC through
> bio.tools, and are missing for many well-known tools: `bcftools`, `samtools`, `hisat2`
> and `cutadapt` all list publications but have no counts (checked 2026-12-16). shelley
> treats a missing count as zero, so these tools are ranked as if they were never cited.
> Future work should find a better source of citations or another measure of popularity.
> One candidate is Galaxy usage, which RSEC also publishes, although it has gaps too: it
> records no runs for `bcftools`.

**Logarithms keep the boost in proportion.** Citation counts run from zero to over 100,000,
and used directly they would decide every search. On a log scale, each tenfold increase
adds the same amount:

| Tool | Citations | Versions | Boost |
|---|---|---|---|
| A new, uncited tool | 0 | 1 | 1.11× |
| `bcftools` | 0 | 29 | 1.52× |
| `star` | 28,447 | 31 | 2.86× |

The boost is applied once, after fusion. Applying it to the lexical ranking as well would
count popularity twice.

### Lexical mode adds a smaller boost

Without embeddings there is no fusion step, so popularity is added to the lexical score:

$$\text{score} = \left(\frac{m}{M}\right)^{1.6} \times \left(\frac{\text{BM25}}{\text{BM25}_{\max}} + 0.07 \log_{10}(1 + c) + 0.07 \log_{10}(1 + v)\right)$$

The boost is inside the coverage penalty, so a popular tool that matches only part of the
query is marked down like any other.

## Identical queries give identical results

In both modes, tools with equal scores are ordered by name, after rounding to six decimal
places. This keeps tiny floating-point differences between machines from changing the
order.

## The ranking can be changed without changing the code

The ranking parameters are grouped in two configuration objects, and each search stage
accepts a replacement for a single call. The benchmark uses this to test other values
against the same code that users run, so its results apply directly to `shelley search`.
