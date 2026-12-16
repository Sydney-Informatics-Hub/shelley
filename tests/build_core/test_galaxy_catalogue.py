"""GalaxyCatalogue

The same assertions run against a fixture mount (always) and, where marked ``cvmfs``,
against the live Galaxy mount with the bundled snapshot.
"""

import gzip
import importlib
import json
from pathlib import Path

import pytest

from shelley.errors import AmbiguousTag, MountUnavailable, TagNotFound, TagRequired
from shelley.galaxy.catalogue import GalaxyCatalogue
from shelley.tags import Tag

from .conftest import GOLDEN, MULLED, golden_entries

sh_build_galaxy = importlib.import_module("shelley.scripts.build_galaxy_cache")


@pytest.fixture
def catalogue(galaxy_mount, galaxy_snapshot):
    entries = golden_entries()
    return GalaxyCatalogue(
        snapshot=galaxy_snapshot(entries), mount=galaxy_mount(entries)
    )


def test_tags_are_newest_first(catalogue):
    tags = catalogue.tags("samtools")
    assert [t.raw for t in tags] == [
        "1.21--h50ea8bc_3",
        "1.10--h2e538c0_3",
        "1.9--h91753b0_8",
    ]


def test_unknown_tool_has_no_tags(catalogue):
    assert catalogue.tags("no-such-tool") == []


@pytest.mark.parametrize("tool", sorted(GOLDEN))
def test_resolve_without_version_is_latest(catalogue, tool):
    assert catalogue.resolve(tool).raw == GOLDEN[tool][1]


def test_resolve_exact_tag(catalogue):
    assert catalogue.resolve("samtools", "1.10--h2e538c0_3").raw == "1.10--h2e538c0_3"


def test_resolve_version(catalogue):
    assert catalogue.resolve("samtools", "1.10").raw == "1.10--h2e538c0_3"


def test_resolve_never_prefix_matches(catalogue):
    with pytest.raises(TagNotFound) as exc:
        catalogue.resolve("samtools", "1.1")
    assert exc.value.available == ["1.21", "1.10", "1.9"]


@pytest.mark.parametrize(
    ("tool", "version", "matches"),
    [
        ("seqtk", "1.5", ["1.5--h577a1d6_1", "1.5--h577a1d6_0"]),
        ("plink2", "2.00a5.12", ["2.00a5.12--h9948957_1", "2.00a5.12--h4ac6f70_0"]),
        (
            "bwa-mem2",
            "2.2.1",
            ["2.2.1--he70b90d_8", "2.2.1--he70b90d_7", "2.2.1--hd03093a_5"],
        ),
    ],
)
def test_resolve_version_with_several_builds_is_ambiguous(
    catalogue, tool, version, matches
):
    with pytest.raises(AmbiguousTag) as exc:
        catalogue.resolve(tool, version)
    assert exc.value.matches == matches


def test_resolve_mulled_without_tag(catalogue):
    with pytest.raises(TagRequired):
        catalogue.resolve(MULLED[0])
    assert catalogue.resolve(MULLED[0], MULLED[1][0]).raw == MULLED[1][0]


def test_t_coffee_spellings_are_two_containers_in_the_real_snapshot(tmp_path):
    """Known collision: Galaxy has both ``t_coffee`` and ``t-coffee`` as separate SIFs.

    Lookups treat ``-`` and ``_`` alike only when there is no exact match, so each
    spelling must still reach its own container. If a snapshot refresh merges or drops
    one of them, this test flags it for review.
    """
    cat = GalaxyCatalogue(mount=tmp_path)  # snapshot only; the mount is not needed
    assert {"t_coffee", "t-coffee"} <= cat.tool_ids()
    assert cat.name("t_coffee") == "t_coffee"
    assert cat.name("t-coffee") == "t-coffee"
    assert set(cat.tags("t_coffee")).isdisjoint(cat.tags("t-coffee"))


def test_lookup_is_case_and_separator_insensitive(catalogue):
    assert catalogue.resolve("Integron-Finder").raw == "2.0.6--py_0"
    assert catalogue.name("INTEGRON-FINDER") == "integron_finder"


def test_both_spellings_stay_distinct_containers(catalogue):
    assert catalogue.resolve("t_coffee").raw == "11.0.8--py_0"
    assert catalogue.resolve("t-coffee").raw == "13.46.0--h1"


def test_new_tag_on_the_mount_resolves_through_the_live_fallback(
    galaxy_mount, galaxy_snapshot
):
    snapshot = galaxy_snapshot([("samtools", "1.21--h50ea8bc_3")])
    mount = galaxy_mount([("samtools", "1.21--h50ea8bc_3"), ("samtools", "1.22--h1")])
    cat = GalaxyCatalogue(snapshot=snapshot, mount=mount)
    assert cat.resolve("samtools").raw == "1.21--h50ea8bc_3"  # what find shows
    assert cat.resolve("samtools", "1.22").raw == "1.22--h1"  # by name, from the mount


