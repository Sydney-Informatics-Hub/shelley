---
name: writing-docs
description: The house style for shelley's documentation in docs/, organised by Diátaxis (tutorial, how-to, explanation, reference). Use this whenever you write, edit, split, move or review a page in docs/, including when the request sounds like "document this flag", "explain why we did X", "tidy this guide", "deslop the docs" or "is this page in the right place", and before writing the first paragraph, not after. Not for README or changelog prose, except keeping their links to docs current.
---

# Writing docs for shelley

shelley's docs follow the [Diátaxis](https://diataxis.fr/) framework, which sorts pages
into four types by what the reader needs: tutorials, how-to guides, explanation and
reference. Each page has one main type, states facts once, and stops when the reader has
what they came for. This file covers how shelley applies the framework; where the two
differ, follow this file.

Before writing, read the page you are changing and the closest model:

| Page | Model for |
|---|---|
| `docs/how-to/build-modules.md` | How-to for people **using** shelley commands: terse, command first |
| `docs/how-to/developers.md` | How-to for **contributors**, who may be new to development: reasons alongside steps, terms defined |
| `docs/explanation/clean-design.md` | Explanation |
| `docs/reference/cli.md` | Reference |
| `docs/tutorials/getting-started.md` | Tutorial |

The models predate some of these rules. Where they differ, follow this file.

## Which job are you doing?

- **Writing:** choose the type, then search `docs/` for the topic. Extend a page that
  already covers it rather than adding a second one. A new page needs a row in the
  README docs table.
- **Editing:** change what was asked and keep the page's type. Don't restyle or re-wrap
  passages you aren't otherwise changing. Before renaming a heading or file, grep for
  links to it, including in `README.md`, `shelley/` and `.agents/`.
- **Reviewing:** report, don't fix, unless asked. Give file and line, the problem and a
  suggested rewrite. Order by harm: wrong facts and broken commands, then content on the
  wrong page, then style.

In all three, **check claims against the code, not against another doc**: flags and
defaults in the source, commands by running them. Docs here have outlived the flags they
describe.

## Choose the Diátaxis type

| The reader asks | Type | Folder |
|---|---|---|
| "Show me how this works, I'm new" | Tutorial | `docs/tutorials/` |
| "How do I do X?" | How-to | `docs/how-to/` |
| "Why does it work this way?" | Explanation | `docs/explanation/` |
| "What is the exact flag, default, field or path?" | Reference | `docs/reference/` |

A few sentences of another type are fine where the reader needs them. Once a passage
would need its own heading, or a second paragraph of reasoning, move it to the right page
and link to it.

## Rules for each type

### How-to

- Title it `How to <task>`. Put the command first, then what it does.
- Give a short reason where a step looks arbitrary. Longer reasoning goes in an
  explanation page.
- Small tables and bold for emphasis are fine. Link to reference for full option lists.
- Title troubleshooting sections with the symptom the reader sees, not the cause:
  "A build still writes to `$HOME/shpc`".
- For users, describe what they will notice and leave out the internals. For
  contributors, define a term at first use in a callout (`> **What is a fork?** …`).

> **Bad:** By default, `shelley` installs with zero ML dependencies and runs fast,
> deterministic lexical search (FTS5 BM25 + citation and CVMFS release version boosts).
>
> **Good:** By default, `shelley search` matches keywords, which works best with short
> technical phrases such as `"variant calling"`.

### Explanation

- Title it `<Topic> design` or `Why <decision>`. Use headings that state the decision:
  "Failed or cancelled builds leave nothing behind".
- Lead each section with the behaviour or decision, then the reason. Give a rejected
  alternative one or two sentences: what it was and why it lost.
- Formulas, worked examples, Mermaid diagrams and exact values are fine. Define every
  symbol and say why the formula was chosen. Keep a worked example only if the choice is
  harder to understand without it.
