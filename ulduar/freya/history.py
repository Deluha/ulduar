"""Ledger-role calls on the Archivum's history: onboarding, retention rules and their application, redaction.

Input: a `Config` whose `archivum.ledger_dsn_env` names the ledger role's connection string
(`ConfigurationError` otherwise). Output: the frozen records `RetentionRule`, `RetentionResult`, `Redaction`,
`ReapplyResult` and the `Project` an onboarding returns. Each call runs in one transaction after the schema check
(`reapply_removals` one per removal).

This module is the only code path that issues `UPDATE` or `DELETE` against recorded history (hard rule 5):
a retention delete under `ulduar.maintenance` = `retention`, and a redaction under `redaction`, both
recorded by an appended record in the same transaction as the change. An artifact whose object is still
archived (`ulduar.artifact_is_archived`) never ages out, and the registrations of the artifacts that do go with
them. The triggers of step 1 and step 2 refuse every other change, including these from any other role, outside
the maintenance setting, or in another mode's operation (a mode passes only its own operation:
`DELETE:retention`, `UPDATE:redaction`).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from psycopg import Cursor, sql
from psycopg.rows import TupleRow

from ulduar import _db, _ids
from ulduar._schema import (
    ARCHIVE_REGISTRATION,
    ARTIFACT_IS_ARCHIVED,
    HISTORIES,
    REDACTABLE_FIELDS,
    REDACTION_REASONS,
    SCHEMA,
    Connection,
    RedactionHistory,
    RedactionReason,
    RetentionHistory,
    advisory_xact_lock,
    capped_keep_days,
    check_keep_days,
    lookup_project_id,
    qualified,
)
from ulduar.config import DEFAULT_SCOPE, ArchivumSettings, Config, check_name
from ulduar.errors import UlduarError, UnknownRecordError
from ulduar.freya import ledger
from ulduar.freya._records import Project
from ulduar.freya.ledger import ledger_transaction

logger = logging.getLogger(__name__)

# The transaction-scoped setting the ledger role sets so the append-only triggers let a change through.
MAINTENANCE_SETTING = "ulduar.maintenance"
RETENTION_MODE = "retention"
REDACTION_MODE = "redaction"
# The group role step 1 creates; a project's login role joins it when onboarded.
RECORDER_GROUP = "ulduar_recorder"
_ID_COLUMNS = {"artifact": "artifact_id", "dataset": "dataset_id"}
_REDACTED_PREFIX = "redacted:"

_PROJECT = qualified("project")
_SCOPE = qualified("scope")
_MEMBER = qualified("project_member")
_RULE = qualified("history_retention_rule")
_ACTION = qualified("history_retention_action")
_REDACTION = qualified("redaction")
_INSERT_PROJECT = sql.SQL(
    "INSERT INTO {} (project_id, name) VALUES (%s, %s) ON CONFLICT (name) DO NOTHING RETURNING project_id"
).format(_PROJECT)
_INSERT_SCOPE = sql.SQL("INSERT INTO {} (project_id, scope) VALUES (%s, %s) ON CONFLICT DO NOTHING").format(_SCOPE)
_INSERT_MEMBER = sql.SQL("INSERT INTO {} (role_name, project_id) VALUES (%s, %s) ON CONFLICT DO NOTHING").format(
    _MEMBER
)
_SELECT_MEMBER_PROJECT = sql.SQL(
    "SELECT p.name FROM {member} m JOIN {project} p USING (project_id) WHERE m.role_name = %s"
).format(member=_MEMBER, project=_PROJECT)
# The roles a login role can become through membership, itself first, and whether row-level security binds each.
# It exempts whoever holds the privileges of the owner of schema `ulduar` (`ulduar.is_ledger_role()`).
_SELECT_REACHABLE_ROLES = (
    "SELECT other.rolname, other.oid = r.oid, other.oid = n.nspowner, other.rolsuper, other.rolbypassrls"
    " FROM pg_catalog.pg_roles r"
    " JOIN pg_catalog.pg_roles other ON pg_catalog.pg_has_role(r.oid, other.oid, 'MEMBER')"
    " JOIN pg_catalog.pg_namespace n ON n.nspname = %s"
    " WHERE r.rolname = %s ORDER BY other.oid <> r.oid, other.rolname"
)
_INSERT_RULE = sql.SQL(
    "INSERT INTO {} (project_id, rule_id, event_at, history, keep_days) VALUES (%s, %s, %s, %s, %s)"
).format(_RULE)
# The one ordering of "the rule in force": the rule recorded last, then the latest `event_at`, then the id.
_RULE_ORDER = sql.SQL("r.recorded_at DESC, r.event_at DESC, r.rule_id DESC")
# The latest rule (by when it was recorded) of each project and history; a NULL argument stands for every one.
_LATEST_RULES = sql.SQL(
    "SELECT DISTINCT ON (r.project_id, r.history) r.project_id, p.name, r.history, r.rule_id, r.keep_days"
    " FROM {rule} r JOIN {project} p USING (project_id)"
    " WHERE r.project_id = coalesce(%s::uuid, r.project_id) AND r.history = coalesce(%s::text, r.history)"
    " ORDER BY r.project_id, r.history, {order}"
).format(rule=_RULE, project=_PROJECT, order=_RULE_ORDER)
_INSERT_ACTION = sql.SQL(
    "INSERT INTO {} (project_id, action_id, event_at, rule_id, history, cutoff, rows_removed)"
    " VALUES (%s, %s, %s, %s, %s, %s, %s)"
).format(_ACTION)
_SELECT_ACTION = sql.SQL("SELECT 1 FROM {} WHERE project_id = %s AND action_id = %s").format(_ACTION)
_SELECT_RULE = sql.SQL("SELECT 1 FROM {} WHERE project_id = %s AND rule_id = %s").format(_RULE)
# The rule in force for a project and history: the one `_LATEST_RULES` picks.
_RULE_IN_FORCE = sql.SQL(
    "SELECT r.rule_id, r.keep_days, r.event_at FROM {rule} r WHERE r.project_id = %s AND r.history = %s"
    " ORDER BY {order} LIMIT 1"
).format(rule=_RULE, order=_RULE_ORDER)
_SELECT_REDACTION = sql.SQL(
    "SELECT history, record_id, field, reason FROM {} WHERE project_id = %s AND redaction_id = %s"
).format(_REDACTION)
_INSERT_REDACTION = sql.SQL(
    "INSERT INTO {} (project_id, redaction_id, event_at, history, record_id, field, reason)"
    " VALUES (%s, %s, %s, %s, %s, %s, %s)"
).format(_REDACTION)


@dataclass(frozen=True, slots=True)
class RetentionRule:
    """A declared retention rule: *history* of *project* is kept *keep_days* days (None: for ever)."""

    rule_id: UUID
    project: str
    history: RetentionHistory
    keep_days: int | None
    event_at: datetime


@dataclass(frozen=True, slots=True)
class RetentionResult:
    """What applying the latest rule of one project and history did, or (dry run) would do."""

    project: str
    history: RetentionHistory
    rule_id: UUID
    cutoff: datetime
    rows: int
    dry_run: bool


@dataclass(frozen=True, slots=True)
class Redaction:
    """A recorded redaction of one field of one record."""

    redaction_id: UUID
    project: str
    history: RedactionHistory
    record_id: UUID
    field: str
    reason: RedactionReason
    event_at: datetime


@dataclass(frozen=True, slots=True)
class RetentionAction:
    """A recorded application of a history-retention rule: the rows of *history* older than *cutoff* were removed.

    *keep_days* and *rule_event_at* are the applied rule's (*rule_id*); *rows_removed* is how many rows went;
    *event_at* is the time inside *action_id*.
    """

    action_id: UUID
    project: str
    history: str
    rule_id: UUID
    keep_days: int | None
    rule_event_at: datetime
    cutoff: datetime
    rows_removed: int
    event_at: datetime


@dataclass(frozen=True, slots=True)
class ReapplyResult:
    """What `reapply_removals` did: removals applied, found already recorded, or skipped for want of their record."""

    applied: int
    already_present: int
    missing_targets: int


def _scalar(cursor: Cursor[TupleRow]) -> Any:
    """The first column of the one row a statement just returned."""
    row = cursor.fetchone()
    assert row is not None
    return row[0]


def _check_retention(history: str, keep_days: int | None) -> None:
    """`ValueError` unless *history* ages out and *keep_days* passes `check_keep_days`."""
    if history not in HISTORIES:
        raise ValueError(f"History {history!r} is not one of {', '.join(HISTORIES)}")
    check_keep_days(keep_days)


def _check_redaction(history: str, field: str, reason: str) -> None:
    """`ValueError` unless (*history*, *field*) may be redacted and *reason* is one of `REDACTION_REASONS`."""
    if field not in REDACTABLE_FIELDS.get(history, ()):
        raise ValueError(f"{history}.{field} cannot be redacted")
    if reason not in REDACTION_REASONS:
        raise ValueError(f"Reason {reason!r} is not one of {', '.join(REDACTION_REASONS)}")


def retention_lock_name(project_id: UUID, history: str) -> str:
    """The name of the advisory lock that keeps a rule and its application for one project and history apart."""
    return f"ulduar.retention:{project_id}:{history}"


def _lock_retention(tx: Connection, project_id: UUID, history: str) -> None:
    """Hold the retention lock of *project_id* and *history* until the transaction ends."""
    advisory_xact_lock(tx, retention_lock_name(project_id, history))


def _maintenance(tx: Connection, mode: str) -> None:
    """Allow the append-only triggers to pass a change of *mode* for the rest of this transaction only."""
    tx.execute("SELECT set_config(%s, %s, true)", (MAINTENANCE_SETTING, mode))


def _check_recorder(tx: Connection, login_role: str) -> None:
    """`UnknownRecordError` for no such role; `UlduarError` for one that project isolation would not bind."""
    rows = tx.execute(_SELECT_REACHABLE_ROLES, (SCHEMA, login_role)).fetchall()
    if not rows:
        raise UnknownRecordError(f"Login role {login_role} does not exist")
    for role, itself, owns_schema, superuser, bypasses in rows:
        if owns_schema:
            reason = f"is the owner of schema {SCHEMA} or a member of it (owner: {role})"
        elif superuser or bypasses:
            power = "is a superuser" if superuser else "has BYPASSRLS"
            reason = power if itself else f"is a member of role {role}, which {power}"
        else:
            continue
        raise UlduarError(f"Login role {login_role} cannot record: it {reason}")


def onboard_project(
    config: Config, project: str, login_role: str, *, scopes: Sequence[str] = (DEFAULT_SCOPE,)
) -> Project:
    """Onboard *project* for the database login role *login_role*, with *scopes*; repeating it changes nothing.

    Creates the project (a new UUIDv7 id) and its scopes when absent, makes the role a member of the project
    and grants it the recording group. One login role belongs to one project: a role already in another
    project raises `UlduarError`; a role that does not exist, `UnknownRecordError`. Project isolation does not
    bind a superuser, a role with BYPASSRLS or the owner of schema `ulduar`: a login role that is one of these,
    or can become one through membership, raises `UlduarError` naming it, and nothing is written.
    """
    if isinstance(scopes, str):
        raise ValueError(f"The scopes {scopes!r} must be a sequence of scope names, not a single string")
    check_name(project, "project")
    for scope in scopes:
        check_name(scope, "scope")
    if not isinstance(login_role, str) or not login_role:
        raise ValueError(f"The login role {login_role!r} must be a non-empty string")
    with ledger_transaction(config, f"Onboarding project {project}", purpose="onboarding") as tx:
        _check_recorder(tx, login_role)
        project_id = _ids.uuid7()
        row = tx.execute(_INSERT_PROJECT, (project_id, project)).fetchone()
        project_id = row[0] if row is not None else lookup_project_id(tx, project)
        for scope in scopes:
            tx.execute(_INSERT_SCOPE, (project_id, scope))
        tx.execute(_INSERT_MEMBER, (login_role, project_id))
        member_of = _scalar(tx.execute(_SELECT_MEMBER_PROJECT, (login_role,)))
        if member_of != project:
            raise UlduarError(f"Login role {login_role} already belongs to project {member_of}")
        tx.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(RECORDER_GROUP), sql.Identifier(login_role)))
    logger.info("onboarded login role to project %s", project)
    return Project(project_id, project)


def declare_history_retention(
    config: Config, project: str, history: RetentionHistory, keep_days: int | None
) -> RetentionRule:
    """Append a retention rule: *history* of *project* is kept *keep_days* days; None keeps it for ever.

    More than 36,500 days (100 years) is a `ValueError`.

    The latest rule recorded for a project and history wins. Nothing is removed until
    `apply_history_retention` runs; it and this call take the same lock per project and history, so an
    application that is running finishes first or sees the new rule before it deletes.
    """
    _check_retention(history, keep_days)
    rule_id = _ids.uuid7()
    event_at = _ids.uuid7_time(rule_id)
    what = f"Declaring {history} retention of project {project}"
    with ledger_transaction(config, what, purpose="declaring retention") as tx:
        project_id = lookup_project_id(tx, project)
        _lock_retention(tx, project_id, history)
        tx.execute(_INSERT_RULE, (project_id, rule_id, event_at, history, keep_days))
    return RetentionRule(rule_id, project, history, keep_days, event_at)


@dataclass(frozen=True, slots=True)
class _LimitedRule:
    """The latest rule of a project and history, when it keeps the history a limited time."""

    project_id: UUID
    project: str
    history: RetentionHistory
    rule_id: UUID
    keep_days: int

    def cutoff(self, now: datetime) -> datetime:
        """*now* less the days kept, capped: a stored rule may exceed the limit, and nothing recorded is that old."""
        return now - timedelta(days=capped_keep_days(self.keep_days))


def _limited_rules(tx: Connection, project_id: UUID | None = None, history: str | None = None) -> list[_LimitedRule]:
    """The latest rule of every project and history (or of the one given), without the keep-for-ever ones."""
    rows = tx.execute(_LATEST_RULES, (project_id, history)).fetchall()
    return [_LimitedRule(*row) for row in rows if row[4] is not None]


def _table(history: str) -> sql.Identifier:
    """The table of a validated *history* name."""
    if history not in HISTORIES and history not in REDACTABLE_FIELDS:
        raise ValueError(f"History {history!r} is unknown")
    return qualified(history)


def _count_older(tx: Connection, rule: _LimitedRule, cutoff: datetime) -> int:
    """The rows `_delete_older` would remove: an artifact whose object is still archived is not counted (H25)."""
    query = sql.SQL("SELECT count(*) FROM {} WHERE project_id = %s AND event_at < %s").format(_table(rule.history))
    if rule.history == "artifact":
        query = sql.SQL("{} AND NOT {}(project_id, artifact_id)").format(query, ARTIFACT_IS_ARCHIVED)
    count: int = _scalar(tx.execute(query, (rule.project_id, cutoff)))
    return count


# An artifact whose object is still archived stays, and the registrations of the artifacts that go are removed in
# the same statement, so a registration never outlives its artifact.
_DELETE_ARTIFACTS = sql.SQL(
    "WITH gone AS ("
    "DELETE FROM {artifact} WHERE project_id = %s AND event_at < %s AND NOT {archived}(project_id, artifact_id)"
    " RETURNING project_id, artifact_id), "
    "registrations AS (DELETE FROM {registration} r USING gone"
    " WHERE r.project_id = gone.project_id AND r.artifact_id = gone.artifact_id) "
    "SELECT count(*) FROM gone"
).format(artifact=qualified("artifact"), archived=ARTIFACT_IS_ARCHIVED, registration=ARCHIVE_REGISTRATION)


def _remove_rows(tx: Connection, project_id: UUID, history: str, cutoff: datetime) -> int:
    """Delete the project's rows of *history* older than *cutoff*; the one deletion every retention path shares."""
    _maintenance(tx, RETENTION_MODE)
    if history == "artifact":
        removed: int = _scalar(tx.execute(_DELETE_ARTIFACTS, (project_id, cutoff)))
        return removed
    query = sql.SQL("DELETE FROM {} WHERE project_id = %s AND event_at < %s").format(_table(history))
    return tx.execute(query, (project_id, cutoff)).rowcount


