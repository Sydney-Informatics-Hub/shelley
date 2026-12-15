"""Argument-parsing helpers shared by the CLI and interactive dispatchers."""

import re


def parse_verbose(args: list[str]) -> tuple[bool, list[str]]:
    """Split the verbose flag from positional args.

    Any of ``-v``, ``--verbose``, or ``-vv`` (etc.) sets ``verbose = True``.
    Returns ``(verbose, positionals)``.
    """
    verbose = False
    positional: list[str] = []
    for arg in args:
        if arg == "--verbose" or re.fullmatch(r"-v+", arg):
            verbose = True
        else:
            positional.append(arg)
    return verbose, positional


def parse_force_flag(args: list[str]) -> tuple[bool, list[str]]:
    """Split ``clean`` flags from positional args.

    Recognises ``-y``, which skips the interactive removal confirmation.
    Returns ``(force, positionals)``.
    """
    force = False
    positional: list[str] = []
    for arg in args:
        if arg == "-y":
            force = True
        else:
            positional.append(arg)
    return force, positional


def parse_limit(args: list[str], default: int = 5) -> tuple[int, list[str]]:
    """Split ``-n N`` / ``--limit N`` from positional args without exiting.

    Raises ``ValueError`` on missing, non-integer, or non-positive (< 1) values
    so callers inside ``shelley interactive`` can report the error without
    crashing the REPL.
    """
    limit = default
    positional: list[str] = []
    i = 0
    while i < len(args):
        arg = args[i]
        raw_value: str | None = None
        if arg in ("-n", "--limit"):
            if i + 1 >= len(args):
                raise ValueError(f"Missing value for {arg}")
            raw_value = args[i + 1]
            i += 2
        elif arg.startswith("-n="):
            raw_value = arg.split("=", 1)[1]
            i += 1
        elif arg.startswith("--limit="):
            raw_value = arg.split("=", 1)[1]
            i += 1
        else:
            positional.append(arg)
            i += 1
            continue

        try:
            parsed = int(raw_value)
        except ValueError as exc:
            raise ValueError(f"Invalid limit value: {raw_value!r}") from exc
        if parsed < 1:
            raise ValueError(f"Limit must be at least 1, got {parsed}")
        limit = parsed

    return limit, positional
