"""`shelley build` end to end: resolve as the user, then elevate once"""

import sys
from unittest.mock import MagicMock

import pytest

import shelley.client.build as build
from shelley import privilege, services
from shelley.errors import AmbiguousTag, TagNotFound
from shelley.galaxy.catalogue import GalaxyCatalogue
from shelley.galaxy.exposer import ShpcExposer
from shelley.tools.lmod import Lmod

from .conftest import golden_entries
from .fakes import UPSTREAM_SAMTOOLS, FakeRegistry, FakeShpc


@pytest.fixture
def catalogue(galaxy_mount, galaxy_snapshot, monkeypatch):
    entries = golden_entries()
    cat = GalaxyCatalogue(
        snapshot=galaxy_snapshot(entries), mount=galaxy_mount(entries)
    )
    monkeypatch.setattr(build, "GalaxyCatalogue", lambda: cat)
    return cat


@pytest.fixture
def sudo(monkeypatch):
    """Pretend /apps needs root; record re-execs instead of running sudo."""
    calls = []
    monkeypatch.setattr(privilege, "needs_root", lambda: True)
    monkeypatch.setattr(privilege, "reexec", lambda args: calls.append(args) or 0)
    return calls


@pytest.fixture
def fake_build_env(monkeypatch):
    """Run the root half in-process against the tmp build roots, with fakes."""
    shpc = FakeShpc()
    monkeypatch.setattr(privilege, "needs_root", lambda: False)
    monkeypatch.setattr(Lmod, "load_build_modules", lambda self: True)
    monkeypatch.setattr(
        build,
        "ShpcExposer",
        lambda lmod: ShpcExposer(
            registry=FakeRegistry(
                {"quay.io/biocontainers/samtools": UPSTREAM_SAMTOOLS}
            ),
            shpc=shpc,
            lmod=lmod,
            discover=lambda sif, keep=None: [{"name": keep, "command": keep}],
        ),
    )
    return shpc


# ------------------------------------------------------------------ services
@pytest.mark.parametrize(
    ("spec", "parsed"),
    [
        ("samtools", ("samtools", None)),
        ("samtools/1.21", ("samtools", "1.21")),
        ("samtools:1.21--h50ea8bc_3", ("samtools", "1.21--h50ea8bc_3")),
        ("samtools/", ("samtools", None)),
    ],
)
def test_parse_spec(spec, parsed):
    assert services.parse_spec(spec) == parsed


@pytest.mark.parametrize(
    ("spec", "tag", "versions"),
    [
        ("samtools", "1.21--h50ea8bc_3", ("1.21", "1.10", "1.9")),
        ("star", "2.7.11b--h5ca1c30_8", ("2.7.11b", "2.7.11a")),
    ],
)
def test_resolve_reports_the_default_and_the_versions(catalogue, spec, tag, versions):
    item = services.resolve(spec, catalogue)
    assert item.tag.raw == tag and item.defaulted
    assert item.versions == versions
    assert item.sif.name == f"{spec}:{tag}"


@pytest.mark.parametrize(
    ("spec", "matches"),
    [
        ("seqtk/1.5", ["1.5--h577a1d6_1", "1.5--h577a1d6_0"]),
        ("plink2/2.00a5.12", ["2.00a5.12--h9948957_1", "2.00a5.12--h4ac6f70_0"]),
        (
            "bwa-mem2/2.2.1",
            ["2.2.1--he70b90d_8", "2.2.1--he70b90d_7", "2.2.1--hd03093a_5"],
        ),
    ],
)
def test_resolve_asks_the_chooser_for_an_ambiguous_version(catalogue, spec, matches):
    seen = []

    def choose(err: AmbiguousTag) -> str:
        seen.append(err.matches)
        return err.matches[-1]

    item = services.resolve(spec, catalogue, choose)
    assert seen == [matches]
    assert item.tag.raw == matches[-1]


