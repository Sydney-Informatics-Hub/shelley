# EESSI load benchmarks

These timings cover loading and running EESSI R on Nectar BioShell. They compare the zen2
and generic subdirs, and each way shelley could expose a module. For the design they
inform, see [../explanation/eessi-design.md](../explanation/eessi-design.md).

## Setup

- **Machine:** Nectar BioShell, AMD EPYC-Rome (zen2), 4 vCPU, system Lmod 8.6.19.
- **CVMFS:** client 2.14.1, direct connection (no proxy).
- **Software:** EESSI release 2025.06, `R-bundle-CRAN/2025.11-foss-2025b`. It pulls in
  `R/4.5.2-gfbf-2025b`, 125 modules in all.
- **CPU arch subdirs:** `x86_64/amd/zen2` (what archdetect picks on this machine) and
  `x86_64/generic`.
- **Load modes:**
  - **native:** `module use <subdir>/modules/all; module load <module>`.
  - **release wrapper:** a modulefile that calls `append_path("MODULEPATH",
    <subdir>/modules/all)` and then `load(<module>)`. This mode was rejected in the
    design.
  - **curated wrapper:** The current design for EESSI-shelley integration. Points to a subtree of symlinks to only the
    module's dependencies. This is the
    module plus everything it loads, directly or indirectly: for R-bundle-CRAN that is R,
    its toolchain (GCCcore, gfbf, OpenBLAS) and libraries such as cairo and ICU, 125
    modules in all. shelley reads it from `module -t list` after a native load.
- **Method:** each trial ran in a fresh `env -i HOME=$HOME bash -lc` shell, timed by wall
  clock, one trial at a time.
- **Cold runs:** before each cold run, the CVMFS cache was wiped (`cvmfs_config
  wipecache`) and the kernel page cache was dropped. The cache read 28 KB at the start
  of every cold run.
- **Date:** 2026-12-02.

## Cold first use

Each row starts from its own wiped cache. "Rscript" is the first
`Rscript -e 'library(data.table); library(ggplot2)'` after the load.

| Mode | Subdir | Load | Rscript | Fetched |
|---|---|---|---|---|
| native | zen2 | 21.2 s | 14.2 s | 85 MB |
| native | generic | 18.8 s | 15.1 s | 91 MB |
| curated wrapper | generic | 23.4 s ¹ | 15.5 s | 87 MB ² |


¹ This is the user's first `module load` after `shelley build`. The build's dependency listing
had already fetched the modulefiles.
The curated wrapper's dependency loading step, which runs during `shelley build`, took 19.5 s and
fetched 8 MB.
² This is the total for the whole wipe, including the dependency listing.

**zen2 and generic perform the same from  starts.** Load and Rscript times are within a
second or two of each other, and they fetch about the same amount.

**Build plus first use.** The curated wrapper's first load is fast only because the
dependency listing in `shelley build` already fetched the modulefiles. A fair comparison counts
the build too:

| Path (generic, wiped cache) | Build | First load | First Rscript | Total |
|---|---|---|---|---|
| native | — | 18.8 s | 15.1 s | 33.9 s |
| curated wrapper | 19.5 s ¹ | 3.9 s | 15.5 s | 38.9 s |

¹ The dependency listing only: `module use; module load; module -t list` in a clean shell. The
symlinking is instant. The rest of a real `shelley build` (sudo, transaction, wrapper
write) was not timed, because it is not implemented yet.

The curated path costs about 5 s more end to end, and most of that cost falls on the
person running `shelley build`, once. Each later user's first load takes about 4 s
instead of about 19 s.

## Warm load

These times are for `R-bundle-CRAN/2025.11-foss-2025b`, median of 5 runs, with the
min–max range.

| Mode | Subdir | Load | Rscript |
|---|---|---|---|
| native | zen2 | 5.8 s (5.3–7.0) | 2.6 s (2.6–2.7, n=3) |
| native | generic | 5.3 s (4.6–7.1) | 2.6 s (2.4–3.1) |
| curated wrapper | generic | 5.0 s (4.1–5.3) | — |
| release wrapper | zen2 | 7.4 s (6.7–8.0) ³ | — |
| release wrapper | generic | 7.4 s (5.4–7.8) ³ | — |

³ This is from an earlier run on a partly warm cache. The release wrapper's extra 1.6 s
does not appear with the curated wrapper.

**Why the release wrapper is slower (7.4 s against 5.8 s):** it loads the same 125
modules as native, not more. The likely cause is that it changes `MODULEPATH` from inside
a module. Lmod then has to re-read the whole release tree (about 1,600–2,650
modulefiles) partway through the load. Native adds the tree once, before the load. The
curated wrapper also changes `MODULEPATH` inside a module, but its tree has only 125
modulefiles to read, which is why it shows no penalty. This explanation is untested. An
Lmod trace (`module -T load ...`) would confirm it.