def test_new_tool_on_the_mount_resolves(galaxy_mount, galaxy_snapshot):
    cat = GalaxyCatalogue(
        snapshot=galaxy_snapshot([]), mount=galaxy_mount([("newtool", "0.1--0")])
    )
    assert cat.resolve("newtool").raw == "0.1--0"


def test_unknown_tool_is_not_found(catalogue):
    with pytest.raises(TagNotFound):
        catalogue.resolve("no-such-tool")


def test_verify_returns_the_sif_path(catalogue):
    tag = catalogue.resolve("integron-finder")
    assert (
        catalogue.verify("integron-finder", tag).name == "integron_finder:2.0.6--py_0"
    )


def test_verify_detects_a_tag_missing_from_the_mount(galaxy_mount, galaxy_snapshot):
    cat = GalaxyCatalogue(
        snapshot=galaxy_snapshot([("samtools", "1.21--h1")]), mount=galaxy_mount([])
    )
    with pytest.raises(TagNotFound):
        cat.verify("samtools", Tag("1.21--h1"))


def test_verify_without_the_mount(galaxy_snapshot, tmp_path):
    cat = GalaxyCatalogue(
        snapshot=galaxy_snapshot([("samtools", "1.21--h1")]), mount=tmp_path / "absent"
    )
    assert cat.resolve("samtools").raw == "1.21--h1"  # the snapshot still answers
    with pytest.raises(MountUnavailable):
        cat.verify("samtools", Tag("1.21--h1"))


def test_live_fallback_without_the_mount(galaxy_snapshot, tmp_path):
    cat = GalaxyCatalogue(snapshot=galaxy_snapshot([]), mount=tmp_path / "absent")
    with pytest.raises(MountUnavailable):
        cat.resolve("samtools")


def test_default_mount_follows_the_override(monkeypatch, tmp_path):
    monkeypatch.setenv("SHELLEY_CVMFS_PATH", str(tmp_path))
    assert GalaxyCatalogue().mount == Path(tmp_path)


@pytest.mark.cvmfs
def test_live_mount_contract():
    """The bundled snapshot and the live mount agree for a well-known tool."""
    cat = GalaxyCatalogue(mount=Path("/cvmfs/singularity.galaxyproject.org/all"))
    tag = cat.resolve("samtools")
    assert cat.verify("samtools", tag).exists()
    assert tag == max(cat.tags("samtools"))


def test_write_artifact_excludes_tagless_entries_from_tool_names(tmp_path):
    entries = [
        {
            "entry_name": "samtools:1.21--0",
            "tool_name": "samtools",
            "tag": "1.21--0",
            "path": "/x/samtools:1.21--0",
            "size_bytes": 1,
            "mtime": 0.0,
        },
        {
            "entry_name": "STAR:2.7.11b--0",
            "tool_name": "STAR",
            "tag": "2.7.11b--0",
            "path": "/x/STAR:2.7.11b--0",
            "size_bytes": 1,
            "mtime": 0.0,
        },
        {
            "entry_name": "bin",
            "tool_name": "bin",
            "tag": None,
            "path": "/x/bin",
            "size_bytes": 0,
            "mtime": 0.0,
        },
    ]
    out_path = tmp_path / "galaxy_singularity_cache.json.gz"

    sh_build_galaxy.write_artifact(entries, tmp_path, out_path)

    with gzip.open(out_path, "rt", encoding="utf-8") as f:
        got = json.load(f)["tool_names"]
    expect = ["STAR", "samtools"]
    assert got == expect


def test_tool_ids_uses_tool_names_without_building_index(catalogue):
    got = catalogue.tool_ids()

    assert "_entries" not in catalogue.__dict__
    assert "bin" not in got
    assert got == set(catalogue._index)


def test_tool_ids_falls_back_to_index_without_tool_names(tmp_path):
    snap = tmp_path / "galaxy_singularity_cache.json.gz"
    doc = {
        "generated_at": "test",
        "cvmfs_root": "test",
        "entry_count": 2,
        "entries": [
            {
                "entry_name": "Samtools:1.21--0",
                "tool_name": "Samtools",
                "tag": "1.21--0",
                "path": "/x/Samtools:1.21--0",
                "size_bytes": 1,
                "mtime": 0.0,
            },
            {
                "entry_name": "bin",
                "tool_name": "bin",
                "tag": None,
                "path": "/x/bin",
                "size_bytes": 0,
                "mtime": 0.0,
            },
        ],
    }
    with gzip.open(snap, "wt", encoding="utf-8") as f:
        json.dump(doc, f)

    got = GalaxyCatalogue(snapshot=snap, mount=tmp_path).tool_ids()
    expect = {"samtools"}
    assert got == expect


def test_real_snapshot_tool_ids_matches_index(tmp_path):
    cat = GalaxyCatalogue(mount=tmp_path)

    got = cat.tool_ids()
    assert got == set(cat._index)
    assert "bin" not in got
