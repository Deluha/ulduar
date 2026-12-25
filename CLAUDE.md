# Project Ulduar — Development Guide

A generic Python library and CLI that gives a data project a vault and someone watching it: a catalog and lineage
(Freya, its database the Archivum), a cold archive (Hodir), a run ledger (Thorim), monitoring (Auriaya) and the
`mimiron` CLI with its connectors (Mimiron). Every fact lives in one file: this one holds the contract, rules and
ask-first gates; the skill (`.claude/skills/ulduar-development/SKILL.md`, read it first) routes each task to its
authoritative file. Planned scope: `ROADMAP.md`. `references/` paths are under `.claude/skills/ulduar-development/`.

## Commands

- Full verify, the done gate: `python dev_tools/verify.py`; its test services: `python dev_tools/services.py start`
- One test file, one test: `python -m pytest -q tests/test_ids.py`, plus `-k <name>`
- Lint, types, conventions: `python -m ruff check .` · `python -m mypy` · `python dev_tools/check_conventions.py`
- Run `/clear` between unrelated tasks.

## Operating principles

1. **Flag uncertainties — ask, don't assume.** If intent, a design choice or a consumer-facing behaviour is unclear,
   ask before writing code. A request that conflicts with an established repository pattern is flagged, never
   silently followed. Unattended: take the most reasonable reading, leave unconfirmed ⚑ items undone; report both.
2. **The orchestrator designs and signs off; the writer implements; the reader reads; the reviewer reviews.** Repo
   edits → `implementer`, except a small edit, which the orchestrator makes itself: one file, ≤ ~20 changed lines,
   no ⚑ item, no new logic. Reads spanning more than three files → `reader`; diff review → `reviewer`. Roles,
   briefs, effort, reruns and the done gate: `references/recipes.md#orchestration`
3. **Be concise.** Lead with the outcome; checklists and tables over prose; no filler. Never suppress the required
   signals: a confidence label (High/Medium/Low) on architectural calls, a flag for pattern conflicts or spotted
   smells, for/against on non-trivial approaches, and a better approach when one exists.
4. **Modular — single source of truth.** One canonical definition per helper and constant; few surgical changes over
   sweeping refactors; every PR leaves touched files clearer, more concise and more modular than it found them.

**Workflow for any change:** understand the request (⚑ if ambiguous) → route through the skill and read the routed
file → grep the established pattern first (`references/recipes.md#grep`) → validate against patterns, flag conflicts →
implement → verify (`references/qa-and-ci.md#verify`) → update the changed area's docs → simplicity audit
(`references/conventions.md#simplicity`) and the `reviewer` agent on every non-trivial diff.

## Hard rules

Binding short form; the full form of rule N is section RN of `references/conventions.md`.

1. **Generic and standalone** — no consumer's name, schema, table or convention inside the package, and no other
   project named anywhere in the repository or depended on; a consumer integrates through an adapter and a
   configuration file in its own repository.
2. **One canonical helper** — shared helpers are defined once and imported, never re-implemented; library code logs
   through `logging`, CLI output goes through the console helpers, never raw `print`.
3. **Safe SQL** — identifiers are composed with the driver's quoting, values are bound as parameters; never formatted.
4. **No files the user didn't ask for** — `tests/` is the only test location, no markdown beyond the permanent docs.
5. **The vault is immutable** — an archived object is never overwritten; every deletion is explicit and recorded:
   a declared retention rule, the built-in incomplete-put rule or a purge; recorded history is corrected by a
   new record, never by an edit, and leaves only by declared retention or a recorded redaction.
6. **Read-only towards consumers** — never write to a consumer's database or source folder; read through a role
   that can only read; write only to the Archivum and the archive store.
7. **Own schema through the ledger** — the Archivum's tables are created and changed through Ulduar's own
   versioned-SQL ledger, never by ad-hoc DDL.
8. **Docs move with the code** — a documented area's change updates its doc in the same PR (escape: `[skip-docs]`).
9. **Real services in tests** — database behaviour on PostgreSQL 18, archive behaviour on an S3-compatible server,
   both local throwaway instances; never a mock (the one exception, a simulated third-party API: R9); a skipped
   service test fails the done gate; tests never connect to a consumer's database, Drive folder or bucket.
10. **One module per component, flow-only entry** — each component sits behind its own public facade; the
    `mimiron` entry holds only command flow.
11. **No secrets stored or logged** — credentials arrive from the environment at run time; none is stored in the
    Archivum, written to a log or output, or committed.

## Ask first

⚑ A wrong guess corrupts a consumer's vault, history or integration. A request, however exact, is not confirmation: state
the change, its cost and any alternative, then ask. Without the user's explicit yes, never pass a workflow ⚑ gate or change:

- The Archivum schema; the archive's object layout and checksum definition.
- Public API and CLI surface: signatures, commands, flags, output layout, exit codes, the configuration format.
- Any deletion from the archive and every retention default.
- Auriaya's default thresholds; any relaxation of a check, guard or threshold.
- Adding a runtime dependency; the supported PostgreSQL versions; the licence; the scope rules of `ROADMAP.md`.
- Connecting any test, workflow or session to a system other than the local test services.
- The guidance machinery and CI: `CLAUDE.md`, `.claude/settings.json`, `.claude/agents/`, `.claude/hooks/`,
  `.github/workflows/`, `.pre-commit-config.yaml`, `.gitleaks.toml` (`references/workflows/changing-guidance.md`).

## Compact instructions

Keep: the user's decisions and ⚑ confirmations, the task and its acceptance criteria, the files changed and what is
left, the output of a failing check. Drop: file dumps, finished exploration, passing output, superseded plans.
