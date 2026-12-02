# EESSI design

Design for exposing software from the EESSI CVMFS repository (`/cvmfs/software.eessi.io`)
through shelley, alongside the Galaxy container corpus. This is a design for review, not an
implementation plan. For the existing build and search flows, see
[build-design.md](build-design.md) and [search-design.md](search-design.md).

## Summary and recommendation

EESSI becomes a second source in shelley. A maintainer script reads the EESSI modulefiles
for an allowlist of tools, across both current EESSI stacks (2025.06 and 2026.06). It
writes a gzipped JSON corpus that ships with shelley, like the Galaxy snapshot. The corpus
includes each R module's package list, so `shelley find <cran-package>` can name the
bundles that contain the package. `shelley build R` writes a three-line Lmod wrapper in
the existing modulefiles directory on the BioShell. The wrapper appends the stack's `modules/all` to
`MODULEPATH` and loads the exact EESSI module. No init script and no `EESSI_*` variables
are needed. A build is a single file write, with no shpc and no container.
**R 4.6.2 is not in EESSI.** The newest is R 4.6.1, with R-bundle-CRAN 2026.07, both in
stack 2026.06.

## Findings

Each finding names where its evidence came from: subagent runs (**S1**–**S6**, listed
below) or a check the orchestrator re-ran (**O**). Scratch scripts are in the session
scratchpad.

| Run | Model | Task |
|---|---|---|
| S1 | haiku | EESSI layout and arch detection (item 1) |
| S2 | haiku | Allowlisted tools and versions (item 2) |
| S3 | haiku | BioShell inventory (item 7) |
| S4 | haiku | shelley architecture brief |
| S5 | sonnet | R-bundle-CRAN enumeration (item 4) |
| S6 | sonnet | No-init recipe, toolchain coupling, Lmod collisions (items 3, 5, 6) |

### 1. CVMFS layout and CPU arch

- **Versions:** `versions/` has `2023.06`, `2025.06` and `2026.06`.
- **Module path:** `versions/<V>/software/linux/x86_64/<vendor>/<uarch>/modules/all`, with
  a `generic/` fallback and an `accel/` tree for GPUs.
- **Which subdir this VM gets:** EESSI picks the subdir from CPU flags using
  `versions/<V>/init/eessi_archdetect.sh cpupath`. On Nectar BioShell (AMD EPYC-Rome, AVX2, no
  AVX-512) it returns `x86_64/amd/zen2`.
- **The arch set changes between yearly version.** 2025.06 added zen5, and 2026.06 added
  Intel graniterapids. zen2 exists in all three releases.

### 2. Allowed tools

EESSI contains minimal bioinformatics tools that overlap with the Galaxy collection.
To avoid conflicts (e.g. shelley build from the wrong FS), I suggest providing an explicit
list of EESSI modules in the interim.

These are the zen2 subdirs.

| Tool | 2025.06 | 2026.06 |
|---|---|---|
| R | 4.4.2-gfbf-2024a, 4.5.1-gfbf-2025a, 4.5.2-gfbf-2025b | 4.6.1-gfbf-2026.1 |
| R-bundle-CRAN | 2024.11-foss-2024a, 2025.10-foss-2025a, 2025.11-foss-2025b | 2026.07-foss-2026.1 |
| R-bundle-Bioconductor | 3.20 (R 4.4.2), 3.22 (R 4.5.1), 3.22 (R 4.5.2) | 3.23 (R 4.6.1) |
| RStudio-Server | 2024.12.0+467 (R 4.4.2) | — |
| Python | 3.12.3, 3.13.1, 3.13.5 | 3.14.2 |
| Python-bundle-PyPI | 2024.06, 2025.04, 2025.07 | 2026.04 |
| Jupyter-bundle (+ JupyterLab, JupyterNotebook, jupyter-server, JupyterHub) | 20251112 | 20260909 |
| Nextflow / snakemake / napari / uv | 26.04.0 / 9.22.0 / 0.6.6 / 0.7.13 | — |
| code-server / Julia | 4.143.1 / 1.12.2 | — |

**R 4.6.2: not available.** Searching `ls -d versions/*/.../modules/all/R/4.6*` finds only
`4.6.1-gfbf-2026.1`. There are three ways to get 4.6.2:
- wait for a future EESSI stack;
- ask EESSI upstream, through the software-layer repository;
- manual build per-BioShell

Many module versions do not exist in `2026.06`. Unclear whether this is because
there were no releases, or have not been added yet.

### 3. Minimal no-init recipe

