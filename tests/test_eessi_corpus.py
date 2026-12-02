"""Allowlist, modulefile parsing, scanning and output for the EESSI corpus script."""

import gzip
import json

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

# Trimmed from JupyterLab/4.4.9-GCCcore-14.3.0.lua: the Description spans lines.
JUPYTERLAB_MODULEFILE = """
whatis([==[Description: JupyterLab is the next-generation user interface
 for Project Jupyter]==])
depends_on("Python/3.13.5-GCCcore-14.3.0")
"""


@pytest.mark.parametrize(
    ("text", "field", "expect"),
    [
        (CRAN_MODULEFILE, "description", "Bundle of R packages from CRAN"),
        (CRAN_MODULEFILE, "homepage", "https://www.r-project.org/"),
        (PLAIN_MODULEFILE, "description", "A fast Python package manager"),
        (PLAIN_MODULEFILE, "homepage", "https://github.com/astral-sh/uv"),
        (
            JUPYTERLAB_MODULEFILE,
            "description",
            "JupyterLab is the next-generation user interface for Project Jupyter",
        ),  # multi-line whatis collapsed to one line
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


# A fake generic modules/all: <Name>/<version>.lua, as on CVMFS.
MODULES = {
    "R-bundle-CRAN/2025.11-foss-2025b.lua": CRAN_MODULEFILE,
    "uv/0.7.13-GCCcore-14.3.0.lua": PLAIN_MODULEFILE,
    "JupyterLab/4.4.9-GCCcore-14.3.0.lua": JUPYTERLAB_MODULEFILE,
    "BWA/0.7.18-GCCcore-13.3.0.lua": PLAIN_MODULEFILE,
}


@pytest.fixture
def modules_dir(tmp_path):
    for rel, text in MODULES.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return tmp_path


@pytest.mark.parametrize(
    ("patterns", "expect"),
    [
        (["uv"], ["uv/0.7.13-GCCcore-14.3.0"]),
        (["Jupyter*"], ["JupyterLab/4.4.9-GCCcore-14.3.0"]),  # glob
        (
            ["R-bundle-CRAN", "uv"],
            ["R-bundle-CRAN/2025.11-foss-2025b", "uv/0.7.13-GCCcore-14.3.0"],
        ),
    ],
)
def test_scan_entries_allowlisted(modules_dir, patterns, expect):
    got = [e["module"] for e in sh_eessi_corpus.scan_entries(modules_dir, patterns)]
    assert got == expect


@pytest.mark.parametrize(
    "patterns",
    [
        ["bwa"],  # names are case-sensitive
        ["jupyter*"],
        ["Seurat"],  # absent
    ],
)
def test_not_scan_entries_outside_allowlist(modules_dir, patterns):
    got = sh_eessi_corpus.scan_entries(modules_dir, patterns)
    expect = []
    assert got == expect


def test_scan_entries_keeps_r_extensions(modules_dir):
    (entry,) = sh_eessi_corpus.scan_entries(modules_dir, ["R-bundle-CRAN"])
    got = entry["extensions"]
    expect = {"abc.data": "1.1", "abind": "1.4-8", "data.table": "1.17.8"}
    assert got == expect


def test_not_scan_entries_keeps_extensions_outside_r(modules_dir):
    (modules_dir / "Python-bundle-PyPI").mkdir()
    (modules_dir / "Python-bundle-PyPI/2025.07-GCCcore-14.3.0.lua").write_text(
        "whatis([==[Extensions: jupyter-core-5.8.1, six-1.17.0]==])\n"
    )
    (entry,) = sh_eessi_corpus.scan_entries(modules_dir, ["Python-bundle-PyPI"])
    got = entry["extensions"]
    expect = {}
    assert got == expect


def test_write_corpus(modules_dir, tmp_path):
    entries = sh_eessi_corpus.scan_entries(modules_dir, ["R-bundle-CRAN", "uv"])
    out = tmp_path / "eessi_corpus.json.gz"
    sh_eessi_corpus.write_corpus(entries, modules_dir, "2025.06", out)
    with gzip.open(out, "rt") as f:
        doc = json.load(f)
    got = {k: doc[k] for k in ("schema_version", "release", "subdir", "entry_count")}
    expect = {
        "schema_version": 1,
        "release": "2025.06",
        "subdir": "generic",
        "entry_count": 2,
    }
    assert got == expect