def _delete_older(tx: Connection, rule: _LimitedRule, cutoff: datetime) -> int:
    """Delete the project rows of the rule history older than *cutoff* and append the action record, atomically."""
    removed = _remove_rows(tx, rule.project_id, rule.history, cutoff)
    action_id = _ids.uuid7()
    params = (rule.project_id, action_id, _ids.uuid7_time(action_id), rule.rule_id, rule.history, cutoff, removed)
    tx.execute(_INSERT_ACTION, params)
    return removed


def _count_rule(conn: Connection, settings: ArchivumSettings, rule: _LimitedRule, now: datetime) -> RetentionResult:
    """What applying *rule* would remove, counted in a transaction of its own.

    One count per transaction keeps the lock order of every other path: a transaction that counted the
    artifacts and then the edges would hold `artifact` while it waits for `lineage_edge`, the reverse of
    the order of the partition functions and of an edge recorder.
    """
    cutoff = rule.cutoff(now)
    with _db.translated_transaction(conn, settings, f"Counting {rule.history} of project {rule.project}") as tx:
        rows = _count_older(tx, rule, cutoff)
    return RetentionResult(rule.project, rule.history, rule.rule_id, cutoff, rows, True)


def _apply_rule(
    conn: Connection, settings: ArchivumSettings, rule: _LimitedRule, now: datetime
) -> RetentionResult | None:
    """Apply *rule* in one transaction, after re-reading the latest rule under the retention lock.

    A rule declared since *rule* was read that keeps for ever stops the application (None); one that keeps
    longer replaces *rule*; a shorter one never deletes more than *rule* showed. The result names what was applied.
    """
    what = f"Applying {rule.history} retention of project {rule.project}"
    with _db.translated_transaction(conn, settings, what) as tx:
        _lock_retention(tx, rule.project_id, rule.history)
        latest = _limited_rules(tx, rule.project_id, rule.history)
        if not latest:
            logger.info("%s retention of project %s now keeps for ever — nothing removed", rule.history, rule.project)
            return None
        if latest[0].keep_days > rule.keep_days:
            rule = latest[0]
        cutoff = rule.cutoff(now)
        removed = _delete_older(tx, rule, cutoff)
    logger.info("removed %d %s rows older than %s from project %s", removed, rule.history, cutoff, rule.project)
    return RetentionResult(rule.project, rule.history, rule.rule_id, cutoff, removed, False)