The EESSI usage requires initialising an environment for an entire release. This presents
several problems, such as introducing conflicting modules across EESSI and Galaxy such as BWA, FastQC, Salmon, other bioinformatics tools and general software (R, python). To control this, do not init
the whole EESSI yearly release, but expose and use individual modules as needed. This follows the
existing shelley build implementation.

```bash
module use /cvmfs/software.eessi.io/versions/2026.06/software/linux/x86_64/amd/zen2/modules/all
module load R-bundle-CRAN/2026.07-foss-2026.1
Rscript -e 'library(data.table); sessionInfo()'
# R version 4.6.1 (2026-06-24), x86_64-pc-linux-gnu, data.table 1.18.4, FlexiBLAS OPENBLAS
```

The 2025.06 equivalent (`R-bundle-CRAN/2025.11-foss-2025b`) gives R 4.5.2 and data.table
1.17.8. The recipe works with the system Lmod 8.6.19 for these reasons:

- The modulefiles reference no `EESSI_*` variables.
- Each binary carries its own releases's compat loader and RPATH, so `LD_LIBRARY_PATH` stays
  empty. For example, `readelf` on R shows the interpreter
  `versions/2026.06/compat/linux/x86_64/lib64/ld-linux-x86-64.so.2`.
- A cold load takes about 45 s. Later loads take about 6 s.

**What sourcing `init/bash` adds that the recipe skips:**
- It swaps in EESSI's own Lmod 9.4.5 and replaces the `module` function.
- It sets `LMOD_RC` and `LMOD_PACKAGE_PATH` for the EESSI SitePackage hooks.
- It sets about 17 `EESSI_*` variables.
- It puts the `host_injections` site modules in front of the stack on `MODULEPATH`.
- It prepends the compat layer's `usr/bin` to `PATH`, which shadows system tools.
- It adds `{EESSI <V>}` to the prompt.
- It runs accelerator detection.

Nothing visibly broke without these. The recipe loses the accel/GPU module paths, the
`host_injections` overrides and the site hooks, and BioShell uses none of them.

### 4. Enumerating R packages

Every EasyBuild R modulefile has an `extensions("name/ver,...")` line. Parsing that one
line is exact and takes milliseconds, and the same parse works on both releases.

| Method | Result |
|---|---|
| **Lua `extensions(...)` (recommended)** | 1153 / 1178 / 1182 / 1210 packages for CRAN 2024.11 / 2025.10 / 2025.11 / 2026.07 |
| `.eb` `exts_list` | Same names, but parsing it properly needs a Python parser; a regex also picks up checksum tuples |
| `*/DESCRIPTION` scan | Identical to `extensions(...)`, but it took 313 s on cold CVMFS for one bundle |
| `installed.packages()` | Not needed, because the cheaper methods agreed |

The `R` module also has an `extensions(...)` list for the packages it ships itself
(askpass, bslib, cli, …). R-bundle-Bioconductor has the same line, and the same parse
works on it. Seurat, for example, is not in any CRAN bundle but is in every Bioconductor
bundle (5.5.1 in 3.23, 5.3.1 in 3.22), as checked by O. So v1 indexes all three: R,
R-bundle-CRAN and R-bundle-Bioconductor.

**Decision on the EESSI docs repository** (`docs/available_software/detail/*.md`): it
holds the same description, homepage, versions and extensions. The modulefile is the
source, because it reflects exactly what is installed and needs no network. The docs page
URL is printed in `find` as a "more info" link. The docs repo is not parsed.

### 5. Toolchain coupling

Each bundle pins one R through `depends_on("R/...")`:
- 2026.07-foss-2026.1 → R/4.6.1-gfbf-2026.1 (GCCcore 15.2.0, Python 3.14.2, 140 modules)
- 2025.11-foss-2025b → R/4.5.2-gfbf-2025b (GCCcore 14.3.0, 125 modules)

Every EESSI module has `conflict("<its own name>")`, and the modules use no `family()`. So
loading a different R swaps about 50 dependency modules, and leaves the bundle loaded on
the wrong toolchain. That breaks the bundle with no warning.

### 6. Interaction with Lmod and shelley modules

- **Default version across directories:** Lmod picks the highest version over every
  `MODULEPATH` directory, not the first directory. A container `R/9.9.9` would beat EESSI
  R, and EESSI `R/4.6.1` beats the image's `R/4.3.3`. Directory order matters only with
  `LMOD_TMOD_FIND_FIRST`.
