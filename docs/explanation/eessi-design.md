# EESSI design

Design for exposing software from the EESSI CVMFS repository (`/cvmfs/software.eessi.io`)
through shelley, alongside the Galaxy container corpus. This is a design for review, not an
implementation plan. For the existing build and search flows, see
[build-design.md](build-design.md) and [search-design.md](search-design.md).

## Proposed implementation

* EESSI becomes a second source in shelley. This iteration covers release 2025.06 only,
  because it is the most complete. R is the test case.
* A maintainer script reads the EESSI modulefiles for an allowlist of tools and writes a
  gzipped JSON corpus that ships with shelley, like the Galaxy snapshot. The corpus holds
  each R module's package list, so `shelley find <r-package>` can name the modules that
  contain the package.
* Nothing from EESSI is visible to `module avail` or `module load` until `shelley build`
  exposes it.
* `shelley build R` creates a curated tree: symlinks to the EESSI modulefile and its
  dependencies, in a shelley-owned directory. It also writes a three-line wrapper in
  `/apps/Modules/modulefiles` that adds that tree to `MODULEPATH` and loads the EESSI
  module. The user runs `module load R`, as for containers.
* Users never choose a release or subdir; shelley picks them. `find` shows the source
  of each hit (`galaxy` or `eessi-2025.06`) in a Source column.
* No init script and no `EESSI_*` variables are needed. Builds use the `generic` subdir,
  which ran as fast as zen2 for R in the
  [benchmarks](../reference/eessi-benchmarks.md).

Note: **R 4.6.2 is not in EESSI.** The newest is R 4.6.1, in release 2026.06. This
iteration defaults to R 4.5.2 from 2025.06.

## Findings

### 1. CVMFS layout and CPU arch

- **Releases:** `versions/` has `2023.06`, `2025.06` and `2026.06`.
- **Module path:** `versions/<release>/software/linux/x86_64/<vendor>/<uarch>/modules/all`,
  with a `generic/` fallback and an `accel/` tree for GPUs.
- **Selecting CPU arch:** EESSI picks the CPU arch subdir from CPU flags using
  `versions/<release>/init/eessi_archdetect.sh cpupath`. On Nectar BioShell (AMD
  EPYC-Rome, AVX2, no AVX-512) it returns `x86_64/amd/zen2`. Unchecked on Nirin, but shelley
  always uses `generic`, so the choice doesn't depend on the cloud.
- **generic performs the same as zen2 for R.** The benchmarks timed module load,
  `Rscript` startup, BLAS and data.table work, and a tidyverse → ggplot workload (about
  19–29 s warm on both). The numbers are in
  [eessi-benchmarks.md](../reference/eessi-benchmarks.md). R's heavy work runs in
  OpenBLAS, which picks CPU kernels at run time, so the zen2 build gains nothing
  measurable. shelley therefore always uses `generic`, which runs on every Nectar flavour.
- **The arch set changes between releases.** 2025.06 added zen5, and 2026.06 added Intel
  graniterapids. `generic` exists in every release.

### 2. Allowed tools