def _drop_emptied(conn: Connection, settings: ArchivumSettings, results: Sequence[RetentionResult]) -> None:
    """Drop the empty monthly partitions that ended before the earliest cutoff of *results*."""
    drop = sql.SQL("SELECT {}(%s)").format(qualified("drop_empty_partitions"))
    with _db.translated_transaction(conn, settings, "Dropping the emptied partitions") as tx:
        tx.execute(drop, (min(r.cutoff for r in results),))


def _incomplete(error: UlduarError, summary: str, done: str, results: Sequence[RetentionResult]) -> UlduarError:
    """An error of *error*'s class saying *summary* and what was *done* (applied or counted), so no result is lost."""
    listed = ", ".join(f"project {r.project} {r.history} {r.rows} row(s)" for r in results) or "nothing"
    return type(error)(f"{summary}; {done}: {listed}")


def _failure(
    rules: Sequence[_LimitedRule],
    failures: Sequence[tuple[_LimitedRule, UlduarError]],
    stopped: tuple[UlduarError, int] | None,
    drop_error: UlduarError | None,
    unswept: bool,
    dry_run: bool,
) -> tuple[UlduarError, str] | None:
    """The error a run ends with and what to say of it; None when nothing failed and no rule was left untried.

    *stopped* is the reconnect error and the number of rules not tried; *unswept*, that the partition drop was
    skipped: rules were left untried, or no connection could be opened for it.
    """
    run = "Retention dry run" if dry_run else "Retention"
    if failures:
        rule, error = failures[0]
        summary = (
            f"{run} failed for {len(failures)} of {len(rules)} histories, "
            f"first {rule.history} of project {rule.project} — {error}"
        )
        if stopped:
            summary += f"; the connection was lost, {stopped[1]} not tried"
    elif stopped:
        error, untried = stopped
        summary = f"{run} stopped: {error}; the connection was lost, {untried} of {len(rules)} histories not tried"
    elif drop_error:
        error, summary = drop_error, str(drop_error)
    else:
        return None
    if unswept:
        summary += "; the emptied partitions were not dropped"
    if drop_error and drop_error is not error:
        summary += f"; {drop_error}"
    return error, summary