- **Modules from mixed releases.** Loading `R/4.6.1` (2026.06) and then `Nextflow`
  (2025.06) swaps Java 21 for Java 25 under R, with only a "dependent module not loaded"
  notice. The run should use one stack per session.
- **`module purge`** restores `PATH` and unloads everything. EESSI sets no sticky modules.
- **Variables that leak into conda and container Python:** `PYTHONPATH`, `R_LIBS_SITE`,
  `JAVA_HOME`, `CPATH`, `LIBRARY_PATH` and `PKG_CONFIG_PATH`. `module purge` resets all of
  them. `LD_LIBRARY_PATH` and `LD_PRELOAD` stay empty.
- **`module avail` across a whole EESSI tree is slow.** It took more than 120 s with no
  spider cache. This is another reason to avoid putting the trees on `MODULEPATH`
  globally.
- **Wrapper test:** a module `R/4.6.1` that runs `append_path("MODULEPATH", <tree>)`
  and then `load("R/4.6.1-gfbf-2026.1")` works with `module load R`, and `Rscript` reports
  4.6.1. The wrapper doesn't stay loaded, though. Lmod allows one module per name, so the
  EESSI `R` replaces it. The appended path stays until `module purge`.

### 7. Prepackaged BioShell modules

| Tool | Installed as | Version | EESSI equivalent |
|---|---|---|---|
| R | apt `r-base-core`, plus Lmod `R/4.3.3` in `/apps/Modules/modulefiles` | 4.3.3 | R 4.5.2 / 4.6.1 |
| RStudio Server | apt, service disabled; Lmod `rstudio/2026.06.0` | 2026.06.0 | RStudio-Server 2024.12 (2025.06 only) |
| Jupyter | apt (notebook 6.4.12); Lmod `jupyter/2026.07` | — | Jupyter-bundle |
| Python | apt | 3.12.3 | Python 3.12–3.14 |
| snakemake | apt; Lmod `snakemake/7.32.4` | 7.32.4 | snakemake 9.22.0 (2025.06) |
| Nextflow | Lmod `nextflow/26.04.6` only | 26.04.6 | Nextflow 26.04.0 (2025.06) |
| uv | manual `/opt/uv` | 0.12.0 | uv 0.7.13 |
| Singularity | manual `/opt/singularity` | CE 4.5.0 | — |
| conda, Julia, code-server | absent | — | Julia, code-server (2025.06) |

Lmod is 8.6.19 from apt. `MODULEPATH` is
`/etc/lmod/modules:/apps/Modules/modulefiles:/opt/Modules/modulefiles`. EESSI is mounted,
but nothing sources it. Future images will drop the pre-installed R, Python, Nextflow and
similar modules in favour of CVMFS, so this design targets that end state.

## Design

### Source and corpus

- **New maintainer script and entry point:** `shelley/scripts/build_eessi_corpus.py`,
  run as `shelley-build-eessi`, next to `shelley-build-galaxy`.
- **Monthly refresh:** `.github/workflows/refresh-data.yml` already mounts CVMFS with
  `cvmfs-contrib/github-action-cvmfs`. Add `software.eessi.io` to `cvmfs_repositories`.
  The EESSI client config may also need to be supplied there; this is unverified. Until
  then, maintainers run the script by hand on a BioShell VM.
- **What the script reads:** the allowlist, plus, for each stack, the modulefiles in that
  stack's `modules/all`. For each modulefile it reads `whatis` Description and Homepage,
  `depends_on("R/...")` and `extensions(...)`.
- **What it writes:** `shelley/data/eessi_corpus.json.gz`.
- **Which arch tree to snapshot:** the corpus snapshots one reference tree,
  `x86_64/amd/zen2`. The tool lists match across uarch trees.
- **Runtime source:** nothing scans the mount at runtime. Instead, the corpus is loaded
  by `EessiCatalogue`, a small class beside `GalaxyCatalogue` that offers the same
  methods: `resolve()` for versions and the default version, and `installed()`, which
  checks for an existing wrapper file. It also supplies the metadata (description,
  homepage). `services.find` asks both catalogues. Result objects gain a `source` field
  (`galaxy` or `eessi`), and `build` and `clean` dispatch on it: shpc for Galaxy, the
  wrapper write for EESSI. This is the one new abstraction. `Resolved` currently assumes
  a SIF path, so EESSI results need a module name instead, or a sibling dataclass.

### Allowlist file

The allowlist is `shelley/data/eessi_allowlist.txt`: one EESSI module name or glob per
line, with `#` comments. Maintainers edit it, and the script exposes every version it
finds in every listed stack. The stacks are listed at the top of the file.

