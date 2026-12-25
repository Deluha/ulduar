# Project Ulduar — Roadmap

The planned scope of the coming releases. `RELEASE_NOTES.md` (from Phase 0 on) records what shipped; this
file records what is planned. A release's section leaves this file when the release is tagged. Owner
decisions are dated.

Approved by the owner on 2026-11-22: the concept, the form, the process timing and every scope rule
below (D1–D14). What is still marked *proposed* inside a phase is that phase's starting position,
presented as a concrete proposal and confirmed at its sign-off. The Status table below says which phases
are merged.

Decided by the owner on 2026-11-23, in the planning session for the first personal-data consumers and in
the review of the pull request that followed: decisions D15–D26 and the personal-data release they add,
whose section follows v0.1's (v0.2 — Personal data). v0.1 stays as approved. Everything in that section
is *proposed* until the owner confirms it, unless it restates one of those decisions.

Decided by the owner on 2026-11-25, in the roadmap review held before Phase 1 and in two independent
reviews that followed it: decisions D27–D41, D42 on a question they left open, and the phase amendments
that follow from them. An amendment that is not one of those decisions is *proposed* and is confirmed at
its phase's sign-off.

Decided by the owner on 2026-12-25: D43, the name Auriaya for the monitoring component and a new component,
Algalon, the history export, in Phase 4b; and D44, an optional arrival time on a put, in Phase 3a.

## Why

The gaps of a typical data project, as surveyed on 2026-11-22:

| Gap | Today | Addressed in |
|---|---|---|
| Run history | No runs, timings or row counts are recorded; workflow logs expire after 30 days. | Phase 4; archiving workflow logs: Later |
| Archive | Database dumps live 14 days as CI artifacts; a shared drive holds the only copy of the raw files; reports and trained models are not kept. | Phases 2–3b |
| Monitoring | Freshness is printed, never judged; nothing checks volume drift or missed runs; no dump has its restore verified. | Phase 5 |
| Catalog and lineage | None. | Phase 1 |
| Other planned consumers | Backups, alerting and audit are planned, not built. | v0.2 |

## Components

Named after the keepers and watchers of Ulduar, the titan vault.

| Name | Lore | Role |
|---|---|---|
| **Freya** | Keeper of life, tender of the Conservatory | Catalog: registry of projects, datasets and artifacts, and the lineage between them. Its database is **the Archivum**. |
| **Hodir** | Keeper of winter | Cold archive: immutable, content-addressed storage of raw files, database dumps, reports and models; retention; integrity and restore verification. |
| **Thorim** | Keeper of storms, master of the Arena | Run ledger: every run with its status, timings, row counts and check results, linked to what it read and wrote. |
| **Algalon** | The Observer, who records what happened and judges nothing | History export: writes a project's recorded history as a self-contained folder that another program can read (D43; details *proposed*). |
| **Auriaya** | The watcher who patrols the halls of Ulduar with her sentries (D43) | Monitoring: judges freshness, missed runs, volume drift, backup age and archive integrity from what the other three recorded; reports a verdict and raises alerts. |
| **Mimiron** | The tinkerer | The `mimiron` CLI, the connectors (a directory, `pg_dump`, Google Drive) and the GitHub Action a consumer's workflow calls. |

## Owner decisions and scope rules

The permanent section (D22): decisions stay here, in number order, when a release's section leaves
this file. A dated note amends a decision; its original text is kept — except where D26 required
rewording.

### Scope rules (owner decisions, 2026-11-22)

- **Vault and observatory (D1).** All five components are in v0.1, built in phases: catalog and archive
  first, then tooling, run ledger and monitoring.
  *Amended 2026-12-25 (D43):* a sixth component, the history export, is planned in v0.1 (Phase 4b).
- **Library and CLI first (D2).** A Python package and a CLI that run inside each consumer's existing
  GitHub Actions. Nothing to host or keep online in v0.1. A read-only web view and an HTTP API come in
  a later release.
  *Amended 2026-11-25 (D28):* the Archivum is the exception — a PostgreSQL database the consumer provides
  and keeps online.
- **Process set up in Phase 0 (D3).** The development process (`CLAUDE.md`, agents, skills, hooks,
  checkers, CI) is set up in the first development session. This planning session wrote this file only.
- **Delivery (D4).** One pull request per phase, several commits each. Each phase lists what the owner
  confirms before its code is written.

- **Generic core (D5).** No consumer's name, schema, table or convention enters the package. A consumer
  integrates through an adapter and a configuration file in its own repository.
- **Read-only towards consumers (D6).** Ulduar never writes to a consumer's database or source folder. It
  reads through a role that can only read, and it writes only to the Archivum and the archive store.
- **The vault is immutable (D7).** An archived object is never overwritten. Deletion happens only by a
  declared retention rule and is itself recorded. Recorded history (catalog entries, runs, verdicts)
  is corrected by a new record, never by an edit.
  *Amended 2026-11-25 (D38–D40):* the clean-up of an incomplete put, a purge and the retention or
  redaction of recorded history are deletions in this sense: each is explicit and is itself recorded.
- **Stores (D8).** PostgreSQL 18 for the Archivum; an S3-compatible bucket or a local directory for the
  archive, behind one storage interface.
- **Own schema through its own ledger (D9).** The Archivum's tables are created and changed through
  versioned SQL steps that Ulduar applies itself and records in a ledger table of the Archivum. No
  external migration library.
- **Real services in tests (D10).** Database behaviour is tested on a real PostgreSQL 18 and archive
  behaviour on a real S3-compatible server, both throwaway containers. No mocks; a skipped service
  test fails the done gate.
  *Amended 2026-11-25 (D42):* a third-party service with no local real server is tested against a local
  simulated server built from recorded responses.
- **Never a live system (D11).** No test, workflow or development session of this repository connects to a
  consumer's database, Drive folder or bucket. Running Ulduar against live data is the consumer
  owner's own run.
- **No secrets (D12).** Credentials arrive from the environment at run time. None is stored in the
  Archivum, written to a log or committed.
- **Not a backup system of record (D13).** Hodir archives logical dumps and files and proves they can be
  restored. Point-in-time recovery stays outside Ulduar, with whoever operates the consumer's database
  servers.
  *Amended 2026-11-23 (D20):* a restore check that needs plaintext runs inside the consumer's realm,
  never in Ulduar.
- **No personal data in v0.1 (D14).** The first consumer's data holds no personal data. Archiving
  personal data needs encryption, retention and erasure rules first.
  *Amended 2026-11-23 (D17):* holds for v0.1 as written; lifted only for the personal-data release
  (v0.2 — Personal data).

### Owner decisions (2026-11-23)

D15–D19 were taken in the planning session for the first personal-data consumers; D20–D26 were
confirmed the same day in the review of the pull request that added the personal-data release.

- **An operations platform as consumer (D15).** A consumer may be an operations platform: it deploys
  applications, maintains their PostgreSQL servers and backups, and collects logs and metrics. Its
  applications may hold personal data.
- **Such a consumer uses Ulduar in full (D16).** Thorim records every operations job as a run; Freya
  catalogs dumps and reports; Hodir archives database dumps and collected logs with integrity
  verification; Algalon judges backup age, missed schedules and overdue restore drills, shown in the
  consumer's own console.
  *Amended 2026-12-25 (D43):* the monitoring component named here is now called Auriaya.
- **A personal-data release (D17).** That use includes dumps of applications that hold personal data.
  Before any such data is archived, Ulduar needs required client-side encryption, per-tenant separation,
  declared retention, and recorded deletion and erasure. This release is added to the roadmap for them,
  and D14 is lifted only for it.
  *Amended 2026-11-25 (D34):* the client is the consumer — it encrypts before Ulduar receives the object;
  Hodir encrypts nothing.
- **Not on the critical path (D18).** The consumer writes dumps, encrypted on the database host, to each
  realm's own object-locked bucket first; the hand-over to Ulduar's archive is switched on per realm
  later and is never a condition for a realm to hold real data. Ulduar blocks no consumer.
  *Amended 2026-11-25 (D33):* the same holds in v0.1 for every consumer: a failure to record never fails
  a consumer's job; a command whose purpose is the archive or the verdict still fails with its own exit
  code.
- **The archive is per realm (D19).** A realm is one environment of one application (for example
  `app/uat`). Each realm's archived objects live in that realm's own backup project — its own bucket and
  its own storage credential — so one environment's credential cannot reach another's backups. The
  Archivum (catalog and run ledger) lives in the consumer's management realm and holds metadata only.
- **Point-in-time recovery and plaintext restore checks (D20).** Point-in-time recovery sits with the
  consumer's operations platform, never with Ulduar; a restore check that needs plaintext runs inside
  the consumer's realm, never in Ulduar. Recorded as a dated note on D13.
- **Operations modules are not Ulduar's (D21).** Infrastructure modules (Terraform, VPN, alert routing)
  have no home in this repository; they belong to the consumer's operations platform.
- **Scope rules outlive v0.1 (D22).** The scope rules D1–D14 with their dated notes live in a permanent
  section of this file and do not leave with the v0.1 section. Phase 6's release row is amended
  accordingly. The roadmap was restructured on 2026-11-23 so that this section is that permanent one.
- **The consumers' constraints are decided (D23).** What the first personal-data consumers require of
  this release is decided, not proposed: dumps reach Ulduar as ciphertext only, with the private keys on
  the realm's database host and in an offline escrow, never in the management realm and never available
  to Ulduar; the consumer's post-restore step runs after every path that brings back older data, an
  archive restore verification included, before the data is used for anything, and Ulduar never applies
  erasure or needs plaintext to honour it; retention comes from the consumer's manifest and applies to
  every archived copy; an offboarded tenant's copies age out; deleting a key is never reported as
  erasure, and an erasure or offboarding certificate uses the longest retention among backup lock, dumps
  and archived copies; what Ulduar stores about a consumer carries identifiers, states, counts, sizes
  and checksums only, never names or record contents; legal classification and retention numbers stay
  with the consumer and its counsel. The scope rules P1–P9 restate them.
  *Amended 2026-11-23 (D24):* times of Ulduar's own events may be stored as well.
- **Times are metadata (D24).** What Ulduar stores about a consumer may carry times of its own events:
  when a run started and ended, when a copy was archived, verified or deleted. It never carries a time
  taken from a record's contents.
  *Amended 2026-11-25 (D41):* in a project that holds no personal data, a high-water mark the consumer
  reports may be stored; for a personal-data class the rule stands unless Phase 10's sign-off decides
  otherwise.
  *Amended 2026-12-25 (D44):* a put may also carry an arrival time, which the consumer supplies and Ulduar
  never guesses. *Proposed*: not in a project that holds personal data, unless Phase 7's sign-off allows it.