@contextmanager
def _ledger_connections(config: Config, purpose: str) -> Iterator[Callable[[], Connection]]:
    """Yield a function handing out the ledger connection, a new one once the last is closed; close each on exit."""
    opened: Connection | None = None

    def live() -> Connection:
        nonlocal opened
        if opened is None or opened.closed:
            opened = ledger.open_ledger_connection(config, purpose)
        return opened

    try:
        yield live
    finally:
        if opened is not None:
            opened.close()


def _run_rules(
    live: Callable[[], Connection],
    settings: ArchivumSettings,
    rules: Sequence[_LimitedRule],
    now: datetime,
    *,
    dry_run: bool,
) -> list[RetentionResult]:
    """Count or apply every rule; a failure is raised only after the others had their turn.

    A real run then drops the emptied partitions. A closed connection is replaced for the rules that follow (the
    failed one is not tried again); when no new one can be opened the run ends, without the drop. The error raised
    has the class of the first failure, or of the reconnect's when no rule failed.
    """
    run = _count_rule if dry_run else _apply_rule
    results: list[RetentionResult] = []
    failures: list[tuple[_LimitedRule, UlduarError]] = []
    stopped: tuple[UlduarError, int] | None = None
    for position, rule in enumerate(rules):
        try:
            conn = live()
        except UlduarError as e:
            logger.error("%s", e)
            stopped = e, len(rules) - position
            break
        try:
            result = run(conn, settings, rule, now)
        except UlduarError as e:
            logger.error("%s retention of project %s failed: %s", rule.history, rule.project, e)
            failures.append((rule, e))
        else:
            if result is not None:
                results.append(result)
    drop_error: UlduarError | None = None
    unswept = bool(results) and not dry_run  # until there is a connection to drop on
    if unswept and not stopped:
        try:
            conn = live()
            unswept = False
            _drop_emptied(conn, settings, results)
        except UlduarError as e:
            logger.error("%s", e)
            drop_error = e
    failure = _failure(rules, failures, stopped, drop_error, unswept, dry_run)
    if failure is not None:
        error, summary = failure
        raise _incomplete(error, summary, "counted" if dry_run else "applied", results) from error
    if not results and not dry_run:
        logger.info("no retention rule keeps a history for a limited time — nothing to apply")
    return results