```text
# stacks: 2025.06 2026.06
R
R-bundle-CRAN
R-bundle-Bioconductor
RStudio-Server
Python
Python-bundle-PyPI
Jupyter-bundle
Jupyter-*
JupyterLab
JupyterNotebook
Nextflow
snakemake
napari
uv
code-server   # low priority
Julia         # low priority
```

### Corpus schema

The corpus mirrors the Galaxy snapshot's top level: `generated_at`, `eessi_root`,
`stacks`, `ref_arch`, `entry_count` and `entries`. It adds `schema_version: 1`, because
the existing corpora have no version field.

```json
{"stack": "2026.06", "name": "R-bundle-CRAN", "version": "2026.07-foss-2026.1",
 "module": "R-bundle-CRAN/2026.07-foss-2026.1", "description": "Bundle of R packages from CRAN",
 "homepage": "https://www.r-project.org/", "r": "4.6.1-gfbf-2026.1",
 "extensions": {"data.table": "1.18.4", "ggplot2": "4.0.3"}}
```

- `extensions` is filled only for R, R-bundle-CRAN and R-bundle-Bioconductor. It is about
  1,200 entries per bundle, roughly 150 KB of JSON over all bundles before gzip.
- `schema_version` is optional, but it is cheap and lets loaders reject old files.
- `EessiCatalogue` inverts it in memory into a package → [(module, version, stack)] map,
  which is the CRAN package → bundle mapping.

### `find` output

- **Tool name match:** for a tool name such as `shelley find R`, the hits from all sources
  are listed together, and each source is shown on the panel or row, as either `galaxy` or
  `eessi 2026.06`. EESSI rows show the version, the stack, and the Installed tick for an
  existing wrapper. The Install hint is `shelley build R/4.6.1`.
- **Package name match:** when a query matches an R package rather than a tool, `find`
  prints which bundles contain it, newest first. For example, for `shelley find
  data.table`:

  ```text
  data.table is an R package (EESSI)
    1.18.4  R-bundle-CRAN/2026.07-foss-2026.1  (eessi 2026.06, R 4.6.1)
    1.17.8  R-bundle-CRAN/2025.11-foss-2025b   (eessi 2025.06, R 4.5.2)
    ...
  Install: shelley build R-bundle-CRAN
  ```

### `build` and `clean`

- **What `shelley build <Name>[/<version>]` writes:** a wrapper at
  `/apps/Modules/modulefiles/<Name>/<short-version>.lua`, in the directory container
  modules already use. The wrapper is three lines:

  ```lua
  whatis("Description: R 4.6.1 from EESSI 2026.06 (built by shelley)")
  append_path("MODULEPATH", "/cvmfs/software.eessi.io/versions/2026.06/software/linux/x86_64/amd/zen2/modules/all")
  load("R/4.6.1-gfbf-2026.1")
  ```

- **Wrapper version name:** the short version is the EESSI version with the toolchain
  suffix removed, for example `4.6.1`. When that collides, as with Bioconductor `3.22`
  twice in 2025.06, the full EESSI version is used.
- **Default version:** the newest version over both stacks.
- **Which arch the wrapper points at:** at build time, shelley runs
  `eessi_archdetect.sh cpupath`, a stock EESSI script, and writes that arch into the
  wrapper.
- **What a build skips:** there is no shpc, no container and no registry entry. A build
  still uses `sudo` and the existing `BuildTransaction`, because `/apps` is shared.
- **`clean`:** removes the one wrapper file and prunes empty directories. The rules for
  an exact version and for confirming before `sudo` are unchanged.
- **Users load it the same way as containers:** `module load R`.

### Source precedence

Precedence decides which source a bare `shelley build <name>` resolves to, and which
source `find` lists first. Galaxy wins for bioinformatics tools. EESSI wins for the
general-purpose allowlist: R, the R bundles, Python, Jupyter, RStudio, uv, napari,
code-server and Julia. **Proposal:** Nextflow and snakemake are EESSI-first. They are
workflow engines that start containers themselves, so they work better as host software
than inside a container. **The rule is allowlist membership.** If a name, compared case-insensitively, is in the
EESSI allowlist, EESSI wins. Otherwise Galaxy wins. A bioinformatics tool is therefore
EESSI-first only if a maintainer adds it to the allowlist. There is no separate
precedence config. The other source's version stays reachable by its exact version, for
example `shelley build nextflow/<galaxy-tag>`.

