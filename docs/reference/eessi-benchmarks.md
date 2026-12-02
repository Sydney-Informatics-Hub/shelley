# EESSI load benchmarks

These timings cover loading EESSI R on Nectar BioShell, comparing each way shelley could
expose it. For the design they inform, see
[../explanation/eessi-design.md](../explanation/eessi-design.md).

## Setup

- **Machine:** Nectar BioShell, AMD EPYC-Rome (zen2), 4 vCPU, system Lmod 8.6.19.
- **CVMFS:** client 2.14.1, direct connection (no proxy), cache 2.3 GB of 4.2 GB in use.
- **Software:** EESSI release 2025.06, with `R-bundle-CRAN/2025.11-foss-2025b` (which
  pulls in `R/4.5.2-gfbf-2025b`) and plain `R/4.5.2-gfbf-2025b`.
- **Subdirs:** `x86_64/amd/zen2` (what archdetect picks on this machine) and
  `x86_64/generic`.
- **Load modes:**
  - **EasyBuild native:** `module use <subdir>/modules/all; module load <module>`.
  - **shelley wrapper:** a modulefile that calls `append_path("MODULEPATH",
    <subdir>/modules/all)` and then `load(<module>)`.
- **Method:** each trial ran in a fresh `env -i HOME=$HOME bash -lc` shell, timed with
  bash `time`, one trial at a time. Warm cells are the median of 5 runs.
- **Date:** 2026-12-02.

## Load time

The table times `R-bundle-CRAN/2025.11-foss-2025b`. Warm cells show the median with the
min–max range.

| Mode | Subdir | Cold (first load) | Warm |
|---|---|---|---|
| native | generic | 100.7 s | 5.73 s (5.30–7.77) |
| native | zen2 | 69.2 s ¹ | 5.80 s (5.29–6.73) |
| wrapper | generic | not measured ² | 7.40 s (5.44–7.78) |
| wrapper | zen2 | not measured ² | 7.39 s (6.67–7.96) |

Plain `R/4.5.2-gfbf-2025b`, warm:

| Subdir | native | wrapper |
|---|---|---|
| zen2 | 2.37 s | 2.54 s |
| generic | 2.63 s | 2.46 s |

¹ This figure is for `R-bundle-CRAN/2024.11-foss-2024a`, the only zen2 bundle not yet
loaded. R and its dependencies were already cached, so it is only partly cold.
² Native ran first and warmed the cache. The wrapper fetches no extra files, so its cold
load should equal native's plus the warm overhead.

A cold load downloaded about 6–7 MB from CVMFS (`cvmfs_config stat -v
software.eessi.io`). Almost all of the cold time is CVMFS latency, not volume.

## Rscript startup

The test is `Rscript -e 'library(data.table); library(ggplot2)'` after a native load.

| Subdir | First run | Warm median (n=5) |
|---|---|---|
| zen2 | 63.4 s | 2.83 s |
| generic | 97.7 s | 2.98 s |

The first run is cold for the R package files, even when the module tree is warm.

## Compute

The workload is a 2000×2000 `crossprod` (t1), a `solve` on the same matrix (t2), a
3-million-step `sqrt` loop (t3) and a 5-million-row data.table group-by (t4). It ran warm,
3 repeats each. The figures are times in seconds.

| Subdir | t1 | t2 | t3 | t4 |
|---|---|---|---|---|
| zen2 | 0.18–0.19 | 0.53–0.66 | 0.13–0.24 | 0.60–0.71 |
| generic | 0.17–0.18 | 0.51–1.35 ³ | 0.15–0.16 | 0.65–0.79 |

³ The 1.35 s figure is a single outlier. The other two runs took 0.51 s and 0.63 s.

Both subdirs report `FlexiBLAS OPENBLAS` (OpenBLAS 0.3.30) for BLAS and LAPACK. OpenBLAS
picks its CPU kernels at run time, so the generic build shows no measurable compute gap
for this workload.

## Exposure after a wrapper load

- `module -t avail` lists about 2,650 EESSI modules. The whole zen2 tree is visible, not
  only R.
- After `module unload R-bundle-CRAN`, the tree stays on `MODULEPATH`, and
  `Java/21.0.8` stays loaded.

## Summary

- **The cold first load dominates.** It takes 60–100 s, against 2–7 s once cached.
- **generic matches zen2** for R load, startup and compute on this workload.
- **The wrapper adds about 1.6 s** to the bundle load and nothing measurable for plain R.
  The cause has not been investigated.
- **A wrapper that appends the release tree exposes all of EESSI.** That breaks the rule
  that nothing is visible before `shelley build`.

## Limitations

- The CVMFS cache was not wiped, so "cold" means "not yet cached on this client".
- n=5 is small. Medians that differ by less than the warm spread are not meaningful.
- The compute workload is short and BLAS-heavy. Workloads that use code compiled with
  zen2-specific instructions (AVX2 auto-vectorisation outside BLAS) may show a gap.
- Only one machine type (zen2) was tested.
