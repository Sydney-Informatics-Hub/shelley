"""Allowlist and Lua modulefile parsing for the EESSI corpus script."""

import pytest

from shelley.scripts import build_eessi_corpus as sh_eessi_corpus

# Trimmed from R-bundle-CRAN/2025.11-foss-2025b.lua (EESSI 2025.06, generic).
# mounted path: /cvmfs/software.eessi.io/versions/2025.06/software/linux/x86_64/generic/modules/all/R-bundle-CRAN/2025.11-foss-2025b.lua
CRAN_MODULEFILE = """
whatis([==[Description: Bundle of R packages from CRAN]==])
whatis([==[Homepage: https://www.r-project.org/]==])
whatis([==[URL: https://www.r-project.org/]==])
whatis([==[Extensions: abc.data-1.1, abind-1.4-8, data.table-1.17.8]==])
depends_on("foss/2025b")
depends_on("R/4.5.2-gfbf-2025b")
"""

# A module with no R dependency and no extensions, quoted with "...".
PLAIN_MODULEFILE = """
whatis("Description: A fast Python package manager")
whatis("Homepage: https://github.com/astral-sh/uv")
depends_on("GCCcore/14.3.0")
"""


@pytest.mark.parametrize(
    ("text", "field", "expect"),
    [
        (CRAN_MODULEFILE, "description", "Bundle of R packages from CRAN"),
        (CRAN_MODULEFILE, "homepage", "https://www.r-project.org/"),
        (PLAIN_MODULEFILE, "description", "A fast Python package manager"),
        (PLAIN_MODULEFILE, "homepage", "https://github.com/astral-sh/uv"),
    ],
)
def test_parse_modulefile_whatis(text, field, expect):
    got = sh_eessi_corpus.parse_modulefile(text)[field]
    assert got == expect


@pytest.mark.parametrize(
    ("package", "expect"),
    [
        ("abc.data", "1.1"),  # dot in the name
        ("abind", "1.4-8"),  # hyphen in the version: split at the first '-'
        ("data.table", "1.17.8"),
    ],
)
def test_parse_modulefile_extensions(package, expect):
    got = sh_eessi_corpus.parse_modulefile(CRAN_MODULEFILE)["extensions"][package]
    assert got == expect


def test_not_parse_modulefile_extensions_without_whatis_line():
    got = sh_eessi_corpus.parse_modulefile(PLAIN_MODULEFILE)["extensions"]
    expect = {}
    assert got == expect


def test_parse_modulefile_r_dependency():
    got = sh_eessi_corpus.parse_modulefile(CRAN_MODULEFILE)["r"]
    expect = "4.5.2-gfbf-2025b"
    assert got == expect


def test_not_parse_modulefile_r_dependency_without_depends_on():
    got = sh_eessi_corpus.parse_modulefile(PLAIN_MODULEFILE)["r"]
    expect = None
    assert got == expect


@pytest.mark.parametrize(
    ("text", "expect"),
    [
        ("# release: 2025.06\nR\n", ("2025.06", ["R"])),
        (
            "# release: 2025.06\n# a comment\n\nR\n",
            ("2025.06", ["R"]),
        ),  # comment, blank
        (
            "# release: 2025.06\ncode-server   # low priority\n",
            ("2025.06", ["code-server"]),
        ),
        (
            "# release: 2025.06\nJupyter-*\n",
            ("2025.06", ["Jupyter-*"]),
        ),  # glob kept as is
    ],
)
def test_read_allowlist(tmp_path, text, expect):
    path = tmp_path / "eessi_allowlist.txt"
    path.write_text(text)
    got = sh_eessi_corpus.read_allowlist(path)
    assert got == expect


def test_not_read_allowlist_without_release_line(tmp_path):
    path = tmp_path / "eessi_allowlist.txt"
    path.write_text("R\nPython\n")
    with pytest.raises(ValueError, match="missing '# release: <version>' line"):
        sh_eessi_corpus.read_allowlist(path)