## Options considered

**No-init `module use` (chosen) vs sourcing init vs the `EESSI/<V>` module.**
- `module use` needs no variables, and the binaries are self-contained through the compat
  loader and RPATH.
- Sourcing init swaps Lmod, shadows system tools on `PATH` and changes the prompt.
  `module purge` doesn't undo it.
- The `EESSI/<V>` module (`module use /cvmfs/software.eessi.io/init/modules`) also works
  with the system Lmod, and `module purge` removes it cleanly. Its `conflict("EESSI")`
  would enforce one stack at a time. But it adds `LMOD_RC`, site hooks and the compat
  `PATH`. It is the fallback if the hooks are ever needed.

**Thin shelley wrapper (chosen) vs EESSI's own modulefile.**
- Symlinking EESSI's `.lua` into `/apps/Modules/modulefiles` would mirror the container
  `Lmod.link`. But its `depends_on` entries resolve only if the whole stack tree is
  already on `MODULEPATH`. That puts all of EESSI in front of users, uncurated, and makes
  `module avail` slow.
- The wrapper exposes only what was built, and adds the tree only on load.
- **Caveat:** the wrapper and the EESSI module share a name, so Lmod replaces the wrapper
  with the EESSI module on load (finding 6). The right R is loaded, but there are two side
  effects:
  - `module list` shows `R/4.6.1-gfbf-2026.1`, not `R/4.6.1`.
  - The stack tree stays on `MODULEPATH` until `module purge`. This is a small change to
    the user's environment, against the "don't clobber" principle.
- **Not yet tested:** switching between two built wrappers, for example `module load
  R/4.5.2` and then `module load R`. Test this before implementing.

## Risks and gaps

- **R 4.6.2 is missing.** The newest R is 4.6.1 (2026.06).
- **2026.06 is incomplete.** RStudio-Server, Nextflow, snakemake, napari, uv,
  code-server and Julia exist only in 2025.06. RStudio-Server is built on R 4.4.2.
- **Mixing stacks** breaks dependencies with no warning (finding 6). Each wrapper only
  adds its own stack, but a user loading tools from both stacks still mixes them.
- **Arch is baked in at build time.** A wrapper built on zen2 and used on another CPU
  works. A wrapper built on a newer CPU, such as zen4 with AVX-512, and used on zen2
  would crash with illegal instructions. This matters if `/apps` is captured into an
  image and the image runs on a different Nectar flavour.
- **EESSI stack bumps** need a corpus refresh and an edit to the stacks line. Existing
  wrappers keep working, because old stacks stay on CVMFS.
- **Cold CVMFS:** the first load of R-bundle-CRAN takes about 45 s.
- **Environment leakage:** `PYTHONPATH` and `R_LIBS_SITE` from EESSI modules can disturb
  conda or container Python while the modules are loaded.
- **Version collision:** EESSI `R/4.6.1` and a container module named `R` would compete
  under Lmod's highest-version rule. Galaxy tools are named `r-base` and so on, so the
  risk is low.
- **Today vs the planned image:** today the image's `R/4.3.3`, `nextflow` and `snakemake`
  modules sit in the same directory as the wrappers. A wrapper wins by version, except
  that EESSI Nextflow 26.04.0 loses to the image's `nextflow/26.04.6` (Lmod names are
  case-sensitive, so these are two separate tools). Once future images drop those
  modules, EESSI becomes the only `R`/`Python`/`Nextflow`, and these clashes go away.
- **Python vs conda:** a loaded `Python/3.14.2` wrapper sets `PYTHONPATH`, which can
  break a conda environment activated in the same shell. `module purge` is the fix, and
  the build hint should mention it.

## Open questions for the maintainer

1. Is the same-name wrapper behaviour acceptable, where `module list` shows the EESSI full
   name and the tree stays on `MODULEPATH` until purge? The alternative is a distinct
   wrapper name such as `R-eessi`, which breaks `module load R`.
2. Should shelley enforce one stack per session? One way is a shared `eessi-stack/<V>`
   module with `family("eessi")` that each wrapper depends on. This is extra machinery.
3. Should the arch be detected at build time and baked in (proposed), or pinned to
   `generic` for portability across flavours, at a performance cost?
4. Should RStudio-Server (R 4.4.2 only) and the 2025.06-only tools stay exposed, given
   the mixed-stack risk with R 4.6.1?
5. Should `find <pkg>` also cover Python-bundle-PyPI packages? v1 covers the three R
   modules only.