- Quote a default only to explain why it was chosen, and link to its reference table.
- Name a class, function or test only if the reader needs it to follow the argument.
- Mention past behaviour only when it is the reason for the current design.

> **Bad:** Why `shelley clean` removes what it removes. The code is `ShpcExposer.remove`
> (`shelley/galaxy/exposer.py`); `services.clean_resolved` and `client/discovery.py`
> resolve the request as the user before any `sudo` prompt.
>
> **Good:** Design choices for `shelley clean`. For how to remove a module, see
> [How to remove Lmod modules](../../../docs/how-to/clean-modules.md).

### Reference

- Title it `<Topic> reference`. It is the canonical home for defaults, flags, fields,
  paths and codes. **Each fact has one table**; other pages link to it.
- Prefer tables to prose. Use the same columns for the same kind of thing, and include
  type, default and accepted values where they apply.
- Describe, don't advise or argue. "When to use" goes in a how-to, "why" in an
  explanation.
- Date any measured figure and say what it was measured on: "across 35,552 RSEC entries
  (measured 2026-12-11)".
- `---` between top-level sections is fine here.

### Tutorial

- One path that works from start to finish on BioShell, using real tool names rather
  than placeholders, so every command can be pasted as is.
- Start with prerequisites and a command that checks them. Head sections
  `Step N — <verb phrase>`, and after each command say what the reader should see.
- Leave out options, edge cases and reasoning; link to them. End with "Next steps".

## Style for every page

**Opening.** One or two sentences on what the page covers, with links to its sibling
pages. No history, no list of source files.

**Wording.**

- British spelling: `behaviour`, `normalise`, `artefact`. Code, flags and product names
  keep their own spelling.
- `shelley` is lowercase, including at the start of a sentence.
- Address the reader as "you", with imperatives for steps. Use "we" only for what the
  project recommends. In explanation and reference, shelley or the command is the
  subject.
- Say it plainly: "removes the module", not "ensures clean, deterministic removal". Cut
  words that only praise or stress ("crucially", "exact same", "seamlessly").
- Use full stops, commas or colons rather than em dashes. `—` is for empty table cells
  and the tutorial's step headings.
- Put a space before the percent sign: `72.5 %`.

**Headings.** Sentence case. In how-to and explanation pages, no `---` between sections
and no "Part 1 —" or "Stage 1 —" titles; name the content instead.

> **Bad:** Part 1 — How the Search Algorithm Works
>
> **Good:** How results are ranked

**Lists and tables.** Use a table when each item has the same two or more attributes, a
numbered list for an order that matters, and prose for an argument. Don't split reasoning
into bullets. Separator rows are plain `|---|`.

**Links.** Relative, with the page title or a description as the text, not its path:
`[Search design](../explanation/search-design.md)`. Link to source files the same way,
with the path in backticks as the text.

**Code blocks.**

- Tag commands `bash` and leave output untagged, in its own block. No `$` prompts.
- Write placeholders as `<tool>`. Put short notes in trailing `#` comments.
- Contributor commands start with `uv run`; user commands start with `shelley`.

**Callouts.** `> **Note:** …`, `> **Caution:** …` or a question. Use them for asides the
reader can skip, except Caution.

**Line length.** Wrap new prose at about 90 characters. Leave tables and links long.

## Checklist

1. The page has one main type, and longer passages of other types have moved out.
2. Every flag, default, path, formula and figure matches the code or data.
3. You ran the commands that are quick and safe, and listed the ones you didn't.
4. No default or definition is in two tables, and quoted defaults link to theirs.
5. A reader of the opening knows whether they are on the right page.
6. Each paragraph would be missed if deleted. Nothing describes code the reader
   doesn't need, or behaviour that no longer exists.
7. Relative links and heading anchors resolve, including links **into** the page from
   elsewhere.
8. The README docs table matches the page's path and contents.

Then report what you cut, merged or moved, and where it went. Never commit or push: the
user handles git.
