# How to set up your development environment

This guide is for anyone who wants to change shelley's code or documentation,
including people who are new to software development. It walks through the
whole process, from getting your own copy of shelley to proposing your change:

1. [Set up](#first-time-setup) your machine and [get a copy of shelley](#installing-a-dev-version-of-shelley) (once).
2. [Create a branch](#create-a-new-branch) for your change.
3. Make your change and [commit it](#commit-messages-optional).
4. [Write and run tests](#writing-and-running-unit-tests).
5. [Tidy the code](#formatting-and-linting) with ruff.
6. [Open a pull request](#open-a-pull-request) so a maintainer can review it.

You'll run commands in a terminal and use [git](https://git-scm.com/) to track
your changes. If either is new to you, the Software Carpentry lessons
[The Unix Shell](https://swcarpentry.github.io/shell-novice/) and
[Version Control with Git](https://swcarpentry.github.io/git-novice/) are written
for researchers and cover everything this guide assumes.

Reviewing pull requests, managing dependencies and publishing releases are
covered separately in the [maintainer guide](maintainers.md).

## First-time setup

The project uses [uv](https://github.com/astral-sh/uv) for dependency
management. Development is generally done on BioShell where `uv` is already
available. When developing elsewhere, see [Install `uv`](install.md#install-uv-system-wide) in
the install guide.

> **What is uv?** shelley is written in Python and relies on other Python
> packages. uv downloads those packages into a private folder (`.venv`) inside
> your copy of shelley, so they never interfere with other software on the
> machine.

> **Why BioShell?** shelley finds and installs tools from CVMFS (a shared,
> read-only file system that hosts thousands of ready-made software containers)
> and makes them available with `module load`. BioShell virtual machines come
> with both already set up, so it is the supported place to develop shelley.

You will need a [GitHub account](https://github.com/signup). We recommend
connecting to [GitHub with SSH](https://docs.github.com/en/authentication/connecting-to-github-with-ssh)
during development.

> **Why SSH?** SSH keys let your machine prove who you are to GitHub, so you can
> send (push) your changes without typing a password or access token each time.

## Installing a dev version of shelley

How you get your copy depends on whether you can make changes directly to the
[Sydney-Informatics-Hub/shelley](https://github.com/Sydney-Informatics-Hub/shelley)
repository. SIH team members can but everyone else must create a fork.

### SIH team members: clone the repository

```bash
git clone git@github.com:Sydney-Informatics-Hub/shelley.git
cd shelley
```

### External: fork, then clone your fork

> **What is a fork?** A fork is your own copy of shelley on GitHub, under your
> account. You can change it freely without affecting the original. When your
> change is ready, you ask the shelley maintainers to bring it into the original
> project through a [pull request](#open-a-pull-request).

1. Go to [github.com/Sydney-Informatics-Hub/shelley](https://github.com/Sydney-Informatics-Hub/shelley)
   and click **Fork** (top right). On the next page, **untick "Copy the `main`
   branch only"**. You need the `dev` branch too, as all work starts from it.
   Then click **Create fork**. See GitHub's
   [Fork a repository](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/working-with-forks/fork-a-repo)
   for screenshots.
2. Clone your fork, replacing `<your-username>` with your GitHub username:
   ```bash
   git clone git@github.com:<your-username>/shelley.git
   cd shelley
   ```
3. Add the original repository as a second remote called `upstream`, so you can
   get new changes from it:
   ```bash
   git remote add upstream https://github.com/Sydney-Informatics-Hub/shelley.git
   git fetch upstream
   git remote -v   # should list both origin (your fork) and upstream
   ```

> **What is a remote?** A remote is a named link from your local copy to a copy
> on GitHub. In a fork setup, `origin` is your fork, which you push your changes
> to. `upstream` is the original shelley repository, which you pull new changes
> from.

### Install shelley and its development tools

From inside the `shelley` folder:

```bash
# 1. Install shelley and dev dependencies. Re-run if pyproject.toml is changed
uv sync --extra dev

# 2. Load required modules
module load singularity shpc

# 3. Verify
uv run shelley --help
uv run pytest --collect-only   # confirm pytest is installed; do not run yet
```

`uv sync --extra dev` installs shelley plus the extra tools used for
development, such as pytest (tests) and ruff (formatting). If you pull changes
and someone has edited `pyproject.toml` (the file that lists shelley's
dependencies), run it again.

> **No venv activation needed.** `uv sync` creates a managed `.venv` automatically. Run all commands through `uv run` — you never need to activate the environment manually.

> **Why `uv` and not plain `pip`?** See [../explanation/install-design.md](../explanation/install-design.md).

## Create a new branch

The `main` branch is reserved for new releases. All other changes should be
tracked on the `dev` branch until a new release is ready.

> **What is a branch?** A branch is a separate line of changes within the same
> project. Working on your own branch keeps your unfinished work apart from
> `dev` until it has been reviewed, and lets several people work on different
> changes at the same time.

Create a new branch off `dev` for the most recent changes. Give it a short name
that describes the change, e.g. `issue-10`, `dev-mcp` or `shiny-new-feature`.

**SIH team members:**

```bash
git switch dev
git pull                          # get the latest dev
git switch -c <your-branch>       # create the branch and move onto it
```

**Fork users:** start the branch from the original project's `dev`
(`upstream/dev`), not from your fork, which may be out of date:

```bash
git fetch upstream
git switch -c <your-branch> upstream/dev
```

Run `git status` at any time to check which branch you are on.

### Keeping your branch up to date

Other changes may reach `dev` while you are working. To bring them into your
branch:

```bash
git fetch origin && git merge origin/dev       # SIH team members
git fetch upstream && git merge upstream/dev   # fork users
```

If git reports a *merge conflict* (you and someone else changed the same lines),
see GitHub's guide to
[resolving a merge conflict](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/addressing-merge-conflicts/resolving-a-merge-conflict-using-the-command-line),
or ask for help in your pull request.

## Commit messages (optional)

```bash
git status                         # see which files you changed
git add <file> <file>              # choose the files to include
git commit -m "BUG: Fix version sorting for tags with letters"
```

We follow the [NumPy convention](https://numpy.org/devdocs/dev/development_workflow.html#writing-the-commit-message)
of starting each commit message with a short uppercase tag that says what kind
of change it is. **This is encouraged but optional**. A maintainer can tidy messages
up when merging. Keep the first line short (about 70 characters or fewer) and
describe what the change does.

| Tag | Use it for | Example |
|---|---|---|
| `API` | A change that breaks how existing commands or options behave | `API: Rename --dry-run to --plan` |
| `BENCH` | Changes to performance benchmarks | `BENCH: Time search over the full catalogue` |
| `BLD` | Changes to how shelley is built or packaged | `BLD: Include data files in the wheel` |
| `BUG` | A bug fix | `BUG: Enable multiple users to access the same built modules` |
| `CI` | Changes to the automatic checks run on GitHub | `CI: Run tests on Python 3.13` |
| `DEP` | Deprecating something, or removing something already deprecated | `DEP: Warn that the versions subcommand will be removed` |
| `DEV` | Tools and scripts used for development, not by users | `DEV: increase cache updates to ~fortnightly` |
| `DOC` | Documentation | `DOC: multi-user modules` |
| `ENH` | A new feature or improvement | `ENH: Add shelley update` |
| `MAINT` (or `MNT`) | Maintenance: tidying up, renaming, fixing typos | `MAINT: Rename interactive build flag` |
| `REL` | Preparing a release | `REL: Prep v0.3.0` |
| `REV` | Reverting (undoing) an earlier commit | `REV: Revert "ENH: Add shelley update"` |
| `STY` | Style-only changes, such as formatting | `STY: ruff` |
| `TST` | Adding or changing tests | `TST: Multi-user modules` |
| `TYP` | Type annotations (hints about what kind of value a function expects) | `TYP: Annotate registry lookups` |
| `WIP` | Work in progress, not ready to merge | `WIP: shelley build refactor` |

## Writing and running unit tests

### Why tests matter

A test is a small piece of code that runs part of shelley and checks that the
result is what we expect. For example, a test might ask shelley to find
`samtools` and check that the right versions come back. Tests matter because:

- **They catch breakages early.** A change in one place can quietly break
  something elsewhere. Running the tests shows within seconds whether anything
  that used to work has stopped working.
- **They stop fixed bugs from coming back.** When you fix a bug, add a test that
  reproduces it. If a later change brings the bug back, the test fails and says
  so.
- **They record the unusual cases.** Odd inputs, such as a tool name with no
  versions or a file that doesn't exist, are easy to forget. A test writes the
  expected behaviour down so nobody has to remember it.

Write tests as you go, alongside the change they check, rather than leaving them
until the end. Existing tests in the [`tests/`](../../tests/) folder are good
examples to copy from.

> **Coming soon:** we plan to add agent skills (instructions that AI coding
> assistants such as Claude Code can follow) to help you write tests in the same
> style as the existing ones and avoid duplicating tests that already exist.

### Running the tests

Tests are run with [pytest](https://docs.pytest.org/). The test suite has three
groups:

| Group | What it tests | Pytest mark | Runs in CI? |
|---|---|---|---|
| General unit tests | Registry lookups, shpc install logic, CLI rendering, interactive mode | *(none)* | Yes |
| Network tests | Checks against the live shpc registry on GitHub | `network` | Yes |
| CVMFS tests | Version resolution against real container files | `cvmfs` | No (skipped) |

> **What is a mark?** A mark is a label attached to a test. You can use marks to
> run or skip a whole group of tests at once with `-m`, as in the examples below.

Run from inside a BioShell session where `/cvmfs/singularity.galaxyproject.org/all`
is mounted. `cvmfs`-marked tests enable automatically when the path exists and
skip themselves when it doesn't. Here are some examples for running the test suite:

```bash
uv run pytest                                     # all tests
uv run pytest -v --tb=short                       # list each test by name, with short error reports
uv run pytest tests/build_core/test_build_cli.py  # a single file
uv run pytest -k alias                            # only tests with "alias" in their name
uv run pytest -x                                  # stop at the first failure
uv run pytest -m "not cvmfs"                      # skip CVMFS tests, as CI does
uv run pytest -m "not network"                    # skip network tests when offline
uv run pytest --timeout=30                        # stop any test that hangs for 30 s, as CI does
```

In pytest's output, each `.` is a passed test, `F` a failed one and `s` a
skipped one. The summary at the end gives the totals. For each failure, pytest
shows which check failed and the values it compared.

Every push to a pull request runs the general and network tests automatically
using `uv run pytest`. CVMFS tests are skipped there because the CVMFS file
system has not yet been set up to work in GitHub Actions. A separate check runs
ruff (see [Formatting and linting](#formatting-and-linting)).

> **What is CI?** Continuous integration (CI) means GitHub automatically runs the
> tests and checks on its own computers whenever you push to a pull request. You
> see the result as a green tick or a red cross at the bottom of the pull request.
> Click **Details** next to a red cross to see what failed.

### Test coverage (optional)

Coverage shows which lines of shelley's code are run by at least one test. Lines
that no test runs are worth a look: a bug there would go unnoticed. Coverage is
reported, but a pull request that lowers it does not fail.
[pytest-cov](https://pytest-cov.readthedocs.io/) is installed with the `dev` extra:

```bash
uv run pytest --cov                        # table of files below 100 %, with missing lines
uv run pytest --cov --cov-report=html      # browsable report: open htmlcov/index.html
```

How coverage is configured and reported in CI is described in the
[maintainer guide](maintainers.md#test-coverage-in-ci).

## Formatting and linting

Linting and formatting keep the code consistent and tidy across all
contributors, and help catch bugs early. In the long run, they keep code reviews
focused on what a change does rather than how it is laid out.

> **Formatting vs linting.** A *formatter* rewrites code layout (spacing, line
> breaks, quotes) into one consistent style automatically. A *linter* reads the
> code and flags likely mistakes, such as a variable that is used but never
> defined, or an import that is never used.

The project uses [ruff](https://docs.astral.sh/ruff/) for both. It ships in the
`dev` extra, so `uv sync --extra dev` installs it.

To ensure the code is consistent, run these **before you open a pull request**:

```bash
uv run ruff check --fix .   # find problems and fix the ones ruff can fix safely
uv run ruff format .        # reformat all files in place
```

If `ruff check` still reports problems, it names the file, line and rule for
each. Fix those by hand, or ask for help in your pull request. Rerun both
commands before pushing more changes to an open pull request: CI runs
`ruff check` and `ruff format --check` on every push and fails if either reports
anything.

Other useful commands:

```bash
uv run ruff check .            # report problems without changing anything
uv run ruff format --check .   # list files that need reformatting without changing them
```

Configuration lives under `[tool.ruff]` in [`pyproject.toml`](../../pyproject.toml).
If you use VS Code, the
[Ruff extension](https://marketplace.visualstudio.com/items?itemName=charliermarsh.ruff)
picks up that configuration and can format files as you save them.

## Open a pull request

> **What is a pull request?** A pull request (PR) asks the maintainers to review
> the changes on your branch and merge them into `dev`. It is where discussion,
> automatic checks and review all happen.

1. Check your work: run the [tests](#running-the-tests), then
   [ruff](#formatting-and-linting).
2. Push your branch to GitHub. The `-u` links your local branch to the copy on
   GitHub, so later you can just run `git push`:
   ```bash
   git push -u origin <your-branch>
   ```
3. Open your repository on GitHub. It usually shows a **Compare & pull request**
   button for a recently pushed branch. Otherwise, go to the **Pull requests** tab
   and click **New pull request**.
4. Set where the change should go:
   - **base repository:** `Sydney-Informatics-Hub/shelley`
   - **base:** `dev` (**not** `main`)
   - **compare:** your branch (on your fork, if you have one)

   Fork users can follow GitHub's
   [Creating a pull request from a fork](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/proposing-changes-to-your-work-with-pull-requests/creating-a-pull-request-from-a-fork).
5. Give it a clear title, and describe what you changed and why. If it relates
   to an issue, mention its number (e.g. `#10`) so GitHub links them.
6. Click **Create pull request**. If it's not finished yet but you'd like early
   feedback, choose **Create draft pull request** from the button's dropdown
   instead.

After that:

- **Wait for the checks.** If one fails, fix the problem on your branch, commit,
  and `git push`. The pull request updates automatically, so there's no need to
  open a new one.
- **Respond to review.** A maintainer will read your changes and may suggest
  edits. Reply to comments and push further commits in the same way.
- **Merging.** Once it's approved and the checks pass, a maintainer merges it
  into `dev`. It reaches users at the next release.

You don't need to edit `CHANGELOG.md`. Maintainers update it when preparing a
release.
