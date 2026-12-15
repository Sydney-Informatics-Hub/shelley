"""What `shelley build -i` hands the alias picker, and what it builds from the answer."""

import pytest

from shelley.galaxy import exposer as sh_exposer
from shelley.galaxy import registry as sh_registry
from shelley.tags import Tag

from . import fakes

REGISTRY = {
    "quay.io/biocontainers/bcftools": {
        "tags": {"1.23.1--hb2cee57_0": "sha256:a"},
        "aliases": {
            "bcftools": "/usr/local/bin/bcftools",
            "tabix": "/usr/local/bin/tabix",
        },
    },
}
GUTS = [
    {"name": "bcftools", "command": "bcftools"},
    {"name": "kinit", "command": "kinit"},  # guts noise reaches the picker unticked
]


@pytest.fixture
def sif(tmp_path):
    path = tmp_path / "bcftools.sif"
    path.touch()
    return path


URI = "quay.io/biocontainers/bcftools"
# Saved by an earlier -i build of another tag: tabix unticked, bcftools renamed.
SAVED = [
    {"name": "bcf", "command": "/usr/local/bin/bcftools"},
    {"name": "old", "command": "/opt/old"},  # no longer discovered
]


@pytest.fixture
def saved_entry():
    sh_registry.LocalRegistry().write(
        URI,
        {"docker": URI, "tags": {"1.5--0": "local"}, "aliases": SAVED},
        sh_registry.Marker("1.5--0", SAVED, False),
    )


def make_exposer():
    return sh_exposer.ShpcExposer(
        registry=fakes.FakeRegistry(REGISTRY),
        shpc=fakes.FakeShpc(),
        discover=lambda sif, keep=None: list(GUTS),
    )


def recording_curate(seen):
    def curate(rows, source):
        seen.append((rows, source))
        return rows

    return curate


@pytest.mark.parametrize(
    ("tag", "expect"),
    [
        (
            "1.23.1--hb2cee57_0",  # registry hit → guts, registry aliases ticked
            (
                [
                    {
                        "name": "bcftools",
                        "command": "/usr/local/bin/bcftools",
                        "ticked": True,
                    },
                    {"name": "kinit", "command": "kinit", "ticked": False},
                    {
                        "name": "tabix",
                        "command": "/usr/local/bin/tabix",
                        "ticked": True,
                    },
                ],
                "registry",
            ),
        ),
        (
            "1.6--1",  # registry miss → guts, nothing ticked
            (
                [
                    {"name": "bcftools", "command": "bcftools", "ticked": False},
                    {"name": "kinit", "command": "kinit", "ticked": False},
                ],
                None,
            ),
        ),
    ],
)
def test_plan_curate_receives_aliases(sif, tag, expect):
    got = []
    make_exposer().plan("bcftools", Tag(tag), sif, curate=recording_curate(got))
    assert got == [expect]


@pytest.mark.parametrize(
    ("tag", "expect"),
    [
        (
            "1.23.1--hb2cee57_0",  # registry hit: saved wins, tabix stays unticked
            (
                [
                    {
                        "name": "bcf",
                        "command": "/usr/local/bin/bcftools",
                        "ticked": True,
                    },
                    {"name": "kinit", "command": "kinit", "ticked": False},
                    {"name": "old", "command": "/opt/old", "ticked": True},
                ],
                "saved",
            ),
        ),
        (
            "1.6--1",  # registry miss: saved ticked the same way
            (
                [
                    {
                        "name": "bcf",
                        "command": "/usr/local/bin/bcftools",
                        "ticked": True,
                    },
                    {"name": "kinit", "command": "kinit", "ticked": False},
                    {"name": "old", "command": "/opt/old", "ticked": True},
                ],
                "saved",
            ),
        ),
    ],
)
def test_plan_curate_prefers_saved_aliases(sif, saved_entry, tag, expect):
    got = []
    make_exposer().plan("bcftools", Tag(tag), sif, curate=recording_curate(got))
    assert got == [expect]


def test_plan_uses_curated_aliases_on_registry_miss(sif):
    expect = [{"name": "bcf", "command": "bcftools"}]
    plan = make_exposer().plan(
        "bcftools", Tag("1.6--1"), sif, curate=lambda rows, source: expect
    )
    got = plan.aliases
    assert got == expect
