---
name: shelley-doc-style
description: House style for shelley's docs (docs/explanation, docs/how-to, docs/reference, README). Use when writing, editing or reviewing any shelley doc, especially *-design.md files, so drafts match the maintainer's tone and need no "deslop" pass.
---

# shelley doc style

Distilled from the maintainer's own edits: the "DOC: deslop" commits (543ad75, 976f381)
and their rewrite of `docs/explanation/eessi-design.md`. When this file and a sibling doc
disagree, follow the sibling and update this file.

## Before writing

1. Read the maintainer's latest edits to the docs before each doc-writing pass: their
   own changes since the last draft, inline `TODO:` notes, and recent `DOC:` commits.
2. If those edits show a preference that this file doesn't capture, update this file
   first and say what changed.
3. Then write, following the rules below.

## Audience and framing

- Write for shelley maintainers and BioShell admins. Name the platform concretely: "on
  Nectar BioShell", not "on this VM" or "in the environment".
- Use the project's domain words, and use them consistently through the whole doc. For
  EESSI, call `2025.06` and `2026.06` **releases**, not stacks or versions, and call
  `zen2` and `generic` **subdirs**.
- Give the reason before the mechanism. Open a section with why the design exists, for
  example "initialising a whole EESSI release brings in modules that conflict with Galaxy
  tools, so…", then show the recipe.

## Structure (Diátaxis)

- Put each doc in the right folder. `explanation/` holds why, `how-to/` holds steps,
  `reference/` holds paths and fields. Link across folders; don't repeat content.
- Open a `*-design.md` doc with "Design choices for `shelley <cmd>`." followed by "For how
  to …, see [how-to]. For the paths …, see [reference]."
- Make H2 headings claims or "Why …" questions, for example "Clean is the inverse of a
  build" or "Why clean resolves and confirms before `sudo`". Don't use topic labels.
- Mark rejected alternatives inline in bold, one or two sentences each: **Rejected: X.**
  That treats the symptom… Don't build a long options section.
- Aim for about 80–150 lines per doc. Cut before adding.

## Remove process and scaffolding

- Leave out how the work was done. That means no agent or run IDs, no "checked by O", no
  session scratchpads and no ADR cross-reference webs. Evidence goes inline as the command
  or the observed result.
- Drop internals a reader can't act on, such as class names, line numbers and test names,
  unless the doc is a developer reference.
- Don't narrate history ("in 0.4.0 we…") unless it explains a constraint that still
  holds.

## Sentences

- Use plain, direct, impersonal statements in UK spelling (artefact, behaviour,
  flavour). In a design proposal, say "Proposal:" or "shelley exposes…", not "I
  suggest…". The exception is a status note in an open issue, which may name who is
  following it up ("Fred has contacted the EESSI team").
- Make statements specific and checkable: name the exact path, version or command. Cut
  vague words like "the wrong FS", "some", "various" and "robust".
- Use short bullets. Write one fact per bullet, and keep each bullet's grammar parallel
  with its siblings and its punctuation consistent.
- Avoid jargon and coined terms, such as "closure", "dependency closure" or "closure
  drift". Say what is meant in plain words: "the module and its dependencies", or "a
  built module can break if EESSI changes it later". If a term would need a definition,
  replace it rather than defining it.
- When something is unknown, say so in one line ("Unclear whether X or Y."). Don't
  speculate.
- Wrap lines at about 90 characters, matching the existing files.

## Review checklist

Run through this before handing back a doc or doc edit:

1. Is each domain term used the same way everywhere? Search for synonyms, such as
   stack, release and version.
2. Have any process artefacts survived? Look for orphaned tables, run IDs and
   "as checked by" notes.
3. Does each claim match the current decisions? Search for statements that a later
   decision superseded.
4. Fix grammar and typos (for example "releases's" and "between yearly version").
5. Check the length and the H2 style against a sibling in the same folder.
6. Do the links resolve? `ls` every relative link target.
