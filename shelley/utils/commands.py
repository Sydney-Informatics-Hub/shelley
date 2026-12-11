"""Shared command metadata for the CLI usage and interactive help tables.

Single source of truth so the two help tables can't drift. ``example`` is the
bare invocation (no ``shelley`` prefix); the CLI prepends it, the interactive
REPL uses it as-is.
"""

# Commands available in both the CLI and the interactive REPL.
CORE_COMMANDS = [
    {
        "command": "find <tool> [-v]",
        "description": "Find a tool; -v adds CVMFS container paths",
        "example": "find fastqc",
    },
    {
        "command": "search <description> [-n N]",
        "description": "Search for tools by function (top 5 by default)",
        "example": "search quality control",
    },
    {
        "command": r"build <tool\[/version]> [-i]",
        "description": "Build Lmod module for tool; -i/--interactive to curate aliases",
        "example": "build samtools/1.21",
    },
]