def test_resolve_all_keeps_going_after_a_failure(catalogue):
    resolved, failed = services.resolve_all(
        ["samtools", "nosuchtool", "lofreq"], catalogue
    )
    assert [r.tool for r in resolved] == ["samtools", "lofreq"]
    assert [f.spec for f in failed] == ["nosuchtool"]
    assert isinstance(failed[0].error, TagNotFound)


@pytest.mark.parametrize(
    "value", ["../etc:1", "samtools:../../x", "samtools", ":1.0", "a b:1"]
)
def test_resolved_tag_values_are_validated_before_root_uses_them(catalogue, value):
    with pytest.raises(services.InvalidSpec):
        services.parse_resolved(value, catalogue)


def test_resolved_tag_must_exist_on_the_mount(catalogue):
    with pytest.raises(TagNotFound):
        services.parse_resolved("samtools:9.9--h0", catalogue)


# ------------------------------------------------------------------ CLI (user half)
@pytest.mark.parametrize(
    "spec",
    [
        "nosuchtool",
        "parabricks",
        "seurat",  # on CVMFS only as r-seurat
    ],
)
def test_bad_spec_is_reported_before_any_sudo_prompt(catalogue, sudo, spec):
    assert build.run([spec]) == 1
    assert sudo == []


def test_good_spec_reexecs_once_with_the_resolved_tag(catalogue, sudo):
    assert build.run(["samtools"]) == 0
    assert sudo == [["build", "--resolved-tag", "samtools:1.21--h50ea8bc_3"]]


def test_interactive_flag_is_passed_to_the_root_child(catalogue, sudo):
    build.run(["samtools/1.10", "-i"])
    assert sudo == [
        ["build", "--resolved-tag", "samtools:1.10--h2e538c0_3", "--interactive"]
    ]


def test_ambiguous_version_is_chosen_before_sudo(catalogue, sudo, monkeypatch):
    monkeypatch.setattr(build, "_chooser", lambda cat: lambda err: err.matches[0])
    build.run(["seqtk/1.5"])
    assert sudo == [["build", "--resolved-tag", "seqtk:1.5--h577a1d6_1"]]


def test_batch_resolves_everything_then_elevates_once(catalogue, sudo, tmp_path):
    tools = tmp_path / "tools.txt"
    tools.write_text("samtools  # comment\n\nnosuchtool\nlofreq/2.1.5\n")
    assert build.run([str(tools)]) == 1  # one spec failed
    assert sudo == [
        [
            "build",
            "--resolved-tag",
            "samtools:1.21--h50ea8bc_3",
            "--resolved-tag",
            "lofreq:2.1.5--py_0",
        ]
    ]


# ------------------------------------------------------------------ CLI (root half)
def test_empty_tools_file_exits_1_before_any_sudo_prompt(catalogue, sudo, tmp_path):
    tools = tmp_path / "tools.txt"
    tools.write_text("# nothing\n\n")
    assert build.run([str(tools)]) == 1
    assert sudo == []


def test_root_child_builds_the_resolved_tag(catalogue, fake_build_env):
    code = build.run(["--resolved-tag", "samtools:1.21--h50ea8bc_3"])
    assert code == 0
    assert fake_build_env.calls[0][:2] == (
        "install",
        "quay.io/biocontainers/samtools:1.21--h50ea8bc_3",
    )


def test_root_child_rejects_an_unsafe_value(catalogue, fake_build_env):
    assert build.run(["--resolved-tag", "../../etc:passwd"]) == 1
    assert fake_build_env.calls == []


def test_in_process_build_when_apps_is_writable(catalogue, fake_build_env):
    assert build.run(["samtools/1.10"]) == 0
    assert (
        fake_build_env.calls[0][1] == "quay.io/biocontainers/samtools:1.10--h2e538c0_3"
    )


