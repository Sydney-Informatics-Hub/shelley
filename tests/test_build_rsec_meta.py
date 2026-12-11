"""Tests for the RSEC bio.tools metadata builder."""

import importlib
import json
from typing import Any

import pytest

sh_build_rsec = importlib.import_module("shelley.scripts.build_rsec_meta")


@pytest.mark.parametrize(
    ("publications", "expect"),
    [
        (
            [{"pmid": "111", "metadata": {"citationCount": 12}}],
            12,
        ),
        (
            [
                {"pmid": "111", "metadata": {"citationCount": 10}},
                {"doi": "10.1000/xyz", "metadata": {"citationCount": 25}},
            ],
            35,
        ),
        (
            [
                {
                    "pmid": "12345",
                    "doi": "10.1000/ABC",
                    "metadata": {"citationCount": 50},
                },
                {
                    "pmid": "12345",
                    "doi": " 10.1000/abc ",
                    "metadata": {"citationCount": 50},
                },
            ],
            50,
        ),
        (
            [{"pmcid": "PMC123", "metadata": {"citationCount": "42"}}],
            42,
        ),
        (
            [
                {"metadata": {"citationCount": 5}},
                {"metadata": {"citationCount": 7}},
            ],
            12,
        ),
    ],
)
def test_parse_citation_count_sums_valid_publications(
    publications: Any, expect: int
) -> None:
    got = sh_build_rsec._parse_citation_count(publications)
    assert got == expect


@pytest.mark.parametrize(
    "publications",
    [
        None,
        [],
        "invalid",
        {"metadata": {"citationCount": 10}},
        [None, "bad"],
        [{"pmid": "1", "metadata": None}],
        [{"pmid": "1"}],
        [{"pmid": "1", "metadata": {}}],
        [{"pmid": "1", "metadata": {"citationCount": "N/A"}}],
        [{"pmid": "1", "metadata": {"citationCount": -5}}],
        [{"pmid": "1", "metadata": {"citationCount": True}}],
    ],
)
def test_not_parse_citation_count_for_missing_or_invalid(publications: Any) -> None:
    got = sh_build_rsec._parse_citation_count(publications)
    assert got == 0


@pytest.mark.parametrize(
    ("payload", "expect"),
    [
        (
            {
                "biotoolsID": "salmon",
                "name": "Salmon",
                "publication": [
                    {"pmid": "28263959", "metadata": {"citationCount": 10842}}
                ],
            },
            10842,
        ),
        (
            {
                "biotoolsID": "minimal",
                "name": "Minimal",
            },
            0,
        ),
    ],
)
def test_parse_biotools_json_includes_citation_count(
    tmp_path, payload: dict[str, Any], expect: int
) -> None:
    json_path = tmp_path / "tool.biotools.json"
    json_path.write_text(json.dumps(payload), encoding="utf-8")

    got = sh_build_rsec.parse_biotools_json(json_path)

    assert got is not None
    assert got["citation_count"] == expect


def test_assess_coverage_counts_positive_citation_count() -> None:
    entries = [
        {"name": "A", "citation_count": 10},
        {"name": "B", "citation_count": 0},
    ]

    got = sh_build_rsec.assess_coverage(entries)["citation_count"]
    expect = 50.0
    assert got == expect


def test_not_assess_coverage_counts_zero_citation_count() -> None:
    entries = [
        {"name": "A", "citation_count": 0},
        {"name": "B", "citation_count": 0},
    ]

    got = sh_build_rsec.assess_coverage(entries)["citation_count"]
    expect = 0.0
    assert got == expect