- **The personal-data release is v0.2 (D25).** Its name is "v0.2 — Personal data" and its phases are
  7–11, so other plans can cite them. What the release contains beyond the owner decisions stays
  *proposed* until its phases' sign-offs.
- **Standalone (D26).** Ulduar is a standalone library: it depends on none of the owner's other projects
  and names none of them anywhere in this repository. Consumers appear by role only. D3, D9, D13–D16,
  D18–D21 and D23 were reworded in place on 2026-11-23 to that end, and the schema ledger is Ulduar's
  own; a checker enforces the rule.

### Owner decisions (2026-11-25)

Taken in the roadmap review held before Phase 1 (D27–D34) and in two independent reviews of the amended
roadmap (D35–D41), and D42, taken the same day on the question Phase 3's sign-off had left open.
D27–D32 and D35–D40 shape the Archivum schema and the object layout from the first phase on.

- **A scope slot from the start (D27).** The Archivum schema (Phase 1) and the object key
  layout (Phase 2) carry a scope from v0.1 on, with a single level. v0.2 fills and extends that slot
  (Phases 7–8); no archived object is ever moved or re-keyed to make room for it (D7).
- **The Archivum is hosted by the consumer (D28).** D2's "nothing to host" covers Ulduar's own code, not
  its database: the Archivum is a PostgreSQL 18 database the consumer provides, keeps online and makes
  reachable from where its jobs run. What that requires — reachability, TLS, connection limits — is
  decided at Phase 1's sign-off, not at adoption. Recorded as a dated note on D2.
- **A shared Archivum is safe to share (D29).** One Archivum may serve several projects on different
  Ulduar versions. The library refuses to work against a schema version it does not support; the schema
  ledger is applied under a lock, so two jobs never apply it at once; one project's credential cannot
  write another project's records.