# ------------------------------------------------------------------ routing
@pytest.mark.parametrize(
    "argv, parsed",
    [
        (["samtools/1.21"], (False, [], ["samtools/1.21"])),
        (["samtools/1.21", "--interactive"], (True, [], ["samtools/1.21"])),
        (["samtools/1.21", "-i"], (True, [], ["samtools/1.21"])),
        (["-i", "samtools/1.21"], (True, [], ["samtools/1.21"])),
        (["--resolved-tag", "samtools:1.21"], (False, ["samtools:1.21"], [])),
        (["--resolved-tag=samtools:1.21"], (False, ["samtools:1.21"], [])),
    ],
)
def test_parse_build_flags(argv, parsed):
    assert build._parse(argv) == parsed


@pytest.mark.parametrize(
    "leftover", [{}, {"SHELLEY_NEW_BUILD": "1"}, {"SHELLEY_LEGACY_BUILD": "1"}]
)
def test_cli_routes_every_build_to_the_build_core(monkeypatch, leftover):
    """One route: the old opt-in and escape-hatch variables change nothing."""
    from shelley.client import cli

    seen = []
    for k, v in leftover.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(cli, "run_build", lambda argv: seen.append(argv) or 0)
    monkeypatch.setattr(sys, "argv", ["shelley", "build", "samtools", "-i"])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 0 and seen == [["samtools", "-i"]]


def test_cli_build_without_arguments_prints_usage(capsys):
    assert build.run([]) == 1
    assert "Usage" in capsys.readouterr().out


def test_repl_routes_build_to_the_build_core(monkeypatch):
    from shelley.commands import interactive

    seen = []
    monkeypatch.setattr(interactive, "run_build", lambda argv: seen.append(argv) or 0)
    monkeypatch.setattr(interactive, "print_banner", lambda *a, **k: None)
    monkeypatch.setattr(interactive, "print_rule", lambda *a, **k: None)
    console = MagicMock()
    console.input.side_effect = ["build samtools -i", "build", "exit"]
    monkeypatch.setattr(interactive, "console", console)
    interactive.interactive_mode()
    assert seen == [["samtools", "-i"], []]


def test_root_child_inherits_shelley_variables(monkeypatch):
    monkeypatch.setenv("SHELLEY_SHPC_BASE", "/tmp/x")
    assert "SHELLEY_SHPC_BASE=/tmp/x" in privilege.sudo_env_args()


def test_ambiguous_version_without_a_terminal_is_a_clean_cancel(
    catalogue, sudo, monkeypatch
):
    class NoTerminal:
        def ask(self):
            raise EOFError

    monkeypatch.setattr(build.questionary, "select", lambda *a, **k: NoTerminal())
    assert build.run(["seqtk/1.5"]) == 1
    assert sudo == []


# ------------------------------------------------------------------ alias picker
def test_interactive_build_passes_tool_and_tag_to_the_picker(
    catalogue, fake_build_env, monkeypatch
):
    seen = {}

    def picker(rows, preselected_from, **kwargs):
        seen.update(kwargs)
        return [{"name": r["name"], "command": r["command"]} for r in rows]

    monkeypatch.setattr(build, "edit_aliases_interactive", picker)
    assert build.run(["samtools/1.10", "-i"]) == 0
    assert seen == {"tool": "samtools", "version": "1.10--h2e538c0_3"}


def test_cancelled_picker_is_a_note_not_an_error(
    catalogue, fake_build_env, monkeypatch, capsys
):
    def cancel(rows, preselected_from, **kwargs):
        raise ValueError("Alias editing was cancelled.")

    monkeypatch.setattr(build, "edit_aliases_interactive", cancel)
    assert build.run(["samtools/1.10", "-i"]) == 1
    out = capsys.readouterr().out
    assert "i Note: Cancelled. No aliases were saved and nothing was built." in out
    assert "Build Failed" not in out
    assert fake_build_env.calls == []


def test_cancelled_version_choice_is_a_note(catalogue, sudo, monkeypatch, capsys):
    class NoTerminal:
        def ask(self):
            raise EOFError

    monkeypatch.setattr(build.questionary, "select", lambda *a, **k: NoTerminal())
    assert build.run(["seqtk/1.5"]) == 1
    out = capsys.readouterr().out
    assert "i Note: Version selection cancelled. Nothing was changed." in out
