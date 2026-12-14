# CLI reference

Complete reference for all `shelley` commands.

```
shelley <command> [args]
```

---

## `find`

```bash
shelley find <tool_name> [-v]
```

| Argument | Type | Required | Description |
|---|---|---|---|
| `tool_name` | string | Yes | Tool to look up |
| `-v`, `--verbose` | flag | No | List every individual build (one row per `--hash`) with its full CVMFS container path, paginated, instead of the recent-versions preview |

`-vv` and `-v -v` are accepted and mean the same as `-v`.

Looks up a tool by name. Case-insensitive; handles hyphen/underscore variants. Matches against the `id` and `name` fields in the RSEC corpus; falls back to fuzzy matching when no exact match is found.

**Returns:** Tool description, homepage, and EDAM operations; a table of container versions with install status (✓ = installed and loadable on this system); an install prompt. Versions are ordered by the same rule `build` uses, so the top row is the version `shelley build <tool>` installs. By default only the five most recent versions are shown. `-v` lists every build instead, with a **Container Path** column.

---

## `search`

```bash
shelley search <query>
```

| Argument | Type | Required | Description |
|---|---|---|---|
| `query` | string | Yes | Keywords or description |

Ranked search across CVMFS-available tools in `search_index.db`. When `shelley[embeddings]` is installed, runs **hybrid** search (fusing top 250 FTS5 BM25 and top 250 `BAAI/bge-small-en-v1.5` semantic candidates via RRF with cosine similarity `>= 0.45` when lexical hits exist, or `>= 0.72` for semantic-only fallback when lexical search finds zero matches, boosted by Europe PMC citation count and CVMFS release version count). On standard installs without `shelley[embeddings]`, falls back with a warning to **lexical** mode (coordination-weighted FTS5 BM25 over `name`, `cvmfs_id`, `edam_operations`, `edam_topics`, and `description`, with citation and release version boosts).

**Returns:** All matching tools, ranked best first, with installable `cvmfs_id`s, descriptions, and active search mode (`Mode: hybrid` or `Mode: lexical`), paginated in pages of 10.

---

## `build`

```bash
shelley build <tool_spec> [-i]
```

| Argument | Type | Required | Format |
|---|---|---|---|
| `tool_spec` | string | Yes | `<tool>`, `<tool>/<version>`, `<tool>:<version>--<hash>`, or a path to a text file of tool specs |
| `-i`, `--interactive` | flag | No | Choose and rename the module's aliases in the alias picker before building ([spec](alias-picker.md)). Needs an interactive terminal; not supported for a tools file |

When `tool_spec` is an existing file, each non-blank non-comment line is treated as a tool spec and built in sequence. See [Build multiple modules](../how-to/build-modules.md).

Installs an Lmod module for a tool from CVMFS via `shpc`. Creates a local registry entry if the version is absent from the upstream shpc-registry. Prompts for sudo if the module directory is not writable.

**Returns:** Build status output.

Requires CVMFS mounted. On BioShell, shelley loads the `shpc` and `singularity` modules itself.

---

## `clean`

```bash
shelley clean <tool>:<version> [-y]
```

| Argument | Type | Required | Format |
|---|---|---|---|
| `tool:version` | string | Yes | `<tool>:<version>` or `<tool>/<version>` — an explicit version is required; a full or short version string (e.g. `1.21` or `1.21--h96c455f_1`) is accepted as long as it resolves to exactly one installed build |
| `-y` | flag | No | Skip the confirmation prompt |

Uninstalls a specific installed tool version — the inverse of `build`. Removes the
`shpc`-managed module, wrappers and container artifacts, and the Lmod modulefile
symlink under `/apps/Modules/modulefiles/`; if that was the last installed version,
all of the tool's directories go too, including its local registry entry. Removal is
all-or-nothing. Prompts for confirmation before removing anything unless `-y` is
passed, then for sudo if the shared directories are not writable.

Running with no version, or a version that isn't installed, lists every currently
installed version of that tool instead of uninstalling anything:

```bash
shelley clean samtools
```
```
❌ shelley clean requires an explicit version, e.g. samtools:<version>.

Suggestion:
Currently installed versions of 'samtools':
  • 1.21--h96c455f_1

Re-run with one of these, e.g.:
shelley clean samtools:1.21--h96c455f_1
```

**Returns:** Clean status output, listing exactly what was removed.

See [docs/how-to/clean-modules.md](../how-to/clean-modules.md) for details, and
[docs/explanation/clean-design.md](../explanation/clean-design.md) for how the local
registry (`/apps/local/`) is handled.

---

## `interactive`

```bash
shelley interactive
```

Starts a REPL session. Available commands inside the REPL:

```
find <tool_name> [-v]
search <description>
build <tool_spec>
clean <tool>:<version> [-y]
help
quit / exit
```
