---
name: writing-tests
description: The house style for pytest tests in the shelley repo — flat parametrised test functions, got/expect naming, paired positive/negative tests, and the mocked vs @pytest.mark.cvmfs tiers. Use this whenever you add, extend, rewrite or review a test in this repo, including when the request sounds like "add a test for X", "cover this edge case", "the suite misses Y", "port these manual checks", or "de-duplicate these tests" — and before writing the first test function, not after.
---

# Writing tests for shelley

Flat, heavily parametrised functions, no classes, modelled on cogent3's
`test_moltype.py`. A reader should see every case a function handles in one list, and
add a case by adding a row.

**The committed tests carry the style — read the nearest one before writing.** This file
covers the decisions reading them won't settle.

- `tests/build_core/test_build_resolve.py` — stacked parametrize, got/expect, a local
  recording helper, `match=` on a user-facing message
- `tests/build_core/test_build_registry.py` — a paired negative test
  (`test_not_plan_registry_hit_runs_guts`)
- `tests/build_core/test_build_picker_inputs.py` — tuple argnames, one row per branch
- `tests/build_core/test_exposer.py` — a test growing rows instead of near-copies
- `tests/build_core/test_build_cvmfs.py` — the integration tier

## First: find what already covers it

New tests restating an existing test with different data are how this suite rots; a
previous round added ~35 tests that had to be deleted again.

Grep for the behaviour as well as the name (`grep -rn "parse_resolved\|AmbiguousTag"
tests`). **A case differing only in tool name, tag or fixture data is a row, not a
test** — add it to the existing `parametrize` list, keeping that test's argnames and
comment style. Write a new function only when the behaviour is new: a different branch,
error, or observable effect.

The existing coverage is often in another file, so search before concluding there is
none. Re-run the whole file afterwards: widening a shared fixture (`GOLDEN` in
`tests/build_core/conftest.py`) feeds other tests at once.

The opposite mistake costs just as much: **a unit with no tests of its own gets its own
module**, rather than being folded into a loosely related file to avoid adding one. And
leave existing test files where they are — a restyle is an edit in place. Move or rename
one only if you were asked to.

## Where it goes

This is where a *new* test file goes, not a reason to relocate an existing one.

| Area | File | Why |
|---|---|---|
| Build core: catalogue, exposer, registry, services, CLI | `tests/build_core/` | Has the fake Galaxy mount and snapshot fixtures, and the `fakes.py` doubles |
| Alias picker (Textual app) | `tests/test_select_aliases.py` | Async pilot tests live together |
| Everything else | `tests/test_<area>.py` | |

## Tiers: mocked by default

Default tests run in CI with no mount, no network, no root, no shpc. Mock the registry,
guts, singularity, CVMFS and lmod with `monkeypatch` or the existing doubles. Inject
doubles through the constructor (`ShpcExposer(registry=..., shpc=...)`) rather than
patching module globals.

Markers, registered in `tests/conftest.py`, are for tests that genuinely need the real
thing: `@pytest.mark.cvmfs` (live Galaxy mount), `@pytest.mark.network` (GitHub),
`@pytest.mark.shpc`, `@pytest.mark.no_shared_root_redirect` (opt out of tmp build
roots).

An integration test must skip itself cleanly when its dependencies are missing — follow
the `real_env` fixture in `test_build_cvmfs.py`. A test that errors on a laptop because
singularity is absent is a broken test. Use pinned tags; never assert on "latest"
against the live mount.

## The four that get dropped

Everything else about the style you can copy from the exemplars. These are the ones that
go missing when writing a new file from scratch:

**Call through a module alias.** Import the module, not the function:

```python
from shelley.galaxy import catalogue as sh_catalogue

got = sh_catalogue.resolve(spec).tag.raw
```

`from shelley.galaxy.catalogue import resolve` and a bare `resolve(...)` hides which
layer the call belongs to. No imports inside test functions.

**Name the values `got` and `expect`,** with the expectation a literal — in an
assignment, or as the `expect` column of a tuple-argname `parametrize`. Never compute
the expectation with the implementation's own logic; a literal also shows the next
reader what the real data looks like.

**Pair the positive with a negative,** as two functions:
`test_resolve_prompts_for_multi_build` and `test_not_resolve_prompts_for_single_build`. The negative half is where
regressions hide — a change making everything prompt still passes the positive test.

**Check errors specifically.** `pytest.raises(TagNotFound)`, never bare `Exception`, and
`match=` when the wording is what the user sees:

```python
with pytest.raises(sh_errors.TagNotFound, match="not found in Galaxy CVMFS"):
    sh_services.resolve(spec, catalogue)
```

`pytest.warns(...)` for warnings, not captured stdout.

## Reuse these doubles

Writing a fresh fake when one exists grows a second, divergent set of test
infrastructure.

| Thing | Where | What it gives you |
|---|---|---|
| `galaxy_mount`, `galaxy_snapshot` | `tests/build_core/conftest.py` | A fake mount of empty `tool:tag` files and a matching snapshot — or make them disagree on purpose |
| `GOLDEN`, `golden_entries()` | `tests/build_core/conftest.py` | Hard version-ordering cases; adding a tool feeds the catalogue tests automatically |
| `FakeRegistry`, `FakeShpc` | `tests/build_core/fakes.py` | An upstream registry (or an unreachable one), and an shpc that writes what the real one writes |
| `snapshot()`, `changes()` | `tests/build_core/roots_snapshot.py` | "Nothing was written" assertions over the build roots |
| `_shared_roots_in_tmp` | `tests/conftest.py` | Autouse: redirects `/apps` into tmp. Free |

Keep other helpers local to the module; promote to `conftest.py` only when a second file
needs one.

## Before handing over

Run `uv run pytest -q tests/<file>`, show the result, then `uv run ruff format` and
`uv run ruff check` on it.

Then check each test calls the function its name claims — copy-paste between
near-identical tests silently retargets the assert, which is the bug the original
exemplar had.

One file, or one logical group, at a time, then stop for review. Never commit or push —
the user handles git.