def apply_history_retention(config: Config, *, dry_run: bool = True) -> list[RetentionResult]:
    """Apply the latest retention rule of every project and history that keeps a limited time.

    The cutoff is the database's time, read once per run with the rules, minus `keep_days`; rows whose `event_at`
    is older go. By default nothing changes and `rows` counts what would go. Otherwise each project and history is
    one transaction that, under the retention lock, re-reads the latest rule (one declared meanwhile that
    keeps for ever, or longer, wins), deletes the rows and appends a `history_retention_action`; the results
    list what was applied. Afterwards the emptied monthly partitions that ended before the earliest cutoff
    are dropped. Without a rule, or with `keep_days` None, nothing happens.

    A rule that fails does not stop the others, in a dry run either: when the server closed the connection (a
    transaction over the call budget), a new one is opened, and only if that fails are the rest left untried. After
    them a `UlduarError` of the first failure's class is raised, saying how many histories failed, how many were not
    tried and what was applied (in a dry run: what was counted); a failed partition drop is raised the same way.
    Rules left untried with none failed raise an error of the reconnect error's class. A real run that leaves rules
    untried, or cannot reconnect for the drop, drops no partition, and says so when it had removed rows.
    """
    settings = config.archivum
    with _ledger_connections(config, "applying retention") as live:
        with _db.translated_transaction(live(), settings, "Reading the retention rules") as tx:
            ledger.check_schema(tx, ledger.load_steps())
            rules = _limited_rules(tx)
            now = _db.database_now(tx).astimezone(UTC)
        return _run_rules(live, settings, rules, now, dry_run=dry_run)