EESSI contains a few bioinformatics tools that overlap with the Galaxy collection. To stop
`shelley build` taking a tool from the wrong source, shelley only exposes an explicit
allowlist of EESSI modules (see [Allowlist file](#allowlist-file)).

Allowlisted tools in the zen2 subdirs. Spot checks of intel/haswell and generic found the
same gaps, so the gaps depend on the release, not the subdir.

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
- wait for a future EESSI release;
- ask EESSI upstream, through the software-layer repository;
- build it manually on each BioShell, as you would on a laptop.

Seven allowlisted tools in 2025.06 are missing from 2026.06: RStudio-Server, Nextflow,
snakemake, napari, uv, code-server and Julia. It is unclear whether EESSI will add them
later.

### 3. Loading EESSI modules without the init script

EESSI's documented setup initialises a whole release, which puts every module on
`MODULEPATH`. Many of those modules conflict with Galaxy containers, including
bioinformatics tools (BWA, FastQC, Salmon) and general software (R, Python). shelley
should only expose the tools a user has built with `shelley build`. So shelley does not
initialise the release.

The test below checks that EESSI modules load at all without init. A single `module use`
of the release's `modules/all` is enough:

```bash
module use /cvmfs/software.eessi.io/versions/2026.06/software/linux/x86_64/amd/zen2/modules/all
module load R-bundle-CRAN/2026.07-foss-2026.1
Rscript -e 'library(data.table); sessionInfo()'
# R version 4.6.1 (2026-06-24), x86_64-pc-linux-gnu, data.table 1.18.4, FlexiBLAS OPENBLAS
```

The 2025.06 equivalent (`R-bundle-CRAN/2025.11-foss-2025b`) gives R 4.5.2 and data.table
1.17.8.

`module use` on `modules/all` still makes the whole release visible in `module avail`, so
shelley does not use it as is. It puts a curated tree on `MODULEPATH` instead, holding
only the built tool and its dependencies (finding 6, and [`build` and
`clean`](#build-and-clean)).

The recipe works with the system Lmod 8.6.19 for these reasons:

- The modulefiles reference no `EESSI_*` variables.
- Each binary carries its own release's compat loader and RPATH, so `LD_LIBRARY_PATH`
  stays empty. For example, `readelf` on R shows the interpreter
  `versions/2026.06/compat/linux/x86_64/lib64/ld-linux-x86-64.so.2`.
- A first use of R-bundle-CRAN fetches about 90 MB and takes about 35 s (load plus
  Rscript) on either subdir. It can exceed a minute on a slow link. Warm loads take
  about 5 s (see
  [benchmarks](../reference/eessi-benchmarks.md)).

**What sourcing `init/bash` adds that would be skipped in the shelley implementation:**
- It swaps in EESSI's own Lmod 9.4.5 and replaces the `module` function.
- It sets `LMOD_RC` and `LMOD_PACKAGE_PATH` for the EESSI SitePackage hooks.
- It sets about 17 `EESSI_*` variables.
- It puts the `host_injections` site modules in front of the release on `MODULEPATH`.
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
bundle (5.3.1 in both 2025.06 3.22 bundles). So v1 indexes all three: R, R-bundle-CRAN
and R-bundle-Bioconductor.

**Decision on the EESSI docs repository** (`docs/available_software/detail/*.md`): it
holds the same description, homepage, versions and extensions. The modulefile is the
source, because it reflects exactly what is installed and needs no network. The docs repo
will not be parsed.

### 5. Coupled dependency versions

Each bundle pins one R version through `depends_on("R/...")`:
- 2025.11-foss-2025b → R/4.5.2-gfbf-2025b (GCCcore 14.3.0, 125 modules)
- 2026.07-foss-2026.1 → R/4.6.1-gfbf-2026.1 (GCCcore 15.2.0, Python 3.14.2, 140 modules)

Every EESSI module has `conflict("<its own name>")`, and the modules use no `family()`. So
loading a different R swaps about 50 dependency modules, and leaves the bundle loaded on
the wrong toolchain. That breaks the bundle with no warning.

### 6. Interaction with Lmod and shelley modules

- **Default version across directories:** Lmod picks the highest version over every
  `MODULEPATH` directory, not the first directory. A container `R/9.9.9` would beat EESSI
  R, and EESSI `R/4.5.2` beats the image's `R/4.3.3`. Directory order matters only with
  `LMOD_TMOD_FIND_FIRST`.
- **Modules from mixed releases.** Loading `R/4.6.1` (2026.06) and then `Nextflow`
  (2025.06) swaps Java 21 for Java 25 under R, with only a "dependent module not loaded"
  notice. Covering one release avoids this.
- **`module purge`** restores `PATH` and unloads everything. EESSI sets no sticky modules.
- **Variables that leak into conda and container Python:** `PYTHONPATH`, `R_LIBS_SITE`,
  `JAVA_HOME`, `CPATH`, `LIBRARY_PATH` and `PKG_CONFIG_PATH`. `module purge` resets all of
  them. `LD_LIBRARY_PATH` and `LD_PRELOAD` stay empty.
- **`module avail` across a whole EESSI tree is slow.** It took more than 120 s with no
  spider cache.
- **A wrapper onto the release's `modules/all` exposes everything.** A module `R/4.6.1`
  that calls `append_path("MODULEPATH", <modules/all>)` and then
  `load("R/4.6.1-gfbf-2026.1")` works with `module load R`. But `module avail` then lists
  about 2,650 EESSI modules, and the path stays until `module purge`.
- **A curated tree exposes only the build.** With `R/4.5.2-gfbf-2025b` (2025.06,
  generic) loaded natively, `module -t list` lists the module and its dependencies: 56
  modules. Symlinking those 56 modulefiles into a private directory, and pointing the
  wrapper at that directory, works. Bare `module load R` loads EESSI R 4.5.2, and
  `module avail` shows only those 56 modules. For R-bundle-CRAN 2025.11 the module and
  its dependencies come to 125 modules, and the curated wrapper loaded it fastest of all
  the modes tested.
- **The wrapper hands over to the EESSI module.** Lmod allows one module per name, so the
  EESSI `R` replaces the wrapper `R` on load. `module list` shows `R/4.5.2-gfbf-2025b`.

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
similar modules in favour of CVMFS, so this design targets that end state. Some EESSI
versions are older than the pre-installed ones, including RStudio Server (2024.12 against
2026.06.0), Nextflow (26.04.0 against 26.04.6) and uv (0.7.13 against 0.12.0).

## Design

### Source and corpus

- **New maintainer script and entry point:** `shelley/scripts/build_eessi_corpus.py`,
  run as `shelley-build-eessi`, next to `shelley-build-galaxy`.
- **Monthly refresh:** `.github/workflows/refresh-data.yml` already mounts CVMFS with
  `cvmfs-contrib/github-action-cvmfs`. Add `software.eessi.io` to `cvmfs_repositories`.
  The EESSI client config may also need to be supplied there; this is unverified. Until
  then, maintainers run the script by hand on a BioShell VM.
- **What the script reads:** the allowlist and the modulefiles in the release's
  `generic/modules/all`. For each modulefile it reads the `whatis` Description and
  Homepage, `depends_on("R/...")` and `extensions(...)`.
- **What it writes:** `shelley/data/eessi_corpus.json.gz`.
- **Runtime source:** nothing scans the mount at runtime. Instead, the corpus is loaded
  by `EessiCatalogue`, a small class beside `GalaxyCatalogue` that offers the same
  methods: `resolve()` for versions and the default version, and `installed()`, which
  checks for an existing wrapper file. It also supplies the metadata (description,
  homepage). `services.find` asks both catalogues. Result objects gain a `source` field
  (`galaxy` or `eessi`), and `build` and `clean` dispatch on it: shpc for Galaxy, the
  curated tree for EESSI. This is the one new abstraction. `Resolved` currently assumes a
  SIF path, so EESSI results need a module name instead, or a sibling dataclass.

### Allowlist file

The allowlist is `shelley/data/eessi_allowlist.txt`: one EESSI module name or glob per
line, with `#` comments. Maintainers edit it. The script exposes every version it finds in
the listed release. The first line names the release, so moving to a new release is a
one-line change followed by a corpus refresh.

```text
# release: 2025.06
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

When a module exists in both sources, always use the one from the EESSI allowlist. Then the bioinformatics
tools will always be sourced from Galaxy.

### Corpus schema

The corpus mirrors the Galaxy snapshot's top level: `generated_at`, `eessi_root`,
`release`, `subdir`, `entry_count` and `entries`. It also adds `schema_version: 1`, which
is optional but cheap, and lets loaders reject old files.

```json
{"name": "R-bundle-CRAN", "version": "2025.11-foss-2025b",
 "module": "R-bundle-CRAN/2025.11-foss-2025b", "description": "Bundle of R packages from CRAN",
 "homepage": "https://www.r-project.org/", "r": "4.5.2-gfbf-2025b",
 "extensions": {"data.table": "1.17.8", "ggplot2": "4.0.0"}}
```

- `extensions` is filled for R, R-bundle-CRAN and R-bundle-Bioconductor, about 1,200
  entries per bundle. Python-bundle-PyPI packages are added the same way once the R
  version works.
- `EessiCatalogue` inverts it in memory into a package → [(module, version)] map.

### `find` output

Users should not have to understand EESSI or choose a release, but they should see where a
hit comes from. So `find` keeps its usual table for every kind of hit and adds a
**Source** column: `galaxy` for containers, and `eessi-<release>` for EESSI modules.
shelley still picks the release itself.

- **Tool name match:** `shelley find R` lists the hits from both sources together in the
  usual table:

  ```text
  Tool    Version  Source         Installed
  R       4.5.2    eessi-2025.06  ✗
  R       4.5.1    eessi-2025.06  ✗
  r-base  4.3.3    galaxy         ✓
  Install: shelley build R
  ```

- **Package name match:** when the query matches an R package rather than a tool, `find`
  prints one line naming the package, then the same table, listing the modules that
  contain the package, newest first. A **Package** column gives the package's version in
  each module. For example, for `shelley find data.table`:

  ```text
  data.table is an R package. It is included in:
  Tool           Version             Package  Source         Installed
  R-bundle-CRAN  2025.11-foss-2025b  1.17.8   eessi-2025.06  ✗
  R-bundle-CRAN  2025.10-foss-2025a  1.17.8   eessi-2025.06  ✗
  R-bundle-CRAN  2024.11-foss-2024a  1.16.2   eessi-2025.06  ✗
  Install: shelley build R-bundle-CRAN
  ```

- With `-v`, `find` also shows the full EESSI module name and the CVMFS path, as it shows
  the container path today.

### `build` and `clean`

`shelley build <Name>[/<version>]` writes two files under `/apps`:

1. **The curated tree:** one folder per built module, for example
   `/apps/shelley/software.eessi.io/2025.06/R-bundle-CRAN-2025.11/`. It is system-wide, like every shelley
   build, and not on the default `MODULEPATH`. shelley loads the module natively in a subprocess (`module use
   <generic>/modules/all; module load <module>; module -t list`). That gives the
   module and its dependencies as Lmod resolves them, so shelley doesn't parse
   dependencies itself.
   It then symlinks each listed modulefile into that folder. Modules shared between
   builds, such as `GCCcore`, get a symlink in each folder that needs them.
2. **The shelley wrapper:** `/apps/Modules/modulefiles/<Name>/<short-version>.lua`, in the
   directory container modules already use.

   The wrapper copies the EESSI module's `whatis` Description word for word from the
   corpus, so `module whatis R` reads the same as EESSI's own module. A Lua comment
   records that shelley wrote the file:

   ```lua
   -- Built by shelley from EESSI 2025.06 R/4.5.2-gfbf-2025b
   whatis("Description: R is a free software environment for statistical computing and graphics.")
   append_path("MODULEPATH", "/apps/shelley/software.eessi.io/2025.06/R-4.5.2")
   load("R/4.5.2-gfbf-2025b")
   ```

- **Wrapper version name:** the short version is the EESSI version with the toolchain
  suffix removed, for example `4.5.2`. When that collides, as with Bioconductor `3.22`
  twice in 2025.06, the full EESSI version is used.
- **Default version:** the newest version in the release.
- **CPU arch subdir:** always `generic` (finding 1).
- **Tree location:** one root per CVMFS repository under `/apps/shelley/`, named after
  the repository, so every source follows the same pattern:

  ```text
  /apps/
  ├── Modules/modulefiles/<tool>/<version>.lua   ← what users load, for every source
  └── shelley/
      ├── singularity.galaxyproject.org/
      │   ├── shpc/{modules,wrappers,containers,views,settings.yml}
      │   └── registry/<uri>/container.yaml
      ├── software.eessi.io/
      │   └── 2025.06/<Name>-<version>/   ← symlinked EESSI modulefiles
      └── data.galaxyproject.org/          ← reserved; not exposed yet
  ```

  The trees are not on the default `MODULEPATH`. Putting them in
  `/apps/Modules/modulefiles` would show all 125 dependencies, such as `GCCcore` and
  `Python`, in `module avail`.
- **Name clash:** the EESSI module replaces the wrapper on load (finding 6). This is
  accepted for this iteration.
- **What a build skips:** there is no shpc, no container and no registry entry. A build
  still uses `sudo` and the existing `BuildTransaction`, because `/apps` is shared.
- **`clean`:** removes the wrapper and the module's tree folder, then prunes empty
  directories. The rules for an
  exact version and for confirming before `sudo` are unchanged.

## Options considered

**No-init `module use` (chosen) vs sourcing init vs the `EESSI/<V>` module.**
- `module use` needs no variables, and the binaries are self-contained through the compat
  loader and RPATH.
- Sourcing init swaps Lmod, shadows system tools on `PATH` and changes the prompt.
  `module purge` doesn't undo it.
- The `EESSI/<V>` module (`module use /cvmfs/software.eessi.io/init/modules`) also works
  with the system Lmod, and `module purge` removes it cleanly. But it puts the whole
  release on `MODULEPATH` and adds `LMOD_RC`, site hooks and the compat `PATH`. It is the
  fallback if the hooks are ever needed.

**Curated tree (chosen) vs a wrapper onto the release tree vs symlinking only the EESSI
modulefile.**
- **Rejected: a wrapper that appends the release's `modules/all`.** It is simplest, but
  after one load it exposes about 2,650 modules until `module purge` (finding 6).
- **Rejected: symlinking only the EESSI modulefile into `/apps/Modules/modulefiles`.**
  Its `depends_on` entries resolve only if the whole release tree is on `MODULEPATH`.
- The curated tree exposes only what was built and what it depends on, and Lmod works
  out that list. The cost is a symlink set to manage on build and clean.

**generic (chosen) vs the detected subdir.** The detected subdir (zen2 here) gave no
measurable speed-up for R (finding 1). A tree built on a newer CPU would also crash on an
older Nectar flavour.

## Risks and gaps

- **R 4.6.2 is missing.** The newest R is 4.6.1 (2026.06, not yet covered).
- **2026.06 is incomplete.** Seven allowlisted tools exist only in 2025.06.
- **Some EESSI versions are older** than BioShell's current ones (finding 7). Dropping
  the pre-installed modules would downgrade RStudio Server, Nextflow and uv.
- **New EESSI releases** need a release-line edit and a corpus refresh. Existing wrappers
  and trees keep working, because old releases stay on CVMFS.
- **A built module can break if EESSI changes it later.** `shelley build` records the
  module's dependencies when it runs. If EESSI later edits a published module to depend
  on something else, that dependency is missing from the curated tree, and the load
  fails until the tool is rebuilt. It is unverified whether EESSI ever edits published
  modules.
- **Cold CVMFS:** a user's first use of R-bundle-CRAN takes about 35 s, or over a minute
  on a slow link. Listing the dependencies during `shelley build` adds about 20 s cold
  ([benchmarks](../reference/eessi-benchmarks.md)).
- **The Galaxy paths move.** `/apps/shpc` becomes
  `/apps/shelley/singularity.galaxyproject.org/shpc`, and `/apps/local` becomes
  `.../registry`. The `SHELLEY_SHPC_BASE` and `SHELLEY_LOCAL_REGISTRY` overrides make
  this a default change in code, but modules already built on a VM need a one-off
  migration: move the folders and re-point the `/apps/Modules/modulefiles` symlinks.
  `build-design.md` and `data-sources.md` need updating to match.
- **Two built modules loaded together** put the same dependency, such as `GCCcore`, on
  `MODULEPATH` twice, from two tree folders. Lmod should use the first copy. This is
  untested.
- **Environment leakage:** `PYTHONPATH` and `R_LIBS_SITE` from EESSI modules can disturb
  conda or container Python while the modules are loaded. `module purge` is the fix, and
  the build hint should mention it.
- **Today vs the planned image:** today the image's `R/4.3.3`, `nextflow` and `snakemake`
  modules sit in the same directory as the wrappers. A wrapper wins by version, except
  that EESSI Nextflow 26.04.0 loses to the image's `nextflow/26.04.6` (Lmod names are
  case-sensitive, so these are two separate tools). Once future images drop those
  modules, these clashes go away.

## Open issues (parked)

1. **Mixing releases.** Adding 2026.06 brings back the mixed-release problem (finding 6).
   Options include one curated tree per release with `family("eessi")`, or allowing only
   one release.
2. **Which release a tool comes from** once two releases are covered, for example R 4.6.1
   from 2026.06 next to RStudio-Server from 2025.06.
3. **Missing versions.** EESSI encourages contributions; see [adding
   software](https://www.eessi.io/docs/adding_software/overview/). Fred has contacted
   the dev team for an update on release cadences for R and R packages.