- **Append-only, enforced by the database (D30).** D7 is enforced in the Archivum itself, not only in the
  library: recorded history is modelled as appended records (a run's end is a new record, not an update),
  and the roles Ulduar connects with cannot update or delete it.
  *Amended 2026-11-25 (D40):* the ledger role alone runs the declared retention and the redaction of
  recorded history.
- **The two stores are reconciled (D31).** A put has a fixed write order, so that an interrupted put
  leaves at worst an object without a catalog entry, never an entry without an object. Ulduar can list
  both kinds of disagreement between the archive store and the Archivum, and Algalon judges the result.
  *Amended 2026-12-25 (D43):* the monitoring component named here is now called Auriaya.
- **The archive outlives the Archivum (D32).** Every archived object is stored with a small object
  manifest beside it, from which its catalog entry can be rebuilt; Ulduar archives a dump of the Archivum
  itself. An object manifest carries nothing the catalog may not carry (D23, D24).
- **Recording never fails a consumer's job (D33).** When the Archivum or the archive store cannot be
  reached, a run still runs and exits with its own status; the failure to record is reported, never
  raised into the consumer's job. A command whose purpose is the archive or the verdict
  (`mimiron archive put`, `mimiron observe`) still fails with its own exit code. Recorded as a dated note
  on D18.
- **The consumer encrypts, never Hodir (D34).** Hodir has no client-side encryption of its own, in v0.1
  or later: an object that must be encrypted is encrypted by the consumer before Ulduar receives it
  (D23), and encryption at rest is the bucket's. The optional client-side encryption proposed for Phase 2
  is dropped.
- **The store enforces immutability (D35).** What D30 is to the Archivum, this is to the archive store:
  the credential that writes an archived object cannot delete or overwrite one, and a deletion runs under
  a separate retention credential. What a consumer's bucket and credentials must offer for that is
  decided at Phase 2's sign-off, and `mimiron doctor` refuses a writing credential that can delete.
- **A put commits only on success (D36).** An object fed from a stream is archived and registered only
  after its producer reports success; a stream that ends early leaves nothing registered. A get hands a
  file over only after its checksum is verified, and a get to a stream that fails verification ends with
  an error.
- **A put and a deletion never race (D37).** A deletion never removes an object that a put of the same
  content has just relied on: the two cannot interleave on one content address. The mechanism is decided
  at Phase 2's sign-off.
- **An incomplete put is cleaned up by a built-in rule (D38).** What an interrupted put leaves behind — a
  temporary object, or an object without a catalog entry — is adopted or removed after a grace period by
  a rule built into Ulduar, and the removal is recorded like any deletion. Recorded as a dated note on
  D7.
- **No free text in a run, and a mistaken write can be purged (D39).** In every release a run records its
  job's name, the type of a failure and the exit status — never a command line, environment variables or
  a message text. An object archived by mistake can be removed by a purge: an explicit command under the
  retention credential, which leaves a record of what was removed, when and for which declared reason —
  identifier, checksum and size, no content and no free text — and is never an edit. Recorded as a dated
  note on D7.
- **The Archivum can forget (D40).** Recorded history has a retention the consumer declares and a
  redaction procedure, both run by the ledger role alone and both recorded: history is kept in
  time-partitioned tables so that it ages out by the declared rule, and a redaction removes a value and
  leaves the record that it did. Nothing ages out unless the consumer declares a rule, and a run records
  no actor identity by default. Recorded as dated notes on D7 and D30.
- **Freshness may be judged from the data (D41).** Besides the times of Ulduar's own events, Algalon may
  judge a high-water mark the consumer reports as a measurement, and an artifact whose content has not
  changed for a declared number of runs. D24 stands for a personal-data class unless Phase 10's
  sign-off decides otherwise; a project without personal data may store the reported mark. Recorded as
  a dated note on D24.
  *Amended 2026-12-25 (D43):* the monitoring component named here is now called Auriaya.
- **A third-party service is tested against a local simulated server (D42).** A service outside Ulduar's
  two stores that has no local real server — Google Drive, the GitHub interface — is tested against a
  simulated server on the local machine, built from recorded real responses. This is the one exception to
  D10; it never covers PostgreSQL or the archive store, and no test connects to the real service (hard
  rule 9).
  Recorded as a dated note on D10.

### Owner decisions (2026-12-25)

- **Algalon exports the history; monitoring gets another name (D43).** The monitoring component of Phase 5
  is no longer called Algalon; its content, decisions and sign-off items stay as they are. Algalon is the
  component that produces Ulduar's recorded history as data another program can read. Confirmed by the
  owner on 2026-12-25: monitoring is named Auriaya; the history export is Phase 4b, after Phase 4 and
  before Phase 5, so in v0.1; its command is `mimiron history export`, and it writes a self-contained,
  versioned folder. Samples of the folder and the command's flags are still shown to the owner and
  confirmed before it is built. Every other detail of Phase 4b is *proposed*. Recorded as dated notes on
  D1, D16, D31 and D41.
- **A put may carry an arrival time (D44).** Optional, supplied by the caller or a connector and never
  guessed: without one, the arrival is unknown. It is built in Phase 3a (*proposed*: before the
  connectors, because a time not recorded cannot be recovered later). The schema step, the public signatures
  and the manifest format, if it changes, are shown to the owner and confirmed before code. The dated notes
  are on D24, H3 and H19; notes on F2–F5 and F27–F31 follow when the details are confirmed. The details in
  Phase 3a are *proposed*.

## Status

| Phase | Release | Status | Pull request |
|---|---|---|---|
| 0 — Development process | v0.1 | Merged | |
| 1 — Freya | v0.1 | Merged | |
| 2 — Hodir | v0.1 | Merged | [Deluha/ulduar#9](https://github.com/Deluha/ulduar/pull/9) |
| Hardening of Phases 1 and 2 | v0.1 | In review | [Deluha/ulduar#16](https://github.com/Deluha/ulduar/pull/16) |
| 3a — Mimiron: the CLI and the first connectors | v0.1 | Not started | |
| 3b — Mimiron: Drive and the GitHub Action | v0.1 | Not started | |
| 4 — Thorim | v0.1 | Not started | |
| 4b — Algalon | v0.1 | Not started | |
| 5 — Auriaya | v0.1 | Not started | |
| 6 — First adoption and release | v0.1 | Not started | |
| 7 — Scopes and the catalog | v0.2 | Not started | |
| 8 — Ciphertext and separation | v0.2 | Not started | |
| 9 — Retention, deletion and erasure | v0.2 | Not started | |
| 10 — Operations runs and verdicts | v0.2 | Not started | |
| 11 — Personal-data adoption and release | v0.2 | Not started | |

## Running a phase

One development session per phase, in order. A phase starts only when the previous phase's pull request
is merged. A phase split in two (3a, 3b) counts as two. Kick-off prompt: "Implement Phase N of
`ROADMAP.md` following its Running a phase section."

1. **Read.** This file, then `CLAUDE.md` and the development skill (both exist from Phase 0 on).
2. **Sign-off first.** Present the phase's sign-off items to the owner as concrete proposals (table
   layouts, signatures, CLI output samples, configuration samples) and wait for confirmation before
   writing code. Record each confirmed decision under the phase, dated, in the phase's first commit. The
   sign-off also names every runtime dependency the phase adds.
3. **Implement.** One commit per table row, in order, each passing the verify command.
4. **Review.** The `reviewer` agent reviews the whole phase diff before the pull request opens; its
   findings are fixed in further commits and reviewed again.
5. **Deliver.** One pull request for the phase; the phase's Status row names it ("In review"). The next
   phase's first commit sets the previous row to "Merged". Each phase adds its entry to the release's "in
   development" section at the top of `RELEASE_NOTES.md` ("v0.1.0 — in development", then "v0.2.0 — in
   development"); the release's last phase (Phase 6, Phase 11) turns it into the release entry and
   removes that release's section from this file.
6. **Stay in scope.** The scope rules bind every phase. A phase that finds an agreed item infeasible, or
   needs something not listed here, stops and asks the owner; it never narrows or widens scope itself.
7. **Exit criteria.** A phase is done when every table row is committed, the verify command passes with
   the test services up, the `reviewer`'s findings are closed, the docs and the release-notes entry are
   in, and every sign-off decision is recorded, dated, under the phase.

*Proposed*: Phase 7 starts only when v0.1.0 is tagged. Phases 7–11 change ask-first items of `CLAUDE.md`
(the Archivum schema, the object layout, the CLI and configuration surface, archive deletion and
retention); a phase's sign-off is where the owner confirms them.

## v0.1 — A vault and observatory for data projects

Goal: a generic Python library and CLI that gives a data project a vault and someone watching it — an
immutable archive of what went in and what came out, a catalog of what exists and where it came from,
a record of every run, and a verdict on whether the data is fresh, complete and recoverable. A
data-pipeline project is the first consumer, not the design target.

### Phase 0 — Development process

Sets up the development process: guidance, agents, hooks, checkers and CI. No product code.

| Commit | Content |
|---|---|
| 1 | `CLAUDE.md`: the four operating principles, short-form hard rules with anchors, the ask-first list — written for this repository. |
| 2 | Agents (`implementer`, `reader`, `reviewer`, `scribe`), hooks (session start, post-edit check) and `.claude/settings.json` with an allow / ask / deny shape. |
| 3 | Development skill as a router with `references/` (architecture and codenames, conventions, style, recipes, QA and CI, checkers, workflows, evals), the path rules, and the generic command skills `verify`, `review-diff`, `db-change`, `guidance-change`. |
| 4 | Package skeleton (`pyproject.toml`, an empty package, `tests/`), the verify command, and the conventions, guidance-integrity and docs-sync checkers with their tests. |
| 5 | Pre-commit, gitleaks, `.editorconfig`, and the CI workflows: pre-commit, docs sync, tests with PostgreSQL 18 and S3-compatible service containers, and the single "CI gate" check. |
| 6 | Local test services: the session-start hook and the dev container start PostgreSQL and the object store and export their connection settings. |
| 7 | `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, `RELEASE_NOTES.md`, the pull request template. |

Sign-off:

- The hard rules: their final wording in `CLAUDE.md`. They restate scope rules D5–D12. *Proposed*: generic core; one canonical helper; safe SQL; no unasked files; the vault
  is immutable; read-only towards consumers; own schema through the ledger; docs move with the code;
  real services in tests; one module per component with a flow-only CLI entry; no secrets stored or logged.
- The ask-first list. *Proposed*: the Archivum schema; the archive's object layout and checksum
  definition; public API and CLI surface; any deletion from the archive and every retention default;
  Algalon's default thresholds and any relaxation of a check; runtime dependencies; supported
  PostgreSQL versions; connecting anything to a system other than the local test services; the
  guidance machinery and CI.
  *Amended 2026-12-25 (D43):* the monitoring component named here is now called Auriaya.
- Package name and layout. *Proposed*: distribution `project-ulduar`, import package `ulduar`, one
  module per component (`freya`, `hodir`, `thorim`, `algalon`), `mimiron` the only CLI entry, dev
  tooling in `dev_tools/`; Python 3.11 or newer.
  *Amended 2026-12-25 (D43):* monitoring is now called Auriaya (*proposed*: module `auriaya`); `algalon` is
  then the history export's module (*proposed*).
- Which conventions apply. *Proposed*: icon status helpers for CLI output only, `logging` in library
  code, strict gating mypy, actions pinned by commit SHA, no `#%%` markers.
- How development sessions get PostgreSQL 18 and an object store. *Proposed*: the official `postgres:18`
  image and a MinIO image, started by the session-start hook; the same images in CI.
- Whether sessions install a review plugin.
- The licence (MIT today).

Sign-off decisions (owner, 2026-11-22: S1–S6 confirmed; S5's object-store image chosen after the
confirmed MinIO image proved unavailable):

| # | Item | Decision |
|---|---|---|
| S1 | Hard rules and ask-first list | Eleven hard rules: generic core; one canonical helper; safe SQL; no unasked files; the vault is immutable; read-only towards consumers; own schema through the ledger; docs move with the code; real services in tests; one module per component with a flow-only `mimiron` entry; no secrets stored or logged. The four operating principles. Ask-first as proposed above plus the licence and the scope rules of this file, as shown at sign-off; the guidance machinery and CI path-gated by `permissions.ask`. Text: `CLAUDE.md`. |
| S2 | Package and layout | Distribution `project-ulduar`, import package `ulduar`, flat at the repository root; one module per component (`freya`, `hodir`, `thorim`, `algalon`); `mimiron` the only CLI entry; dev tooling in `dev_tools/`, not shipped; verify command `python dev_tools/verify.py`; Python 3.11 or newer. *Amended 2026-12-25 (D43):* monitoring is now called Auriaya (*proposed*: module `auriaya`); `algalon` is then the history export's module (*proposed*). |
| S3 | Conventions | Icon status helpers for CLI output only, `logging` in library code, strict gating mypy, actions pinned by commit SHA, no `#%%` markers; with them: codenames, the single `CI gate` check, gitleaks, pre-commit, the path-rule and eval mechanisms, the `settings.json` shape and agent tiers. |
| S4 | Licence | MIT, unchanged. |
| S5 | Local test services | PostgreSQL: the official `postgres:18` image. Object store: `pgsty/minio:RELEASE.2026-08-04T00-00-00Z`, a community MinIO build, pinned — the official `minio/minio` image is no longer on Docker Hub and quay.io is unreachable from cloud sessions. Both started by `python dev_tools/services.py start` (from the cloud session-start hook, locally and in CI) and as compose services in the dev container. No fallback: a service that cannot start fails its tests. |
| S6 | Session plugin | None installed in v0.1's Phase 0; adding one later is a guidance change. |

### Phase 1 — Freya

| Commit | Content |
|---|---|
| 1 | Configuration and connection: how a consumer names its project and points Ulduar at the Archivum. The configuration format with its version key; an unknown key is an error (*proposed*). |
| 2 | The schema ledger (versioned SQL steps, applied once, under a lock, and recorded), the check that refuses an unsupported schema version (D29), and the Archivum schema installed through it. |
| 3 | Catalog model: project, scope (one level in v0.1, D27), dataset, artifact (kind, checksum, size, origin, time), with register and lookup; history is appended, and the database refuses an update or a delete (D30); history tables are partitioned by time, with the declared retention and the redaction procedure (D40). |
| 4 | Lineage: "derived from" edges between artifacts and datasets; ancestors and descendants queries. |
| 5 | Packaging check: licence metadata, the typed-package marker, the SQL steps shipped as package data, and a CI job that builds the wheel, installs it outside the checkout and imports it (*proposed*). |
| 6 | Docs and release-notes entry. |

Sign-off: the Archivum's tables and columns; whether it is its own database or a schema inside a
consumer's (*proposed*: its own database — D29 presumes that one Archivum may serve several projects);
the artifact kinds (*proposed*: raw file, database dump, report, model, log); what identifies a dataset
across runs; the connection contract; the ledger's table and step format; how a consumer installs and
upgrades the Archivum (*proposed*: a library call in Phase 1, a `mimiron` command in Phase 3a); the scope
column and what it is called (D27); what the Archivum's host must offer — reachability from the
consumer's jobs, TLS, connection limits (D28); how one project's credential is kept from another
project's records (D29; *proposed*: one role per project and row-level security); how append-only is
enforced (D30; *proposed*: the recording roles hold insert and select privileges only, and triggers
refuse their updates and deletes; the ledger role alone passes them, for the retention and redaction of
D40); which role applies the ledger and how it is kept apart from the recording roles (D30); the runtime
dependencies this phase adds; the Python versions CI tests (*proposed*: every supported release from 3.11
to the newest); the configuration file format, moved here from Phase 3 (*proposed*: one TOML file in the
consumer's repository, read with the standard library, with a version key, unknown keys refused and
credentials given only as names of environment variables); how a shared Archivum is upgraded without
locking out older clients (D29; *proposed*: each ledger step is declared additive or breaking, the schema
records the lowest library version it still supports, the library refuses only below it, a breaking step
needs an explicit flag, the ledger stores a checksum per applied step, and it is applied under a
transaction-scoped advisory lock with a lock timeout, safe behind a connection pooler); the connection
contract's time limits (*proposed*: a connect timeout, a statement timeout and one total budget per
recording call, D33); read isolation between projects as well as write isolation (*proposed*: select
policies, row-level security forced on the owner too, truncate revoked from the recording roles, the
project in every key, and one policy keyed on a membership table so that onboarding a project is not a
schema change); record identifiers (*proposed*: generated by the client with an idempotency key, so a
retried insert is refused, not duplicated; the client's event time and the database's time both stored);
the lineage edge (*proposed*: it carries an optional run reference from the start, so Phase 4 adds no
second source of lineage; a guard against cycles; a dataset identified by namespace and name); what an
artifact's origin may carry (*proposed*: a path or identifier within the source, never an actor); the
history retention and redaction records (D40), which history may age out or be redacted (*proposed*:
deletion, purge and redaction records never do), how history is partitioned in a shared Archivum
(*proposed*: by project and time), and how a retention or a redaction reaches the object manifests and
the archived dumps of the Archivum, which would otherwise bring a removed value back (D32), and how
creating and dropping time partitions at run time reads under hard rule 7; the server versions accepted
(*proposed*: the server version is checked at connect and an unsupported one is refused with a clear
message; PostgreSQL 19 was reported released on 2026-11-19, and whether it joins 18 is the owner's call
under D8); the library's logging contract (*proposed*: loggers under the package's name, no handler of
its own, the root logger never touched); the public exceptions; the versioning and deprecation policy,
stated in `README.md`; the development toolchain (*proposed*: a locked set of development tools,
container images pinned by digest, a branch-coverage floor in CI, a scheduled dependency and
static-analysis scan, a private channel for vulnerability reports named in `SECURITY.md`, and a
threat-model section there).

Sign-off decisions (owner, 2026-11-26: F1–F35 confirmed as proposed; F28's session opener renamed
`open_catalog`, because convention rule C6 refuses a call named `connect` in a test):