def _apply_redaction(tx: Connection, project_id: UUID, redaction: Redaction) -> bool:
    """Make the change *redaction* describes and append its record; False (nothing recorded) if the record is absent."""
    _maintenance(tx, REDACTION_MODE)
    value = None if redaction.history == "artifact" else f"{_REDACTED_PREFIX}{redaction.redaction_id}"
    update = sql.SQL("UPDATE {table} SET {field} = %s WHERE project_id = %s AND {id} = %s").format(
        table=_table(redaction.history),
        field=sql.Identifier(redaction.field),
        id=sql.Identifier(_ID_COLUMNS[redaction.history]),
    )
    if tx.execute(update, (value, project_id, redaction.record_id)).rowcount != 1:
        return False
    tx.execute(
        _INSERT_REDACTION,
        (
            project_id,
            redaction.redaction_id,
            redaction.event_at,
            redaction.history,
            redaction.record_id,
            redaction.field,
            redaction.reason,
        ),
    )
    return True


def _is_recorded(tx: Connection, project_id: UUID, redaction: Redaction) -> bool:
    """True when a redaction is recorded under the id of *redaction*; `UlduarError` when it has other content."""
    row = tx.execute(_SELECT_REDACTION, (project_id, redaction.redaction_id)).fetchone()
    if row is None:
        return False
    if tuple(row) != (redaction.history, redaction.record_id, redaction.field, redaction.reason):
        raise UlduarError(f"Redaction {redaction.redaction_id} is already recorded with different content")
    return True