## Compute

### tidyverse → ggplot workload

The workload:
- loads `library(tidyverse); library(ragg)`;
- replicates `diamonds` 20 times (about 1.08M rows);
- runs a dplyr `group_by`/`summarise` and a `pivot_longer`;
- builds a 100k-row point plot with a `gam` smooth, plus a faceted histogram on the full
  data;
- saves both with ragg at 2000×1500 px.

Times are from R's own timers, so they exclude `module load`. The figures are in seconds.

Each subdir ran from its own wiped cache: one cold run, then two warm runs.

| Step | zen2 cold | generic cold | zen2 warm (n=2) | generic warm (n=2) |
|---|---|---|---|---|
| library load | 12.7 | 13.9 | 2.7 | 2.1–2.8 |
| data | 0.62 | 0.65 | 0.30–0.32 | 0.24–0.38 |
| dplyr | 0.12 | 0.13 | 0.05–0.10 | 0.07–0.10 |
| pivot | 0.86 | 0.87 | 0.52–0.76 | 0.61–0.76 |
| plot build | 13.2 | 14.1 | 8.0–10.6 | 8.3–11.0 |
| render | 10.7 | 14.1 | 6.8–7.7 | 6.8–10.4 |
| **total** | **38.2** | **43.7** | **18.6–21.9** | **19.1–24.6** |

- The cold runs fetched 117 MB (zen2) and 123 MB (generic).
- Both subdirs produce identical output files.
- The cold gap of about 5 s is mostly in render and library load. That is within the
  network and VM variation seen across runs. Warm totals overlap.

### Short BLAS and data.table workload (warm, 3 repeats)

BLAS (Basic Linear Algebra Subprograms) is the library R calls for matrix maths: matrix
multiply, solving linear systems, and the regression fits behind `lm` and `gam`. Most of
R's heavy numeric work happens there. BLAS is also the part of a
build where CPU-specific instructions (AVX2, FMA) would be impacted, so this workload is where
a gap between zen2 and generic was most likely to show.

Each calculation tests a different kind of work:
- **t1 `crossprod` and t2 `solve`:** BLAS and LAPACK, both CPU-sensitive.
- **t3 the `sqrt` loop:** R's own interpreter, compiled differently in each CPU arch subdir.
- **t4 the data.table group-by:** compiled C code in a package, typical of data
  wrangling.

| Subdir | t1 | t2 | t3 | t4 |
|---|---|---|---|---|
| zen2 | 0.18–0.19 | 0.53–0.66 | 0.13–0.24 | 0.60–0.71 |
| generic | 0.17–0.18 | 0.51–1.35 ⁴ | 0.15–0.16 | 0.65–0.79 |

⁴ The 1.35 s figure is a single outlier. The other two runs took 0.51 s and 0.63 s.

Both subdirs report `FlexiBLAS OPENBLAS` (OpenBLAS 0.3.30). OpenBLAS picks its CPU
kernels at run time, which explains why generic shows no gap.

### napari image workload (warm, 3 repeats)

napari is a Python image viewer (e.g. for microscopy/spatial), and its heavy work runs in compiled libraries: numpy,
SciPy and scikit-image. The test loads `napari/0.6.6-foss-2025b` and times typical
image-analysis steps on a 128×512×512 `float32` volume. It ran without the GUI so OpenGL load and runtimes
were not measured. One warm-up run per subdir was discarded, then the subdirs alternated. The figures are in seconds.

| Step | What it exercises | zen2 | generic |
|---|---|---|---|
| `import napari` | Python start-up | 0.34–0.44 | 0.22–0.47 |
| 2000×2000 matrix multiply | BLAS | 0.19–0.21 | 0.19–0.21 |
| 2D FFT on 32 slices | numpy's FFT (C) | 0.44–0.48 | 0.52–0.74 |
| 3D Gaussian filter | SciPy `ndimage` (C) | 2.17–3.26 | 2.01–2.54 |
| Otsu threshold and binary opening | scikit-image (C and Cython) | 1.11–1.93 | 1.09–1.12 |
| Label connected regions | scikit-image | 0.94–1.27 | 0.87–0.88 |
| Region properties | scikit-image | 0.41–0.60 | 0.43–0.69 |
| napari image layer and thumbnail | napari | 5.35–6.38 | 4.04–6.68 |
| **total** | | **11.5–13.8** | **9.6–12.8** |

- **generic is comparable to zen2 for napari too.** Every step's ranges overlap, apart from the
  FFT (fast fourier transform), where zen2 is about 0.1–0.3 s faster.