| # | Item | Decision |
|---|---|---|
| F1 | Database | The Archivum is its own database; every object in schema `ulduar`. The bootstrap creates the schema and the ledger table — the only DDL outside a step. |
| F2–F5 | Tables, kinds, dataset identity, scope | Tables `project`, `project_member`, `scope`, `artifact_kind`, `dataset`, `artifact`, `lineage_edge`, `history_retention_rule`, `history_retention_action`, `redaction`, `schema_ledger`; exact DDL: schema step 1 (file `0001_catalog.sql` of Freya's steps). Kinds `raw_file`, `database_dump`, `report`, `model`, `log`, as rows of `artifact_kind`. A dataset is identified by project, scope, namespace and name. The scope column is `scope`: one segment matching `^[a-z0-9][a-z0-9._-]{0,62}$`; every project gets scope `default` when onboarded. |
| F6–F7 | Identifiers, origin | Client-generated UUIDv7; a row's `event_at` equals the id's timestamp, so a retried insert is refused by the primary key; `recorded_at` is the database's time. An origin is an optional path or identifier within the source (at most 1000 characters), never an actor, and redactable. |
| F8–F9 | Lineage | An edge: a child (artifact or dataset) derived from a parent, with an optional run reference. A trigger refuses a node outside the project, a self-edge and a cycle (under a per-project advisory lock). Ancestors and descendants are de-duplicated `(kind, id, depth)`, with an optional `max_depth`. |
| F10–F13 | Roles and isolation | The ledger role owns schema `ulduar`; the NOLOGIN group `ulduar_recorder` is created by step 1; one login role per project is created by the consumer and joined to `ulduar_recorder` by `freya.onboard_project`. Row-level security is enabled and forced on every keyed table, with one policy keyed on `project_member`. Recorders hold SELECT and INSERT only. Triggers refuse UPDATE, DELETE and TRUNCATE on every history table, except for the ledger role inside `SET LOCAL ulduar.maintenance` = `retention` (artifact, lineage edge) or `redaction` (artifact, dataset). |
| F14–F15 | Partitions | Monthly UTC range partitions on `event_at` for `artifact` and `lineage_edge`, by time only; a project's retention is a recorded DELETE, and an empty partition is dropped. Partitions are created only by step-defined functions (install creates three months ahead; a recording call that meets a missing partition creates it once, then retries); R7 states this reading. |
| F16–F18 | History retention and redaction | A retention rule is appended per project and history; the latest wins; no rule means keep for ever. Applying a rule lists by default (dry run) and records an action in the same transaction as the delete. Ages out: artifact, lineage edge. Redactable: `artifact.origin` (to NULL), `dataset.name` and `dataset.namespace` (to `redacted:<id>`). Reasons: `personal_data`, `secret`, `recorded_by_mistake`. Retention and redaction records never age out and are never redacted. Object manifests carry no redactable field; Phase 2 writes the removal records to the store and re-applies them after a restore or a rebuild. |
| F19–F22 | Ledger | Steps in `ulduar/freya/steps/NNNN_<name>.sql` with `-- ulduar-kind:` and `-- ulduar-min-library:` headers, never edited once released. The ledger table records step, name, kind, SHA-256, minimum library version, applying version and time. `freya.install(config, allow_breaking=False)` installs and upgrades in one transaction under a transaction-scoped advisory lock with a lock timeout. A breaking step needs the flag; a changed checksum of an applied step is refused. At connect, the library refuses a schema whose minimum library version is above its own, or one with an unknown breaking step. |
| F23 | Server versions | PostgreSQL 18 only, checked at connect. |
| F24–F26 | Configuration and connection | One TOML file (default `ulduar.toml`), read with `tomllib`: `version = 1`, `[project]` name and scope, `[archivum]` `dsn_env`, the optional `ledger_dsn_env` for the ledger role (confirmed 2026-12-23) and the timeouts. Unknown keys are refused; credentials are given only as names of environment variables. psycopg 3, one connection per catalog session, no pool, no prepared statements, transaction-scoped settings only. Timeouts: connect 10 s, statement 30 s, lock 5 s, 60 s budget per call. A non-loopback host needs `sslmode` `verify-full` or `verify-ca`. A job holds at most one connection. |
| F27–F31 | Public surface | `ulduar.config`, `ulduar.errors` and the `ulduar.freya` facade with the calls of F28 (`install`, `schema_status`, `onboard_project`, `open_catalog`, `declare_history_retention`, `apply_history_retention`, `redact`, and the catalog session's register, get, find, lineage, ancestors and descendants calls). Exceptions under `UlduarError`. Loggers under `ulduar.*` with no handler of their own. SemVer, with a deprecation warning for at least one minor release. |
| F32 | Runtime dependency | `psycopg>=3.2.4,<4` (raised from 3.2, 2026-12-23: earlier releases lack the transaction-timeout error or lose its code), plus the extra `project-ulduar[binary]` for `psycopg[binary]`. |
| F33–F35 | CI and toolchain | CI tests Python 3.11 to the newest release `actions/setup-python` offers. The packaging check builds the wheel and imports it outside the checkout. Also: a hashed dev-tool lock, container images pinned by digest, a 90 % branch-coverage floor on `ulduar/`, a weekly `pip-audit` and CodeQL workflow, and GitHub private vulnerability reporting with a threat model in `SECURITY.md`. |

*Amended 2026-11-26, after the phase review (owner-confirmed; step 1 had not been released, so it was edited in
place):* `ensure_partitions` serialises its callers and tolerates a partition another caller made, runs in UTC
with ISO dates, accepts times from 15 years back to 2 years ahead and refuses truncate on every partition;
`ensure_partitions` and `drop_empty_partitions` take `lineage_edge` before `artifact`, the order a lineage
recorder takes them; the lineage trigger requires READ COMMITTED, which every connection pins; `recorded_at` is
stamped by the database with `clock_timestamp()`; a maintenance mode admits only its operation (`DELETE` for
retention, `UPDATE` for redaction); an artifact's dataset is in the artifact's own scope. `add_lineage` takes
optional edge ids, so a retried call returns the stored edges (F6). `ulduar.config.check_name` is public.

### Phase 2 — Hodir

| Commit | Content |
|---|---|
| 1 | Storage interface with two backends: a local directory and an S3-compatible bucket; both refuse to overwrite an existing key; the local backend follows no symbolic link, stores regular files only, creates exclusively and syncs to disk before an object is registered (*proposed*). |
| 2 | Put: stream an object in, checksum it, store it under its content address inside its scope (D27) with its object manifest beside it (D32), then register it with Freya — in that order (D31), and only once the producer has reported success (D36); an identical object is stored once within its scope. |
| 3 | Get and restore: fetch by catalog entry; the checksum is verified before a file is handed over (D36). |
| 4 | Verify: re-read stored objects and compare checksums, in full or by sample; record the result in the Archivum; verification rotates through every object within a declared period (*proposed*). |
| 5 | Retention: declared classes, a dry-run listing of what a rule would remove, recorded deletion under the retention credential (D35), never interleaved with a put of the same content (D37); an object referenced under several classes is kept by the longest (*proposed*). |
| 6 | Reconcile: list objects without a catalog entry and catalog entries without an object, and record the result in the Archivum (D31); rebuild catalog entries from object manifests (D32); the built-in rule for what an interrupted put left behind, run under the retention credential (D35, D38). |
| 7 | Purge: an explicit, recorded removal of an object archived by mistake, under the retention credential (D39). |
| 8 | Docs and release-notes entry. |

Sign-off: the object key layout with its scope slot (D27); the checksum (*proposed*: SHA-256); the object
manifest's fields and format (D32) and how it meets deduplication (*proposed*: one manifest per
registration); the tables that record a verification, a reconciliation and a deletion — Thorim's runs
arrive only in Phase 4; retention classes and their defaults (*proposed*: no retention rule exists unless
a consumer declares one; D38 and D39 are the only other deletions) and how they meet deduplication
(*proposed*: the longest retention among an object's references wins); the runtime dependencies this
phase adds (*proposed*: the S3 client as an optional extra); what a bucket and its credentials must offer
so that the store itself refuses an overwrite or a deletion by the writing credential (D35; *proposed*: a
writing credential without delete rights, a bucket policy that admits only conditional writes or else
versioning, a separate retention credential, object lock recommended and not required), how that reads
for a local directory (*proposed*: file permissions, documented as the weaker guarantee), and the written
list of capabilities an S3-compatible store must have; how a put from a stream is committed or abandoned
(D36); how a put and a deletion are kept apart (D37; *proposed*: both take the same lock on scope and
content address in the Archivum, and the deletion re-checks the object's references under it); the grace
period and the record of the incomplete-put rule, and that reconcile ignores an object younger than it
(D38); the purge command, its record and the list of reasons a purge may declare (D39); how a file whose
size is known is stored (*proposed*: hashed first, then written straight to its final key with a
conditional write — no temporary object) against a true stream, whose address is known only when it ends
(*proposed*: a temporary key and a copy, or a local spool with a declared ceiling; the temporary object
leaves by the rule of D38), with the largest supported object, the part size, the behaviour above the
size one copy request may carry and the clean-up of unfinished multipart uploads; how a deletion is
recorded on a versioned or locked bucket (*proposed*: two appended records — the intent, then the
confirmation once the store shows no version of the key — and only the confirmation counts as gone); the
retention safeguards (*proposed*: the newest copies of a dataset are never deleted by age alone, a run
deletes no more than a declared number of objects without an explicit flag, a shortened rule applies only
after a recorded confirmation, and a scheduled run lists by default); whether a retention is fixed when
an object is archived or read from the configuration of the day; the format's own version (*proposed*:
the checksum's algorithm in the key, a format version in the object manifest, a write-once marker at the
store's root that the library checks, and a plain-text description of the layout beside it); where object
manifests live so that a rebuild need not list every object (*proposed*: under their own time-ordered
prefix) and which records beyond catalog entries are also written to the store (*proposed*: deletion and
purge records); the storage classes accepted (*proposed*: immediate retrieval only; no bucket rule may
expire or move an archived object); whether a copy still passes where a bucket policy enforces
conditional writes, tested before the stream path is fixed; the object store the tests run on, whose
upstream project was reported archived in 2026 (Phase 0's S5); the tests of an interrupted and of a
concurrent put
(*proposed*: one injected failure per step of a put, and two connections for put against put and put
against deletion — whether a failing wrapper over a real backend is allowed under hard rule 9 is the
owner's call). Hodir has no client-side encryption (D34).

Sign-off decisions (owner, 2026-11-26: H1–H22 confirmed as proposed, after a probe of the pinned object store
showed that conditional `PutObject` and `CompleteMultipartUpload` are honoured, that a SHA-256 checksum header is
enforced, that `CopyObject` ignores `If-None-Match` and overwrites, and that a bucket-policy condition on
`s3:if-none-match` is refused; H23–H31 confirmed the same day):

| # | Item | Decision |
|---|---|---|
| H1–H2 | Key layout, checksum | `<prefix>/<project>/<scope>/_objects/sha256/<h[0:2]>/<h>`; SHA-256 of the stored bytes, named in the key. Fixed segments start with `_`, which no scope segment can (`NAME_PATTERN`), so v0.2 adds scope levels between `<project>/` and `/_objects` and no v0.1 key moves (D27). |
| H3 | Object manifest | One JSON file per registration at `<prefix>/<project>/<scope>/_manifests/<yyyy>/<mm>/<artifact_id>.json`: `format` 1, `artifact_id`, `event_at`, `project`, `scope`, `kind`, `checksum`, `size`, `dataset_id`, `retention_class`. No origin, no dataset name or namespace (F18). A rebuild re-registers under the same `artifact_id`. *Amended 2026-12-25 (D44):* *proposed*: a manifest also carries the arrival time, in a format of its own (Phase 3a). |
| H4 | Records in the store | Deletion intents and confirmations, purges, incomplete-put removals, history-retention actions and redactions, at `<prefix>/<project>/_records/<yyyy>/<mm>/<record_id>.json`, written once per record id by every Hodir maintenance call; a rebuild re-applies those the Archivum lacks. |
| H5 | Format version | A write-once marker `<prefix>/ulduar-archive.json` (`{"format": "ulduar-archive", "version": 1}`), checked on every open (`ArchiveFormatError`), and a write-once plain-text `<prefix>/LAYOUT.txt`. |
| H6 | Known-size put | Hashed first, then written straight to its final key with `If-None-Match: *` and the SHA-256 checksum header; a 412 means the object exists and is relied on. Order: object, manifest, registration (D31). |
| H7 | Stream put (D36) | Spooled to a local file while hashing, up to `spool_limit_gib`, then stored as H6 once `commit()` is called; leaving without it deletes the spool and stores nothing. No temporary object in the store and no copy. |
| H8 | Large objects | A single PUT below 64 MiB; above, a multipart upload with a SHA-256 per part and a conditional complete; part size 64 MiB or `size / 10 000` rounded up to a MiB; largest object 5 TiB. A failed upload is aborted; reconcile aborts unfinished uploads older than the grace period. |
| H9 | Get | To a file: a partial file beside the destination, verified, synced, renamed; an existing destination is refused. To a stream: `IntegrityError` at the end on a mismatch. |
| H10 | Verify | Re-reads every byte and compares SHA-256 itself; full, or `sample=N` — the N objects whose last passing check is oldest, never-checked first. The rotation period is an Algalon expectation (Phase 5). A storage class that cannot be read at once is a finding. *Amended 2026-12-25 (D43):* the monitoring component named here is now called Auriaya. |
| H11 | Reconcile, incomplete puts (D31, D38) | Reconcile lists objects without an entry, registered entries without an object (unless a confirmed deletion explains it) and unfinished uploads, ignoring anything younger than the grace period. `clean_incomplete(dry_run=True)` (deleter credential) adopts an orphan with a manifest and removes, with a record, one without. Grace period: 7 days by default, at least 1 day. |
| H12–H13 | Retention classes | No class keeps for a limited time unless declared. A put names its class, fixed at archive time; the keep period is the latest rule recorded in the Archivum, declared by the ledger role. An object is deletable only when every registration of it has expired under its own class; a class without a rule keeps for ever. |
| H14 | Safeguards | `keep_newest` defaults to 1 (the newest copy of a dataset is never deleted by age alone); `max_deletions_per_run` defaults to 100 unless a flag is given; a shortening rule needs `confirm_shortening=True`, recorded in the rule (a rule that keeps for ever never shortens, whatever its `keep_newest`; confirmed 2026-12-23); apply is a dry run by default. |
| H15 | Put against deletion (D37) | Both take a transaction-scoped advisory lock on (project, scope, checksum). A put, under it, checks the object exists, then writes its registration (if the object is gone it uploads again). A deletion commits its intent, then under the lock records `cancelled` if a registration arrived after the intent, or deletes every version and the content's manifests and records `confirmed` once no version is left; under object lock the intent stays open. |
| H16 | Purge (D39) | `purge(config, scope, checksum, reason)` under the deleter credential, reasons as redaction's (`personal_data`, `secret`, `recorded_by_mistake`); removes the object, its versions and its manifests; records identifier, checksum, size and reason; catalog entries are untouched. |
| H17 | Tables | Step 2 (`0002_archive.sql`, additive): `archive_registration`, `archive_retention_rule`, `archive_deletion` (never ages out, never redacted), `archive_check` and `archive_finding` (monthly partitions); row-level security, append-only triggers and grants as step 1. |
| H18 | Bucket and credentials (D35) | Writer: put, get, list and multipart actions including abort, no delete. Deleter: a separate credential that deletes objects and versions. Overwrites refused by the store through a conditional-write policy or versioning (MinIO: versioning only); object lock recommended; immediate-retrieval classes only; no lifecycle rule may expire or move an object. Directory: files 0444, linked into place, no symbolic link followed, regular files only — the weaker guarantee. |
| H19 | Public surface | The `ulduar.hodir` facade: `open_archive(config)` with `put_file`, `put_stream`, `get`, `get_stream`, `verify`, `reconcile`, `rebuild`; `declare_retention`, `apply_retention`, `clean_incomplete`, `purge`. Exceptions `ArchiveUnavailable`, `IntegrityError`, `ArchiveFormatError`. A put raises on failure (D33). The storage interface stays private until Phase 3a. *Amended 2026-12-25 (D44):* a put also accepts an arrival time (Phase 3a). |
| H20 | Configuration | An optional `[archive]` table: `backend` (`s3` or `directory`), `path`, `bucket`, `prefix`, `region`, `endpoint_url_env`, `proxy_env`, `spool_dir`, `spool_limit_gib` (100), `incomplete_put_grace_hours` (168), `max_deletions_per_run` (100), and `[archive.writer]` / `[archive.deleter]` naming environment variables only. |
| H21 | Runtime dependency | `boto3>=1.36,<2` as the extra `project-ulduar[s3]`; the directory backend needs none. |
| H22 | Tests | The pinned MinIO stays; a second server arrives in Phase 3a (amended 2026-12-23). The test services provision a writer user without delete and a deleter user. A wrapper in `tests/` that passes every call to the real backend and raises at a chosen step is allowed under hard rule 9. Put against put and put against deletion run on two connections. |
| H23 | Freya's component hook | `Catalog.transaction(what)` (public): one transaction on the session's connection with the time limits, error translation and partition retry; Hodir registers the artifact through `register_artifact`, then writes its registration under the address lock in it. Thorim and Algalon reuse it (F26 holds: one connection per job). *Amended 2026-12-25 (D43):* the monitoring component named here is now called Auriaya. |
| H24–H27 | Phase 1 knock-ons | `freya.redact` takes an optional `record_id`; an artifact whose object is still archived does not age out of history; step 2 replaces `ensure_partitions` and `drop_empty_partitions` to cover the two new partitioned tables, and both join `HISTORIES`; the dev container provisions the same writer and deleter users. |
| H28 | Rebuild in two steps | `Archive.rebuild` (recording role) re-registers artifacts from manifests and restores deletion records, and lists the redaction and history-retention records of the store; `freya.reapply_removals(config, records)` (ledger role) applies those the Archivum lacks under their original ids — one connection at a time. |
| H29 | Surface confirmed after the phase review | `freya.redact(..., redaction_id=)` (H24's keyword, renamed: `record_id` names the redacted record); `Catalog.transaction(what, work, *, event_ats=())` takes a callable so it can retry on a missing partition; `freya.ledger_transaction`, the ledger-role counterpart; `ulduar.freya` exports `Connection`, `RetentionAction`, `ReapplyResult`; the `ulduar.hodir` facade exports its result records (`Reconciliation`, `Rebuild`, `OpenIntent`, `Adoption`, `Orphan`, `CleanupRun`, `UnfinishedUpload` among them); `[archive.writer]` / `[archive.deleter]` hold `access_key_env`, `secret_key_env` and an optional `session_token_env`; step 2 grants the recording group SELECT on `redaction` and `history_retention_action` (its own project's rows) and EXECUTE on `artifact_is_archived`, for the record sweep of H4. |
| H30 | Shared rules below the components | The schema name and `qualified`, the artifact kinds, the history and redaction vocabularies and the validators both components use move to one private module below them, `ulduar._schema`, as `_db` and `_ids` sit; Hodir imports no Freya module outside the facade (R10). |
| H31 | Amendments after the phase review | H10: `sample=N` takes the N objects whose last check of any outcome is oldest, never-checked first, so a failing object no longer holds the rotation. H12–H14: an object's age counts from its registration's `recorded_at` against the database's clock (a rebuild restarts it, erring towards keeping); `apply_retention` takes no `now`. H8: reconcile only reports unfinished uploads; `clean_incomplete` aborts them. |
| H32 | Deletion order and schema step 3 (confirmed by the owner, 2026-12-23) | H15's order, after the re-review, under the address lock. With no version of the object left, a deletion confirms, except that it cancels, and logs an error, when a later registration is not due. Otherwise it cancels on a later registration or an object no longer due, else deletes every version, outside the call budget, and confirms. The manifests of its registrations are deleted after the outcome commits, and `clean_incomplete` removes any that outlive it. Manifests an interrupted put left without a registration are deleted by a purge before it confirms, under the same lock; one that arrives after the object is gone stays, because a rebuild ignores it unless the same content is archived again (corrected 2026-12-23). Schema step 3: a restored deletion keeps its original time (`first_recorded_at`), and `ensure_partitions` searches `pg_temp` last. |

### Hardening of Phases 1 and 2

A full review of the merged Phases 1 and 2, before anything is built on them. The owner confirmed the items
on 2026-12-23; one pull request, one commit per topic.

| # | Item | Decision |
|---|---|---|
| K1 | Restored history rule | After a rebuild, a restored history rule removes what it had removed and nothing more: `freya.reapply_removals` appends a rule after it, which repeats the rule in force when that one was declared later and otherwise keeps for ever, so nothing further ages out until the owner declares a rule again. |
| K2 | Retention against registration | Schema step 4: a registration takes a shared lock that the retention of artifact history takes exclusively, so an artifact cannot age out while it is being registered. |
| K3 | Longest keep period | `keep_days` is at most 36,500 (100 years), in Python and in schema step 4; a larger value recorded earlier is read as the limit. |
| K4 | One clock | History retention reads the database's clock; `freya.apply_history_retention` loses its `now` argument, as `apply_retention` did (H31). |
| K5 | A slow rule | A history-retention rule whose failure closes the connection is reported; the run reconnects and continues with the other rules. |
| K6 | Project isolation | `mimiron doctor` (Phase 3a) checks again that each login is limited to its own project. Opening the catalog does not check it, which could lock out running jobs. |
| K7 | Deletion order | The correction in H32. |
| K8 | CI and dependencies | CI and development install from the hashed lock; one job tests the lowest supported dependency versions; the wheel is tested with its `s3` extra; a test keeps the locks and `pyproject.toml` in step. |

The owner confirmed the exact DDL of schema step 4 on 2026-12-23.

### Phase 3a — Mimiron: the CLI and the first connectors

| Commit | Content |
|---|---|
| 1 | `mimiron` CLI skeleton, configuration loading, console helpers, exit codes, the text and JSON output. |
| 2 | Commands to install or upgrade the Archivum and to onboard a project. |
| 2b | The optional arrival time of an artifact (D44); *proposed*: schema step 5, the catalog's register call and the archive's put calls, the object manifest, the rebuild and the clean-up of incomplete puts; tests with an Archivum and an archive written before the change. |
| 3 | `mimiron archive put / get / list / verify / reconcile / purge` and `mimiron catalog show / lineage`, with the library call behind `archive list`; *proposed*: `archive put` takes the arrival time (D44) by a flag, and `list` and `show` print it, or "unknown" (flag and output are still to be shown and confirmed). |
| 4 | Maintenance commands: rebuild, re-applying removals, declaring and applying retention (archive and history), the clean-up of incomplete puts, and redaction. |
| 5 | Connector: a directory of files (reports, exports, models). |
| 6 | Connector: `pg_dump` of a database, read-only, streamed into the archive; the same connector archives a dump of the Archivum itself (D32); a dump is committed only when `pg_dump` exits successfully (D36). |
| 7 | A second S3-compatible server in the test services, so that more than one implementation is tested. |
| 8 | `mimiron doctor`: the configuration, the connections and the stores; refuses a writing credential that can delete (D35) and a consumer-database role that can write (D6); checks project isolation (K6) and the `pg_dump` client's version; probes the consumer's own bucket for the capabilities Hodir requires, and refuses one whose lifecycle rules move or expire archived objects (confirmed 2026-12-23). |
| 9 | Docs and release-notes entry. |

**The arrival time (D44)**, confirmed by the owner on 2026-12-25 as optional and never guessed. The exact DDL,
signatures, flag and manifest format are shown to the owner and confirmed before row 2b is written.
*Proposed*:

| Item | *Proposed* |
|---|---|
| Meaning | When the file reached the consumer, as the consumer states it. Not when it was made, changed or archived. Ulduar stores the statement and does not check that it is true. |
| Absent | Stored as unknown, never filled from the clock, a file's modification time or the artifact's identifier. Artifacts recorded before the change stay unknown. |
| Value | A time with its zone, kept to the millisecond. One without a zone is refused, and so is one later than the database's clock at the put, beyond a small tolerance shown with the signatures. A rebuild does not repeat the clock check. |
| Schema | Step 5, additive: one nullable column on the artifact table. The oldest library version that may still use an upgraded Archivum is stated in the step's header and shown with the DDL. |
| Object manifest | Format 2, written only when a time is given; format 1 stays for the rest and is read as before. No stored manifest is rewritten. A rebuild and the clean-up of incomplete puts restore the time. The code of Phases 1 and 2 refuses format 2, and its purge leaves such a manifest behind with a warning if no registration names it, so every job sharing an archive is upgraded before the first such put. An existing archive keeps its write-once `LAYOUT.txt`, which does not list the new field. |
| A repeated put | Under the same identifier the time counts as content: a different one, or one given only once, is refused. A recorded time is never changed or filled in later. A wrong time is corrected by a new put under a new identifier; the wrong record stays, and nothing marks it as wrong. |
| Connectors | A connector passes a time only from a source the consumer declares; otherwise the arrival is unknown. The `pg_dump` connector never passes one. A file's modification time or a Drive timestamp is not such a source: neither proves when the file arrived. |
| Retention | The time itself changes nothing: an object's age still counts from its registration (H31). A put that corrects a time is a new registration, so it restarts the object's age and counts as the newest of its dataset: with a rule that keeps the newest N, it can push a newer delivery out of that protection. How a wrong time is corrected is therefore settled with the signatures. |
| Personal data | v0.1 holds none (D14), so Phase 3a has nothing to check. Phase 7 builds the refusal for a project that holds personal data, unless its sign-off allows the time (D24). The time is not redactable. The manifest's copy goes with the object; the catalog's copy stays after a purge and leaves only when the artifact's record ages out by a declared history rule. |

### Phase 3b — Mimiron: Drive and the GitHub Action

| Commit | Content |
|---|---|
| 1 | Connector: a Google Drive folder, archiving files that are new or changed since the last run. |
| 2 | A composite GitHub Action that installs Ulduar and runs one `mimiron` command. |
| 3 | Docs and release-notes entry. |

**Sign-off of Phases 3a and 3b, confirmed by the owner (2026-12-23):**

| # | Item | Decision |
|---|---|---|
| M1 | Command layout | `mimiron <group> <command>`; common flags `--config` (default `ulduar.toml`), `--project`, `--dry-run`, `--yes` and `--format text\|json`. The JSON output carries a version number. |
| M2 | Exit codes | 0 success, 1 a failing verdict, 2 a usage or environment error, 3 could not judge. |
| M3 | How `pg_dump` runs | Custom format only; a client at least as new as the server; the password never on a command line; row counts recorded with each dump, for the restore drill (Phase 5). Source servers: PostgreSQL 14 to 18. |
| M4 | A dump of the Archivum (D32) | Taken with the ledger role and `--enable-row-security`, its row counts compared so that a dump cut short by row security is noticed; it goes to the configured archive store. |
| M5 | A role that can write (D6) | `doctor` refuses a consumer-database role that is a superuser, owns objects, or holds any write or create privilege, directly or through membership. |
| M6 | Drive | The consumer's own read-only service account; the client is an optional extra. A change is detected by the file's identifier with its checksum or version, and a download is checked against the source. A Google-native file uses a declared export format or is listed as not archived. A deletion at the source is recorded. |
| M7 | The simulated Drive server (D42) | Built from responses the owner records once, without credentials or real contents. |
| M8 | The GitHub Action | Lives in this repository and installs the code at its own ref. |
| M9 | Credentials | Each client's standard chain, short-lived identities preferred over a stored key. |
| M10 | Interfaces | The storage and connector interfaces are small, typed, synchronous and public. |
| M11 | The directory connector | Treats links and special files as the local backend does (H18). |
| M12 | Systems and scope | Linux is supported, macOS on a best-effort basis; a connector for workflow logs stays Later. |

Still shown to the owner at the start of each phase, before code: the exact command names, samples of the
text and JSON output, the public signatures, the configuration keys the connectors add, the second test
server and its image, the Drive client's name and version range, and the details of the arrival time (D44),
which the owner confirms before code. Open questions, also settled then:

- Whether `mimiron doctor`, and later `mimiron run` and `mimiron observe`, are exceptions to M1's groups.
- Where a dump's row counts (M3, M4) and a deletion at the source (M6) are recorded: neither the manifest nor
  the Archivum has a place for them, and measurements arrive only in Phase 4.
- How PostgreSQL 14 to 17 sources (M3) are tested: the test services run 18 only.
- How a `pg_dump` client that is new enough reaches the runner (M3).
- How `doctor` counts privileges every role holds through `PUBLIC` (M5): PostgreSQL 14 lets every role create
  in the schema `public`, and every version lets it create temporary tables, by default.
- How the standard credential chains (M9) fit the deleter's separate credentials (D35).
- Whether the public interfaces of M10 fall under the versioning policy.

### Phase 4 — Thorim

| Commit | Content |
|---|---|
| 1 | Run model: a run of a named job, with start, end, status (`cancelled` among the outcomes), a link from a retry to the run it repeats, and where it ran (workflow, commit), read through a replaceable description of the environment (*proposed*); a run's id may be supplied by the caller; a run records its job's name, a failure's type and the exit status, never a command line, environment variables or a message text (D39). |
| 2 | Python API: a context manager that opens and closes a run and records a failure before re-raising, and calls that open and close a run by its id, for a job that spans processes; a failure to record is reported and never fails the consumer's job (D33). |
| 3 | Measurements: named numbers per run (row counts, durations, file counts). |
| 4 | Inputs and outputs: a run links to the artifacts it read and wrote, feeding Freya's lineage. |
| 5 | `mimiron run -- <command>`: wrap any command as a recorded run; `mimiron runs list / show`; the command's exit status is passed through and signals are forwarded (*proposed*). |
| 6 | Docs and release-notes entry. |

Sign-off: the run tables; how a run that never reported its end is represented; the measurement naming
scheme; what Thorim reads from the GitHub Actions environment; whether a consumer's own check results
(such as data-quality checks) are stored as measurements or as their own records; how a failure to record
is reported and told from a missed run (D33; *proposed*: a warning, a non-zero count in the output, a
workflow annotation and a line in the job summary, and a "recording gap" that Auriaya reports as such; a
refused schema version (D29) is reported the same way; whether unrecorded records are spooled to the
archive store and replayed stays open); how the environment a run reports is made replaceable — v0.2's
jobs do not run in GitHub Actions; the time a recording call may take before it gives up, and that after
a first failure a run stops trying (D33; *proposed*: the budget of Phase 1's connection contract); the
run's identity (*proposed*: a run identifier, a parent run, an attempt number, and start, completion,
failure and cancellation as appended events; caller-supplied ids, opening and closing by id, `cancelled`
and links between retries are confirmed, 2026-12-23); whether each run records the client library's
version (*proposed*: yes, so that a client locked out by an upgrade is visible); that no actor identity
is recorded unless the consumer asks for it (D40).

### Phase 4b — Algalon

Everything in this phase is *proposed*, except what is marked confirmed. It is a phase of its own; Phase 4
keeps its number. Confirmed by the owner on 2026-12-25 (D43): its place after Phase 4 and before Phase 5,
in v0.1; the command `mimiron history export`; and that it writes a self-contained, versioned folder.
Samples of the folder and the command's flags are still shown and confirmed before it is built.

Algalon writes one project's recorded history into a self-contained, versioned folder that a program can
read offline, without Ulduar, PostgreSQL or a credential. It is a generic export: it knows no consumer and
changes nothing for one. It writes only that folder, never to the Archivum, the archive store or a consumer
(D6). It does not judge, forecast or alert: verdicts are Auriaya's.

| Commit | Content |
|---|---|
| 1 | Reading: the list calls that Phases 3a and 4 have not added (scopes, datasets, registrations, lineage edges, deletions, redactions, history-retention actions), from one consistent, read-only snapshot of the Archivum; a way to open the archive that cannot write. |
| 2 | Export format, version 1: documented files with a format version and a checksum of every file; a fixed order and no time of export in them, so that the same recorded state gives the same record files, byte for byte; a statement of what is unknown or left out. |
| 3 | Deliveries: every artifact with its identifier, kind, dataset, origin, size, checksum and the state of its content (archived, deleted, or no registration recorded); a repeated delivery stays a record of its own; every time under its own name, with its meaning: arrived, archived or unknown. |
| 4 | Context: lineage; runs with their outcome, measurements, inputs and outputs; deletions, redactions and history-retention actions, so that a gap is explained; what is known of the periods in which recording was on. |
| 5 | Content on request: the archived bytes, each verified against its checksum as it is copied. |
| 6 | `mimiron history export`: the one command; it refuses a destination that exists. |
| 7 | Docs, with the format's description, and release-notes entry. |

What the records can give, checked against the code of Phases 1 and 2 on 2026-12-25:

| Need | Today | Missing |
|---|---|---|
| Deliveries: identity, dataset, origin, size, checksum | Recorded. The origin is optional text and the only field of an artifact that can hold a file's name; it may be absent or redacted. A rebuild from the archive loses every origin, and the dataset unless the Archivum still holds it. | List calls |
| Content | Readable and verified while it is archived; an object in a cold storage class cannot be read at once. | A read-only way to open the archive; deleted content cannot be exported |
| When it was archived | The registration's time, from the database clock. For a record that a rebuild or the clean-up of incomplete puts registered, it is the time of that repair, and nothing marks the record. | A mark needs a schema change |
| When it arrived | Not recorded yet. The time inside an artifact's identifier is the start of the put or a time the caller chose, and the two cannot be told apart, so its meaning is "unknown". | Phase 3a records it when it is supplied (D44); for everything else it stays unknown |
| Repeated deliveries | Each put is its own record; the content is stored once per scope. A put repeated under the same identifier is one delivery. | List calls |
| Lineage | What the consumer recorded. A rebuild from the archive alone loses it. | List calls |
| Runs and their outcome | Not recorded. | Phase 4 |
| Refused files | Not recorded: a refused put is raised to the caller. | A count could be a measurement of Phase 4; naming the file needs a schema change |
| Periods in which recording was on | Only when the project and its scopes were onboarded. | List calls; Phase 4 can give evidence (a recorded run that found nothing); a declared period needs a schema change |
| Deletions and purges | Recorded with checksum, size, cause and times. | List calls |
| Redactions | Recorded with the field and the reason, never the value. | List calls |
| History that aged out | The rule, the cutoff and the number of rows removed. | List calls; the removed records cannot be named |

Place, after Phase 4 and before Phase 5: confirmed by the owner on 2026-12-25 (D43). For: runs and the
evidence of recording exist by then, so the first format holds them. Against: monitoring and the v0.1.0
release wait for one more phase. The alternatives not taken: before Phase 4, possible with Freya and Hodir
alone, but a second format version follows as soon as runs exist; or after v0.1.0, which delays nothing and
leaves readers of the history waiting.

Sign-off, each with its proposal. A schema change confirmed here gets a commit of its own before the first row
above:

| Item | *Proposed* |
|---|---|
| Command | Confirmed 2026-12-25 (D43): `mimiron history export`. Still open: its flags, shown and confirmed before it is built. |
| Format | Confirmed 2026-12-25 (D43): a self-contained, versioned folder. Still open: its files, layout and versioning policy, shown with a sample and confirmed before it is built. |
| Arrival time: may a put carry one, supplied by the caller or a connector? | Confirmed 2026-12-25 (D44): optional and never guessed; built in Phase 3a, where its details are. |
| Repaired records | A record registered by a rebuild or a clean-up is marked as such (schema change). |
| Refused files | Counted as a measurement of the run (Phase 4), not named. |
| Periods of recording | Stated only from recorded evidence, otherwise "unknown": "nothing arrived" is never claimed for a time when nobody may have been recording. |
| Snapshot | One transaction that sees one state, with a time limit of its own; today's connection contract gives each statement a new view and ends a transaction after 60 seconds by default. |
| Content that cannot be read | Deleted while the export runs: the export fails and leaves no folder that looks complete. In a cold storage class, missing or damaged: listed as not exported, with the reason. |
| Credentials | A database role and a store credential that can only read. Today's recording role can also insert, so the role needs a schema step. |
| Verification results | Left out: they change with every check. |
| Copies outside the vault | An export is not reached by Ulduar's retention, redaction and purge: a value removed later stays in an earlier export. The docs and the export itself say so. |
| Sensitive values | Origins and dataset names are exported as recorded and may be sensitive. The export never writes the credentials it runs with; a secret that a consumer recorded in an origin, a name or a file is exported as recorded, unless it was redacted or purged first. |
| Personal-data classes | Left out, and named as left out, until the v0.2 rules say otherwise. |

### Phase 5 — Auriaya

| Commit | Content |
|---|---|
| 1 | Expectation model: declared per project in configuration, evaluated only from recorded history; a warning and a failing level, ages down to the minute, and a pause for one expectation (confirmed 2026-12-23). |
| 2 | Freshness and schedule: a dataset or job older than its allowed age; a scheduled run that never came; a reported high-water mark older than allowed, and content unchanged for a declared number of runs (D41). |
| 3 | Volume: a measurement outside a declared range, or outside a tolerance of its own recent history. |
| 4 | Vault health: the newest dump older than allowed; an integrity verification overdue or failed; a disagreement between the archive store and the Archivum (D31). |
| 5 | Restore drill: restore the newest dump into a scratch database and record whether it loads and what it holds; compared with the counts recorded at dump time (*proposed*). |
| 6 | `mimiron observe`: one verdict table, exit codes, the verdict recorded as history, and the same verdict as markdown in the workflow's job summary where the environment offers one (*proposed*). |
| 7 | Notifiers: a GitHub issue per failing expectation, opened once and closed on recovery; a generic webhook; a heartbeat sent on every completed observation, so that an observer that stopped running is noticed elsewhere (*proposed*). |
| 8 | Docs and release-notes entry. |

Sign-off: the expectation vocabulary and its configuration layout; default thresholds (*proposed*:
none — every threshold is declared by the consumer); the names of the verdict levels
and the exit code of a warning; whether the notifier interface is public; where the restore drill may run
(*proposed*: only a throwaway local instance, never a consumer's server); the issue format and labels; the heartbeat's form (*proposed*: a request to a URL the consumer declares, sent whatever the
verdict); the simulated server the GitHub-issue notifier is tested against (D42); a verdict level for an
expectation that could not be evaluated (*proposed*: its own non-passing level, never shown as passing;
its exit code is 3, M2); the baseline of a tolerance (*proposed*: the last declared number of passing runs, a
declared minimum, median-based); a grace period per schedule; when an issue is reopened and how a pause
is declared (*proposed*: recorded and dated, like Phase 9's hold); further vault-health expectations
(*proposed*: a deletion intent without its confirmation, the age of the oldest unverified object, the age
of the Archivum's own dump, a recording gap); the restore drill's safeguards (*proposed*: a disposable
instance of the same major version reached only at a local address, a role that is no superuser, no owner
or privilege statements restored, no credential in the drill's environment, a declared largest dump and a
non-passing "not drilled" above it); how a notifier's address is kept out of the configuration and the
logs (*proposed*: the configuration names an environment variable, and a logged address is redacted), and
how two observations at once avoid opening two issues.

### Phase 6 — First adoption and release

| Commit | Content |
|---|---|
| 1 | Adoption guide: installing the package, the configuration file, the storage and database a consumer provides, the credentials and the durability a consumer should arrange (*proposed*). |
| 2 | End-to-end test: a sample consumer project archived, recorded and observed through its configuration alone; the Archivum is then dropped and recovered from the archive alone, with what is and is not recovered asserted (D32) (*proposed*). |
| 3 | Release workflow: built once from the tag, published with a short-lived identity and with provenance (*proposed*). |
| 4 | v0.1.0 release: version, release notes, this section removed; the scope rules D1–D14 with their dated notes stay in the permanent section (owner decision, 2026-11-23, D22). |

The consumer's side is a separate pull request in its own repository, under that repository's own
rules: its workflows and anything that reaches its database are ask-first items there. Candidates, in
the order of the gaps above: archive the `pg_dump` its pipeline takes instead of letting it expire;
archive each raw file when it is ingested; record its pipeline runs with their row counts; run
`mimiron observe` on a schedule.

Sign-off: where user documentation lives — hard rule 4 allows no documentation tree today (*proposed*:
the owner chooses between a documentation tree and the README files; the command reference is generated
from the CLI and checked in CI); the release workflow, the tag policy and the package index; which
bucket and which database host the Archivum and the archive use, and who pays for them; which of the
candidates above it adopts first; the read-only database role Ulduar connects with.

## v0.2 — Personal data

Goal: let a consumer archive, catalog and observe data that holds personal data — first the database
dumps and collected logs of the applications an operations platform runs — without Ulduar ever seeing a
dump's plaintext (*proposed*: nor that of any other object declared personal data), with each tenant's
copies separable where the consumer declares a tenant, every copy under a declared retention, and every
deletion recorded. An operations platform is the first such consumer, not the design target. v0.1 stays
as approved, with no personal data (D14).

Everything in this section that does not restate an owner decision (D15–D44) is *proposed*: the starting
position, to be confirmed by the owner in the review of the pull request that added this section or at a
phase's sign-off. A confirmed item loses its *proposed* mark and is recorded, dated; a confirmed scope
rule takes a D number and moves to the permanent section. A merge alone confirms none of them. No v0.2
code is built yet.

### Scope rules for personal data (P1–P9)

They restate the consumers' constraints, which are decided (D23). What a rule adds beyond them is marked
*proposed* and is confirmed by the owner at the phase sign-off that names it. D1–D13 bind this release,
D13 with its note of 2026-11-23 (D20); where the reading of another rule is open (D6 in Phase 7, D2 in
Phase 11), that phase's sign-off says so. D27–D42 bind it too, and D43–D44 as far as they are confirmed:
the incomplete-put rule (D38) and a purge (D39) are recorded deletions beside the declared retention of
P5 and P6; D44's limit for personal data is *proposed*.

- **Ciphertext only (P1).** A dump is encrypted on the database host before it leaves (in the consumers'
  plans, with one recipient key per database). Ulduar handles ciphertext only for dumps: it receives,
  stores, checksums and verifies it, and never holds, reads or is configured with a private key. The
  private keys stay on the realm's database host and in an offline escrow; they are never in the
  management realm and never available to Ulduar. *Proposed*: Hodir refuses an object of a personal-data
  class that is not declared encrypted; the `pg_dump` connector is not used on a database that holds
  personal data, because Ulduar is handed the dump's ciphertext; how collected logs are encrypted —
  where, and with which key — is the consumer's to declare (Phase 8 sign-off).
- **Integrity on ciphertext, plaintext in the realm (P2).** Hodir's checksum and verification work on
  ciphertext. A restore check that needs plaintext runs inside the consumer's realm, never in Ulduar
  (D20). The operations platform calls the application's post-restore step (for example applying an
  erasure ledger) after every path that brings back older data, an archive restore verification
  included, before the restored data is used for anything. Ulduar never applies erasure to a consumer's
  data and never needs to read plaintext to honour it. *Proposed*: the consumer reports the outcome of
  an in-realm restore check, Thorim records it and Auriaya judges its age; Auriaya's restore drill
  (restoring the newest dump into a scratch database) does not run on a personal-data class.
- **Per-realm archive, metadata-only Archivum (P3).** A realm's archived objects live in that realm's own
  backup project, under its own storage credential; the Archivum lives in the consumer's management realm
  and holds metadata only (D19). Credentials arrive from the environment at run time (D12). *Proposed*:
  the storage configuration names one bucket per realm with its writing and its retention credential
  (D35), and no configuration gives a credential reach into two realms.
- **Per-tenant separation (P4).** One tenant's archived copies are kept separable from another's (D17).
  *Proposed*: the object key layout and the catalog carry the scopes the consumer declares (for example
  realm, database and, where there is one, tenant), so that a declared tenant's copies can be
  listed, aged out and deleted without touching another's; the content address is scoped inside that
  prefix, so an identical object is never deduplicated across tenants or realms.
- **Declared retention on every copy (P5).** Retention numbers come from the consumer's manifest and
  apply to every archived copy. Deletion happens only by the declared rule and is itself recorded (D7).
  The numbers are the consumer's and its counsel's; Ulduar invents none. *Proposed*: no default — a
  personal-data class without a declared retention is refused.
- **Deleting a key is never erasure (P6).** The deletion of an encryption key is never reported as
  erasure: Ulduar reports a copy as gone only when it aged out by retention or was deleted by a declared
  rule, itself recorded. An erasure or offboarding certificate is issued by the consumer and uses the
  longest retention among backup lock, dumps and archived copies. How the legal documents classify these
  tools is with the consumer's counsel; nothing here classifies them, and Ulduar writes no certificate
  and no legal text. *Proposed*: Ulduar supplies recorded evidence for the archived copies it holds,
  those that hold several tenants' data included; the backup lock and copies held elsewhere are the
  consumer's to count.
- **Offboarding (P7).** When a consumer reports a tenant as offboarded, that tenant's archived copies age
  out by their declared retention, without touching other tenants (P4).
- **No personal data in the catalog or the run ledger (P8).** Catalog entries, run records and anything
  else Ulduar stores about a consumer carry identifiers, states, counts, sizes and checksums only — never
  names or record contents. Times of Ulduar's own events may be stored, never a time taken from a
  record's contents (D24). *Proposed*: a tenant is an opaque identifier issued by the consumer.
- **Boundaries unchanged (P9).** The boundaries of D6, D11 and D13 hold, D13 as amended by its note
  (D20). No test, workflow or development session of this repository touches a realm; tests use synthetic
  ciphertext on the local test services (D10). *Proposed*: the package fixes two roles only — the storage
  boundary (one bucket with its credentials, D35) and the unit of separation — and learns from
  configuration which of a consumer's scopes fill them; "realm" and "tenant" in this section are a
  consumer's names for them, never names in the package (D5).

### Phase 7 — Scopes and the catalog

v0.1 already carries one scope level in the schema and the object keys (D27); this phase extends it to
the scopes a consumer declares.

| Commit | Content |
|---|---|
| 1 | Configuration: the consumer's declared scopes; one storage configuration per storage boundary (for example a realm), each with its own credentials from the environment (D35). |
| 2 | Archivum schema change through the ledger: the declared scope levels beyond v0.1's one, data class and the declared encryption of an artifact. |
| 3 | Field rule: the catalog and run records of a personal-data project accept identifiers, states, counts, sizes, checksums and times of Ulduar's own events (D24) only; enforced and tested. |
| 4 | Upgrade test: an Archivum installed and filled by v0.1.0 is brought to this release through the ledger, with its records intact. |
| 5 | Docs and release-notes entry. |

Sign-off: what the catalog may store (*proposed*: the P8 list, plus the declared scopes, an opaque tenant
identifier, the data class, the encryption format and the public recipient-key identifier; no free text
on a personal-data project); whether the scope levels are fixed or declared by the consumer (*proposed*:
declared, so the package fixes no consumer's hierarchy — collected logs have no database level) and what
the package calls them; how a realm maps to a catalog project; how a data class relates to v0.1's
artifact kinds and retention classes; the per-realm storage configuration and how a credential is named
per realm; whether a realm's archive bucket is the bucket the consumer writes first or a second one, and
how D6 reads in either case; where the Archivum runs in the management realm and which roles reach it;
how an opaque tenant identifier is handled if the consumer's counsel treats it as personal data; whether
Ulduar catalogs or ignores the small integrity records an application writes to the export location a
realm offers in its backup project, for example an audit chain head (*proposed*: catalogs them by
identifier, size and the checksum the application supplies, never reading them); where the Archivum's own
dump (D32) is stored when the archive is per realm (D19); whether a project that holds personal data may
store an arrival time (D44, D24).

### Phase 8 — Ciphertext and separation

| Commit | Content |
|---|---|
| 1 | Object key layout with the declared scope prefix, filling the slot v0.1 reserved (D27) — no stored object is moved; the content address scoped inside it. |
| 2 | Required encryption: put refuses an object of a personal-data class that is not declared encrypted; Hodir never decrypts. |
| 3 | Get and verify on ciphertext: the checksum is of the stored bytes; get returns ciphertext only. |
| 4 | Docs and release-notes entry. |

Sign-off: the encryption scheme the consumer uses and whether Ulduar handles public keys — private keys
never, as P1 decides (*proposed*: no public keys either; it records only the format and the recipient-key
identifier the consumer declares); the consumer encrypts, never Hodir (D34); how Hodir recognises
ciphertext (*proposed*: the declared format plus a check of the format's header, no decryption); the
per-tenant object key layout; how a copy that holds several tenants' data is recorded (*proposed*: as
shared — it cannot be separated and ages out by its class); whether collected logs are a personal-data
class (*proposed*: yes, unless the consumer declares otherwise) and, if so, where the consumer encrypts
them and with which recipient key — P1's key per database does not apply to them; what is required of a
realm's bucket (versioning, object lock) and how a lock period or a kept version relates to the declared
retention and to a recorded deletion (*proposed*: a lock period longer than the declared retention is
refused, or reported as deletable from a date); whether the `pg_dump` connector is barred from a
database that holds personal data (P1).

### Phase 9 — Retention, deletion and erasure

Extends the declared retention, the recorded deletions and the clean-up Phase 2 already has (H12–H17, H32) to
personal data; it builds no second deletion path.

| Commit | Content |
|---|---|
| 1 | Required retention: Phase 2's rules (H12–H14) become mandatory for a personal-data class: one without a declared retention is refused, and the rule applies to every archived copy. |
| 2 | Recorded deletion: Phase 2's deletion record (H15–H17) extended with what a personal-data class needs, still without content. |
| 3 | Offboarding: a consumer's report that a tenant is offboarded, recorded as a new record; that tenant's copies age out by their declared retention; a dry-run listing of the copies and when each ages out. |
| 4 | Erasure evidence: per unit of separation (for example a tenant or a database), the copies Ulduar holds or held (those that hold several tenants' data included), their classes, the longest declared retention among them and their deletion records; a key deletion is never counted. |
| 5 | Docs and release-notes entry. |

Sign-off: the retention classes and what the deletion record gains, including whether deletions and
checks carry a run's id; how a consumer reports an offboarded tenant (*proposed*: a `mimiron` command and
a library call run by the consumer's own job); who may run a deletion under the retention credential
(D35); the layout of the erasure evidence; whether a consumer can declare a hold that suspends ageing
out, and how such a hold is recorded and shown in the erasure evidence (*proposed*: yes, as a recorded,
dated hold the consumer sets and lifts; whether a hold may delay an erasure is the consumer's counsel's
call). No retention number and no certificate text is written here: both stay with the consumer and its
counsel.

### Phase 10 — Operations runs and verdicts

| Commit | Content |
|---|---|
| 1 | Operations jobs as runs: Thorim records a job of a realm with the P8 fields only; command output is not stored (D39). |
| 2 | Reported restore verification: the outcome of a drill run inside the realm, and whether the application's post-restore step was reported complete. |
| 3 | Expectations per realm: backup age, a missed schedule, an overdue restore drill, a copy still present past its retention. |
| 4 | Verdicts for a consumer's console: v0.1's machine-readable verdict (Phase 3a) extended with the realm's expectations. |
| 5 | Docs and release-notes entry. |

Sign-off: the fields of an operations run; the contract by which a realm reports a restore verification;
the new expectations and their names (*proposed*: every threshold is declared by the consumer); how
the consumer's console reads verdicts (*proposed*: the library or the machine-readable CLI output — the
web view and HTTP API stay under Later); the notifier for a realm's failing expectation; whether
Auriaya's restore drill is switched off for a personal-data class (P2); whether a reported high-water
mark may be judged for a personal-data class (D41, D24).

### Phase 11 — Personal-data adoption and release

| Commit | Content |
|---|---|
| 1 | Adoption guide for a personal-data consumer: scopes, per-realm storage, declared retention, what the consumer encrypts and reports. |
| 2 | End-to-end test: a sample consumer with two realms and two tenants, synthetic ciphertext, archived, aged out, offboarded and observed through its configuration alone; one realm's credential cannot reach the other's bucket. |
| 3 | v0.2.0 release: version, release notes, this section removed. |

The consumer's side is a separate pull request in its own repository, under that repository's own
rules. The hand-over to Ulduar's archive is switched on per realm and is never a condition for a
realm to hold real data (D18); until then a realm's dumps stay in its own object-locked bucket.
Candidates: hand over each realm's encrypted dumps and collected logs to Hodir; record its operations
jobs with Thorim; report its in-realm restore drills; show `mimiron observe` verdicts in its console.
Running Ulduar against a realm is the consumer owner's own run (D11).

Sign-off: which realm is switched on first (*proposed*: a non-production realm); how the consumer
installs the package; the Archivum's host in the management realm; each realm's bucket and storage
credentials; which of the candidates above it adopts first; where Ulduar runs for a realm (D2 names a
consumer's GitHub Actions; an operations platform's jobs run on its own servers); that CI tests the first
personal-data consumer's Python version — the versions CI tests are set at Phase 1's sign-off.

## Later

In no planned release; each is an owner decision when its time comes.

- A read-only web view and an HTTP API over the Archivum (D2): still later, still an owner decision.
  A consumer's console is the first to show Ulduar's verdicts (D16); in v0.2 it reads them without
  either (Phase 10).
- Adoption by further consumers once their hosting exists.
- Column-level lineage; statistical anomaly detection beyond declared ranges and tolerances.
- More connectors (an HTTP API source, a second database engine); a PostgreSQL version matrix.
- A connector for a consumer's workflow logs, which expire after 30 days today.
- Schema snapshots: the consumer's table and column metadata captured with each dump, and a verdict on
  drift between two snapshots.
- Storage accounting: archive size and growth per project and class, with an expectation on growth.
- A second copy: the archive replicated to a second store, both verified.
- Tamper-evident history: a hash chain over deletion and verdict records.
- Lineage in an open interchange format, and a static lineage diagram.
- Connectors that record an orchestrator's or a transformation tool's runs with Thorim.
- Tracing and metrics in an open telemetry format.
- A documentation site.