def redact(
    config: Config,
    project: str,
    history: RedactionHistory,
    record_id: UUID,
    field: str,
    reason: RedactionReason,
    *,
    redaction_id: UUID | None = None,
) -> Redaction:
    """Redact one field of one record and record the redaction; the record itself stays.

    Allowed: `artifact.origin` (becomes NULL), `dataset.name` and `dataset.namespace` (become
    `redacted:<redaction id>`); anything else is a `ValueError`. `UnknownRecordError` when the project has no
    such record. The change and the appended `redaction` record commit together. *redaction_id* (a UUIDv7;
    `record_id` is the redacted record's) makes the call idempotent and is what a rebuild re-applies a
    redaction under: one already recorded under it with the same content is returned as stored, with other
    content it raises `UlduarError`; the redaction's `event_at` is the time of its id.
    """
    _check_redaction(history, field, reason)
    redaction_id = _ids.uuid7() if redaction_id is None else redaction_id
    redaction = Redaction(
        redaction_id, project, history, record_id, field, reason, _ids.uuid7_time(redaction_id)
    )  # ValueError naming the id when it is not a version 7 UUID
    with ledger_transaction(config, f"Redacting {history} {record_id}", purpose="redaction") as tx:
        project_id = lookup_project_id(tx, project)
        if _is_recorded(tx, project_id, redaction):
            return redaction
        if not _apply_redaction(tx, project_id, redaction):
            raise UnknownRecordError(f"The {history} {record_id} is not recorded in project {project}")
    logger.info("redacted %s.%s of project %s", history, field, project)
    return redaction


def _reapply_redaction(tx: Connection, project_id: UUID, redaction: Redaction) -> str:
    if _is_recorded(tx, project_id, redaction):
        return "already_present"
    return "applied" if _apply_redaction(tx, project_id, redaction) else "missing_target"


def _restore_rule(tx: Connection, project_id: UUID, action: RetentionAction) -> None:
    """Insert the rule *action* applied, then append the rule record in force from now on.

    The database stamps the restored rule's `recorded_at` with its own now, so on its own it would be in force and
    deleted under although nobody declared it. The appended record (a correction by a new record, never an edit)
    repeats the `keep_days` (at most the limit, which an older rule may exceed) of a rule in force whose `event_at` is
    later than the restored one's, and otherwise (equal times included) keeps for ever until the history is declared
    again. A repeating record's id, and so its `event_at`, carries the time of the rule it repeats: later restores
    compare with that declaration, not with the time of the repeat, so the order of the restores does not matter. A
    record that repeats none has time now.
    """
    in_force = tx.execute(_RULE_IN_FORCE, (project_id, action.history)).fetchone()
    tx.execute(_INSERT_RULE, (project_id, action.rule_id, action.rule_event_at, action.history, action.keep_days))
    keep_days, declared_ms = None, None
    if in_force is not None and in_force[2] > action.rule_event_at:
        keep_days = capped_keep_days(in_force[1])
        declared_ms = _ids.unix_ms(in_force[2])
    rule_id = _ids.uuid7(declared_ms)
    tx.execute(_INSERT_RULE, (project_id, rule_id, _ids.uuid7_time(rule_id), action.history, keep_days))
    if keep_days is None:
        message = "restored retention rule %s: %s keeps for ever until declared again"
        logger.info(message, action.rule_id, action.history)
    else:
        logger.info(
            "restored retention rule %s of %s is older than the rule in force: its keep_days was declared again",
            action.rule_id,
            action.history,
        )