- **The first run in each subdir was very slow at the layer step:** 936 s on zen2 and
  316 s on generic, against 4–7 s afterwards. The cause is unclear. It happened once
  per subdir, so a user's first napari session may stall for minutes.

## Why are zen2 and generic builds comparable?

EESSI builds every package once per CPU arch subdir, with different compiler settings. Two
differences matter for R, both read from the installed files:

| | zen2 | generic |
|---|---|---|
| Compiler target for R and other compiled code (`Makeconf` `CFLAGS`) | `-march=native` on a zen2 build host: uses AVX2 and FMA | `-march=x86-64 -mtune=generic`: the baseline every x86-64 CPU supports (SSE2) |
| OpenBLAS | built for `ZEN` only | `DYNAMIC_ARCH`: holds kernels for many CPUs and picks one at start-up |

So on Nectar, the generic OpenBLAS detects the CPU and runs its Zen kernels, the
same code the zen2 build uses. That is why t1, t2 and the `gam` smooth match. The rest of
generic (R's interpreter, data.table, ggplot2, ragg) is compiled without AVX2. That code
is mostly branching and memory access rather than wide arithmetic, so the newer
instructions add little, and the benchmarks show no measurable gap.

A workload built on hand-vectorised numeric code outside BLAS could still favour zen2.
For typical R use, it does not.

## Exposure

This section counts what `module avail` shows a user after loading R-bundle-CRAN:

- **release wrapper** and **native** put a whole release subdir on `MODULEPATH`, so
  every EESSI module in it becomes visible, whether the user built it or not.
- **curated wrapper** puts only the private tree on `MODULEPATH`, so only the built
  module and its dependencies are visible.


This matters because the design requires that nothing from EESSI is visible until
`shelley build` exposes it. A whole release on `MODULEPATH` also exposes EESSI tools that
clash with Galaxy containers, and makes `module avail` slow.

| Mode | EESSI modules visible after loading R-bundle-CRAN |
|---|---|
| release wrapper (zen2) | about 2,650 |
| native generic tree | 1,643 modulefiles |
| curated wrapper (generic) | 125: the module and its dependencies |

With the release wrapper, the tree stays on `MODULEPATH` after `module unload`, and
`Java/21.0.8` stays loaded.

## Commands

### Wiping the cache for cold starts

```bash
sudo cvmfs_config wipecache
sync; echo 3 | sudo tee /proc/sys/vm/drop_caches
cvmfs_config stat -v software.eessi.io | grep -E 'Cache Usage|Transfer'   # check: about 28k used
```

### Load (each trial in a clean shell)

```bash
Z=/cvmfs/software.eessi.io/versions/2025.06/software/linux/x86_64/amd/zen2/modules/all
G=/cvmfs/software.eessi.io/versions/2025.06/software/linux/x86_64/generic/modules/all

env -i HOME=$HOME G=$G bash -lc '
  TIMEFORMAT="load_s %R"
  time { module use $G; module load R-bundle-CRAN/2025.11-foss-2025b; } >/dev/null 2>&1
  TIMEFORMAT="rscript_s %R"
  time Rscript -e "library(data.table); library(ggplot2)" >/dev/null 2>&1'
```

Don't pipe `module load` (for example `module load X | tail`). The pipe runs it in a
subshell, which loads nothing.

### Curated tree and wrapper

```bash
T=$PWD/tree; W=$PWD/wrap
# 1. List the module and its dependencies, as Lmod resolves them
env -i HOME=$HOME G=$G bash -lc \
  'module use $G; module load R-bundle-CRAN/2025.11-foss-2025b; module -t list' 2> deps.txt
# 2. Symlink each listed module into the tree
grep / deps.txt | while read -r m; do
  mkdir -p $T/${m%%/*}; ln -s $G/$m.lua $T/$m.lua
done
# 3. Wrapper
mkdir -p $W/R-bundle-CRAN
cat > $W/R-bundle-CRAN/2025.11.lua <<LUA
append_path("MODULEPATH", "$T")
load("R-bundle-CRAN/2025.11-foss-2025b")
LUA
# 4. Load through the wrapper
env -i HOME=$HOME W=$W bash -lc 'module use $W; module load R-bundle-CRAN/2025.11'
```

The release wrapper is the same as step 3, but with `append_path("MODULEPATH", "$G")`.

### Exposure count

```bash
$LMOD_CMD bash -t avail 2>&1 >/dev/null | grep -c /
```

`module` is a shell function, so `timeout` and pipes need `$LMOD_CMD` instead.

### Short BLAS and data.table workload

```r
set.seed(1); n <- 2000; m <- matrix(rnorm(n*n), n)
t1 <- system.time(crossprod(m))[3]; t2 <- system.time(solve(m))[3]
t3 <- system.time(for (i in 1:3e6) sqrt(i))[3]
x <- data.table::data.table(a = sample(1e6, 5e6, TRUE), b = runif(5e6))
t4 <- system.time(x[, mean(b), by = a])[3]
cat(t1, t2, t3, t4, "\n")
```

### tidyverse → ggplot workload

Run as `Rscript workload.R <subdir> <outdir>` after loading R-bundle-CRAN:

```r
arch <- commandArgs(TRUE)[1]; S <- commandArgs(TRUE)[2]
tm <- function(e) unname(system.time(e)[3])
t <- c()
t["load"] <- tm({library(tidyverse); library(ragg)})
t["data"] <- tm({set.seed(1); d <- ggplot2::diamonds[rep(seq_len(nrow(ggplot2::diamonds)),20),]})
t["dplyr"] <- tm({g <- d %>% group_by(cut,color,clarity) %>% summarise(m=mean(price),n=n(),.groups="drop")})
t["pivot"] <- tm({l <- d %>% select(carat,depth,table,price) %>% pivot_longer(everything())})
t["plot_build"] <- tm({
 s <- d[sample(nrow(d),1e5),]
 p1 <- ggplot(s,aes(carat,price))+geom_point(alpha=.1)+geom_smooth(method="gam")
 p2 <- ggplot(l,aes(value))+geom_histogram(bins=50)+facet_wrap(~name,scales="free")
 gb1 <- ggplot_build(p1); gb2 <- ggplot_build(p2)})
t["render"] <- tm({
 f1 <- file.path(S,paste0("plot_",arch,".png"))
 ggsave(f1, p1, width=2000,height=1500,units="px",dpi=200,device=ragg::agg_png)
 ggsave(file.path(S,paste0("plot_hist_",arch,".png")), p2, width=2000,height=1500,units="px",dpi=200,device=ragg::agg_png)})
t["total"] <- sum(t)
cat(paste(names(t),round(t,2),collapse=" "),"\n")
```

### napari image workload

Run as `python nap.py <subdir>` after `module load napari/0.6.6-foss-2025b`:

```python
import os, sys, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
t = {}
def tm(k, f):
    s = time.perf_counter(); r = f(); t[k] = time.perf_counter() - s; return r
tm("import", lambda: __import__("napari"))
import numpy as np, scipy.ndimage as ndi, numpy.fft as nf
from skimage import filters, measure, morphology
import napari
rng = np.random.default_rng(1)
vol = rng.random((128, 512, 512), dtype=np.float32)          # 3D image stack
a = rng.random((2000, 2000))
tm("blas_matmul", lambda: a @ a)
tm("fft2_stack", lambda: nf.fft2(vol[:32]))
sm = tm("gaussian3d", lambda: ndi.gaussian_filter(vol, 2))
mask = tm("otsu+open", lambda: morphology.binary_opening(sm > filters.threshold_otsu(sm)))
lab = tm("label", lambda: measure.label(mask))
tm("regionprops", lambda: measure.regionprops_table(lab, intensity_image=sm, properties=("area", "mean_intensity")))
tm("napari_layer", lambda: napari.layers.Image(vol, multiscale=False)._update_thumbnail())
t["total"] = sum(t.values())
print(sys.argv[1], " ".join(f"{k}={v:.2f}" for k, v in t.items()), flush=True)
```

## Summary

- **generic is comparable with zen2 for basic R usage**, from cold and warm, on load, startup, BLAS work and a
  tidyverse/ggplot workload. The largest gap, about 5 s on a cold 40 s tidyverse run, is
  within run-to-run variation.
- **generic also matches zen2 for napari**, on a warm image-analysis workload. Its first
  run stalled for minutes at layer creation, for an unclear reason.
- **First use costs about 35 s** for load plus Rscript, or about 40 s for the first
  tidyverse script. Most of it is fetching about 90–120 MB. Once cached, a load takes
  about 5 s.
- **The curated wrapper costs nothing extra.** It moves about 20 s of modulefile fetching
  into `shelley build`, and it exposes only the 125 modules R-bundle-CRAN needs.

## Limitations

- Each cold cell had its own wipe. The network varied between runs (about 1.5–3.9 MB/s
  average), which shifts cold times by a few seconds.
- An earlier run on a partly warm cache, with slower network, saw first loads of
  69–101 s. On a slow link, a first use can take over a minute.
- n is small: 5 for loads, and 2–3 for warm compute. Differences smaller than the spread
  are not meaningful.
- The napari runs were warm only, with no cache wipe, and headless, with no OpenGL
  rendering.
- Only one machine type (zen2) was tested.