def _reapply_action(tx: Connection, project_id: UUID, action: RetentionAction) -> str:
    """Remove the rows *action* removed (its rule restored first when the Archivum lacks it) and record it as it was."""
    _lock_retention(tx, project_id, action.history)
    if tx.execute(_SELECT_ACTION, (project_id, action.action_id)).fetchone() is not None:
        return "already_present"
    if tx.execute(_SELECT_RULE, (project_id, action.rule_id)).fetchone() is None:
        _restore_rule(tx, project_id, action)
    _remove_rows(tx, project_id, action.history, action.cutoff)
    params = (
        project_id,
        action.action_id,
        action.event_at,
        action.rule_id,
        action.history,
        action.cutoff,
        action.rows_removed,
    )
    tx.execute(_INSERT_ACTION, params)
    return "applied"


def _check_removal(removal: Redaction | RetentionAction) -> None:
    """`ValueError` unless *removal* passes the checks `redact` and `declare_history_retention` make, ids included."""
    if isinstance(removal, Redaction):
        _check_redaction(removal.history, removal.field, removal.reason)
        _ids.uuid7_time(removal.redaction_id)  # ValueError naming the id when it is not a version 7 UUID
    elif isinstance(removal, RetentionAction):
        _check_retention(removal.history, removal.keep_days)
        _ids.uuid7_time(removal.action_id)
        _ids.uuid7_time(removal.rule_id)
    else:
        raise ValueError(f"{removal!r} is neither a Redaction nor a RetentionAction")


def reapply_removals(config: Config, removals: Sequence[Redaction | RetentionAction]) -> ReapplyResult:
    """Apply the redactions and history-retention actions of a rebuild that the Archivum lacks, under their ids.

    Every removal is checked first, as `redact` and `declare_history_retention` check theirs (a redaction's history,
    field, reason and id; an action's history, `keep_days`, id and rule id): a bad one raises `ValueError` before
    any SQL, so nothing is applied. Then one transaction (one connection, closed after) per removal, as the ledger
    role. A redaction already recorded under its id is `already_present`; one whose redacted record the Archivum
    does not hold is `missing_targets` and records nothing; otherwise it is made as `redact` makes it. An action
    already recorded under its id is `already_present`; otherwise the rows of its history older than its cutoff are
    deleted exactly as `apply_history_retention` deletes them (an artifact whose object is archived stays), and the
    action is recorded with its original id and values. Its rule is restored when the Archivum lacks it, never as a
    rule to delete under: unless a later one is in force, the history keeps for ever until declared again.
    `UnknownRecordError` for a removal whose project is not onboarded; `ValueError` for anything but a `Redaction`
    or a `RetentionAction`. Applying again changes nothing.
    """
    for removal in removals:
        _check_removal(removal)
    steps = ledger.load_steps()
    counts = {"applied": 0, "already_present": 0, "missing_target": 0}
    for removal in removals:
        removal_id = removal.redaction_id if isinstance(removal, Redaction) else removal.action_id
        what = f"Re-applying removal {removal_id}"
        with ledger.transaction_with_steps(config, what, "re-applying removals", steps) as tx:
            project_id = lookup_project_id(tx, removal.project)
            if isinstance(removal, Redaction):
                counts[_reapply_redaction(tx, project_id, removal)] += 1
            else:
                counts[_reapply_action(tx, project_id, removal)] += 1
    logger.info("re-applied removals: %s", ", ".join(f"{n} {name}" for name, n in counts.items()))
    return ReapplyResult(counts["applied"], counts["already_present"], counts["missing_target"])
