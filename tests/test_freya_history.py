"""ulduar.freya.history: onboarding, retention rules and their application, redaction — all as the ledger role."""

from __future__ import annotations

import dataclasses
import itertools
import logging
import os
import re
import threading
import time
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

from tests.conftest import (
    CHECKSUM,
    Archivum,
    count,
    failure,
    lineage_lock_name,
    ms_ago,
    old_artifacts,
    onboarded,
    partition_exists,
    record_rule_over_the_limit,
    recorder_of,
    wait_until_blocked,
)
from ulduar import _db, _ids
from ulduar._schema import HISTORIES, KEEP_DAYS_MAX
from ulduar.config import Config
from ulduar.errors import (
    ArchivumUnavailable,
    ConfigurationError,
    SchemaVersionError,
    UlduarError,
    UnknownRecordError,
)
from ulduar.freya import (
    Project,
    ReapplyResult,
    Redaction,
    RetentionAction,
    RetentionResult,
    apply_history_retention,
    declare_history_retention,
    install,
    ledger_transaction,
    onboard_project,
    open_catalog,
    reapply_removals,
    redact,
)
from ulduar.freya.history import (
    MAINTENANCE_SETTING,
    _ledger_connections,
    _limited_rules,
    _run_rules,
    retention_lock_name,
)

OLD_DAYS = 200
OLDER_DAYS = 300


def without_ledger(config: Config) -> Config:
    return dataclasses.replace(config, archivum=dataclasses.replace(config.archivum, ledger_dsn_env=None))


def old_edge(archivum: Archivum, project: str, child: uuid.UUID, parent: uuid.UUID, days: int) -> None:
    """An old lineage edge, written by superuser: the retention test needs history of an age the library never makes."""
    edge_id = _ids.uuid7(ms_ago(days))
    with archivum.superuser() as su:
        su.execute("SELECT ulduar.ensure_partitions(%s, 0)", (_ids.uuid7_time(edge_id),))
        su.execute(
            "INSERT INTO ulduar.lineage_edge (project_id, edge_id, event_at, child_kind, child_id, parent_kind,"
            " parent_id) SELECT project_id, %s, %s, 'artifact', %s, 'artifact', %s FROM ulduar.project WHERE name = %s",
            (edge_id, _ids.uuid7_time(edge_id), child, parent, project),
        )


# --- onboarding ---


def test_onboarding_creates_the_project_its_scopes_and_the_membership(archivum: Archivum, tmp_path: Path) -> None:
    config = archivum.config(tmp_path, project="alpha")
    install(config)
    role = archivum.recorders[-1].role
    project = onboard_project(config, "alpha", role, scopes=("default", "staging"))
    assert isinstance(project, Project)
    assert (project.name, project.project_id.version) == ("alpha", 7)
    assert count(archivum, "SELECT count(*) FROM ulduar.scope WHERE project_id = %s", project.project_id) == 2
    assert count(archivum, "SELECT count(*) FROM ulduar.project_member WHERE role_name = %s", role) == 1
    assert (
        count(
            archivum,
            "SELECT count(*) FROM pg_auth_members WHERE roleid = 'ulduar_recorder'::regrole AND member = %s::regrole",
            role,
        )
        == 1
    )
    with open_catalog(config) as catalog:
        assert catalog.project == project


def test_onboarding_twice_changes_nothing(archivum: Archivum, tmp_path: Path) -> None:
    config = archivum.config(tmp_path)
    install(config)
    role = archivum.recorders[-1].role
    first = onboard_project(config, "alpha", role)
    assert onboard_project(config, "alpha", role) == first
    again = onboard_project(config, "alpha", role, scopes=("default", "extra"))
    assert again == first
    assert count(archivum, "SELECT count(*) FROM ulduar.project") == 1
    assert count(archivum, "SELECT count(*) FROM ulduar.scope") == 2
    assert count(archivum, "SELECT count(*) FROM ulduar.project_member") == 1


def test_a_second_role_joins_the_same_project(archivum: Archivum, tmp_path: Path) -> None:
    config = archivum.config(tmp_path)
    install(config)
    first = onboard_project(config, "alpha", archivum.recorders[-1].role)
    second = onboard_project(config, "alpha", archivum.new_recorder().role)
    assert second == first
    assert count(archivum, "SELECT count(*) FROM ulduar.project_member") == 2


def test_a_role_of_another_project_is_refused_and_nothing_is_kept(archivum: Archivum, tmp_path: Path) -> None:
    config = archivum.config(tmp_path)
    install(config)
    role = archivum.recorders[-1].role
    onboard_project(config, "alpha", role)
    with pytest.raises(UlduarError, match=f"{role} already belongs to project alpha"):
        onboard_project(config, "beta", role, scopes=("default", "more"))
    assert count(archivum, "SELECT count(*) FROM ulduar.project WHERE name = 'beta'") == 0
    assert count(archivum, "SELECT count(*) FROM ulduar.scope") == 1


def test_scopes_given_as_one_string_is_refused_before_any_sql(archivum: Archivum, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="'raw'.*not a single string"):
        onboard_project(archivum.config(tmp_path), "alpha", "any_role", scopes="raw")


def test_an_unknown_login_role_is_refused(archivum: Archivum, tmp_path: Path) -> None:
    config = archivum.config(tmp_path)
    install(config)
    with pytest.raises(UnknownRecordError, match="Login role ulduar_no_such_role does not exist"):
        onboard_project(config, "alpha", "ulduar_no_such_role")
    assert count(archivum, "SELECT count(*) FROM ulduar.project") == 0


@pytest.mark.parametrize(
    ("project", "role", "scopes", "message"),
    [
        ("Alpha", "r", ("default",), "project 'Alpha'"),
        ("", "r", ("default",), "project ''"),
        ("alpha", "r", ("default", "Bad Scope"), "scope 'Bad Scope'"),
        ("alpha", "", ("default",), "login role ''"),
    ],
)
def test_onboarding_validates_names_before_any_sql(
    archivum: Archivum, tmp_path: Path, project: str, role: str, scopes: tuple[str, ...], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        onboard_project(archivum.config(tmp_path), project, role, scopes=scopes)


def test_a_role_name_that_needs_quoting_is_granted_safely(archivum: Archivum, tmp_path: Path) -> None:
    config = archivum.config(tmp_path)
    install(config)
    quoted = 'ulduar_test_"quote'
    with archivum.superuser() as su:
        su.execute('CREATE ROLE "ulduar_test_""quote" LOGIN')
    try:
        onboard_project(config, "alpha", quoted)
        assert count(archivum, "SELECT count(*) FROM ulduar.project_member WHERE role_name = %s", quoted) == 1
    finally:
        with archivum.superuser() as su:
            su.execute('DROP ROLE "ulduar_test_""quote"')


@pytest.mark.parametrize(
    ("grant", "reason"),
    [
        ("", "it is the owner of schema ulduar or a member of it"),
        ("GRANT {ledger} TO {role}", "it is the owner of schema ulduar or a member of it"),
        ("ALTER ROLE {role} BYPASSRLS", "it has BYPASSRLS"),
        ("ALTER ROLE {role} SUPERUSER", "it is a superuser"),
    ],
    ids=["ledger role", "member of the ledger role", "bypassrls", "superuser"],
)
def test_a_role_that_project_isolation_does_not_bind_is_refused_as_a_recorder(
    archivum: Archivum, tmp_path: Path, grant: str, reason: str
) -> None:
    config = archivum.config(tmp_path, project="alpha")
    install(config)
    role = archivum.recorders[-1].role if grant else archivum.ledger_role
    if grant:
        names = {"ledger": sql.Identifier(archivum.ledger_role), "role": sql.Identifier(role)}
        with archivum.superuser() as su:
            su.execute(sql.SQL(grant).format(**names))
    with pytest.raises(UlduarError, match=f"Login role {role} cannot record: {reason}") as caught:
        onboard_project(config, "alpha", role)
    assert type(caught.value) is UlduarError
    assert count(archivum, "SELECT count(*) FROM ulduar.project") == 0
    assert count(archivum, "SELECT count(*) FROM ulduar.project_member") == 0


def test_a_member_of_the_schema_owner_is_refused_whichever_login_runs_the_ledger_calls(
    archivum: Archivum, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = archivum.config(tmp_path, project="alpha")
    install(config)
    role = archivum.recorders[-1].role
    operator = archivum.new_recorder()  # becomes the ledger login; dropped with the other roles
    owner = sql.Identifier(archivum.ledger_role)
    with archivum.superuser() as su:
        for member in (operator.role, role):
            su.execute(sql.SQL("GRANT {} TO {}").format(owner, sql.Identifier(member)))
    monkeypatch.setenv(archivum.ledger_env, os.environ[operator.env])
    reason = "it is the owner of schema ulduar or a member of it"
    with pytest.raises(UlduarError, match=f"Login role {role} cannot record: {reason}"):
        onboard_project(config, "alpha", role)
    assert count(archivum, "SELECT count(*) FROM ulduar.project") == 0
    onboard_project(config, "alpha", archivum.new_recorder().role)  # the same login onboards an ordinary recorder


@pytest.mark.parametrize(
    ("steps", "power", "reason"),
    [(1, "BYPASSRLS", "has BYPASSRLS"), (2, "SUPERUSER", "is a superuser")],
    ids=["bypassrls", "superuser, indirectly"],
)
def test_a_role_that_can_become_one_that_isolation_does_not_bind_is_refused_as_a_recorder(
    archivum: Archivum, tmp_path: Path, steps: int, power: str, reason: str
) -> None:
    config = archivum.config(tmp_path, project="alpha")
    install(config)
    role = archivum.recorders[-1].role
    chain = [role, *(archivum.new_recorder().role for _ in range(steps))]  # each a member of the next
    with archivum.superuser() as su:
        for member, group in pairwise(chain):
            su.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(group), sql.Identifier(member)))
        su.execute(sql.SQL("ALTER ROLE {} {}").format(sql.Identifier(chain[-1]), sql.SQL(power)))
    refusal = f"Login role {role} cannot record: it is a member of role {chain[-1]}, which {reason}"
    with pytest.raises(UlduarError, match=refusal):
        onboard_project(config, "alpha", role)
    assert count(archivum, "SELECT count(*) FROM ulduar.project") == 0


# --- declaring and applying retention ---


def test_declaring_validates_its_arguments_and_the_project(archivum: Archivum, tmp_path: Path) -> None:
    config = onboarded(archivum, tmp_path)
    for keep_days in (0, -1, True, 1.5):
        with pytest.raises(ValueError, match="keep_days"):
            declare_history_retention(config, "alpha", "artifact", keep_days)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="over the limit of 36500 days"):
        declare_history_retention(config, "alpha", "artifact", KEEP_DAYS_MAX + 1)
    assert declare_history_retention(config, "alpha", "artifact", KEEP_DAYS_MAX).keep_days == 36_500
    with pytest.raises(ValueError, match="'dataset'"):
        declare_history_retention(config, "alpha", "dataset", 30)  # type: ignore[arg-type]
    with pytest.raises(UnknownRecordError, match="Project nowhere"):
        declare_history_retention(config, "nowhere", "artifact", 30)
    rule = declare_history_retention(config, "alpha", "lineage_edge", None)
    assert (rule.project, rule.history, rule.keep_days) == ("alpha", "lineage_edge", None)
    assert rule.event_at == _ids.uuid7_time(rule.rule_id)


def test_a_dry_run_counts_the_rows_a_rule_would_remove_and_removes_nothing(archivum: Archivum, tmp_path: Path) -> None:
    config = onboarded(archivum, tmp_path)
    old_artifacts(config, OLD_DAYS, OLDER_DAYS, 1)
    rule = declare_history_retention(config, "alpha", "artifact", 30)
    before = database_time(archivum)
    [result] = apply_history_retention(config)
    [again] = apply_history_retention(config, dry_run=True)
    after = database_time(archivum)
    assert result == RetentionResult("alpha", "artifact", rule.rule_id, result.cutoff, 2, True)
    assert again == dataclasses.replace(result, cutoff=again.cutoff)
    assert before - timedelta(days=30) <= result.cutoff <= again.cutoff <= after - timedelta(days=30)
    assert count(archivum, "SELECT count(*) FROM ulduar.artifact") == 3
    assert count(archivum, "SELECT count(*) FROM ulduar.history_retention_action") == 0


def test_applying_removes_only_the_old_rows_of_the_projects_with_a_rule(archivum: Archivum, tmp_path: Path) -> None:
    alpha, beta = onboarded(archivum, tmp_path, "alpha"), onboarded(archivum, tmp_path, "beta")
    [alpha_older, alpha_old, alpha_new] = old_artifacts(alpha, OLDER_DAYS, OLD_DAYS, 1)
    [beta_older] = old_artifacts(beta, OLDER_DAYS)
    rule = declare_history_retention(alpha, "alpha", "artifact", 30)
    before = database_time(archivum)
    [result] = apply_history_retention(alpha, dry_run=False)
    assert before <= result.cutoff + timedelta(days=30) <= database_time(archivum)
    assert result == RetentionResult("alpha", "artifact", rule.rule_id, result.cutoff, 2, False)
    with open_catalog(alpha) as catalog:
        assert [a.artifact_id for a in catalog.find_artifacts()] == [alpha_new]
    with open_catalog(beta) as catalog:
        assert [a.artifact_id for a in catalog.find_artifacts()] == [beta_older]
    with archivum.superuser() as su:
        action = su.execute(
            "SELECT a.rule_id, a.history, a.cutoff, a.rows_removed, p.name,"
            " a.event_at = uuid_extract_timestamp(a.action_id)"
            " FROM ulduar.history_retention_action a JOIN ulduar.project p USING (project_id)"
        ).fetchall()
    assert action == [(rule.rule_id, "artifact", result.cutoff, 2, "alpha", True)]
    assert (
        count(archivum, "SELECT count(*) FROM ulduar.artifact WHERE artifact_id = ANY(%s)", [alpha_older, alpha_old])
        == 0
    )


def test_applying_drops_the_partitions_it_emptied_and_keeps_the_others(archivum: Archivum, tmp_path: Path) -> None:
    alpha, beta = onboarded(archivum, tmp_path, "alpha"), onboarded(archivum, tmp_path, "beta")
    old_artifacts(alpha, OLDER_DAYS, OLD_DAYS)
    old_artifacts(beta, OLDER_DAYS)
    assert partition_exists(archivum, "artifact", ms_ago(OLD_DAYS)) and partition_exists(
        archivum, "artifact", ms_ago(OLDER_DAYS)
    )
    declare_history_retention(alpha, "alpha", "artifact", 30)
    apply_history_retention(alpha, dry_run=False)
    assert not partition_exists(archivum, "artifact", ms_ago(OLD_DAYS))
    assert partition_exists(archivum, "artifact", ms_ago(OLDER_DAYS))  # beta still has a row in it
    assert partition_exists(archivum, "artifact", ms_ago(0))


def test_applying_a_lineage_edge_rule_removes_old_edges_by_their_own_age(archivum: Archivum, tmp_path: Path) -> None:
    config = onboarded(archivum, tmp_path)
    [a, b] = old_artifacts(config, 1, 2)
    old_edge(archivum, "alpha", a, b, OLD_DAYS)
    declare_history_retention(config, "alpha", "lineage_edge", 30)
    [result] = apply_history_retention(config, dry_run=False)
    assert (result.history, result.rows) == ("lineage_edge", 1)
    assert count(archivum, "SELECT count(*) FROM ulduar.lineage_edge") == 0
    assert count(archivum, "SELECT count(*) FROM ulduar.artifact") == 2
    assert not partition_exists(archivum, "lineage_edge", ms_ago(OLD_DAYS))


def test_without_a_rule_nothing_is_removed(
    archivum: Archivum, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    config = onboarded(archivum, tmp_path)
    old_artifacts(config, OLD_DAYS)
    caplog.set_level(logging.INFO, logger="ulduar.freya.history")
    assert apply_history_retention(config) == []
    assert apply_history_retention(config, dry_run=False) == []
    assert count(archivum, "SELECT count(*) FROM ulduar.artifact") == 1
    assert sum("nothing to apply" in r.getMessage() for r in caplog.records) == 1


def test_the_latest_rule_wins_and_keep_for_ever_stops_retention(archivum: Archivum, tmp_path: Path) -> None:
    config = onboarded(archivum, tmp_path)
    old_artifacts(config, OLD_DAYS, 1)
    declare_history_retention(config, "alpha", "artifact", 30)
    long_rule = declare_history_retention(config, "alpha", "artifact", 1000)
    [result] = apply_history_retention(config)
    assert (result.rule_id, result.rows) == (long_rule.rule_id, 0)
    declare_history_retention(config, "alpha", "artifact", 10)
    assert [r.rows for r in apply_history_retention(config)] == [1]
    declare_history_retention(config, "alpha", "artifact", None)
    assert apply_history_retention(config, dry_run=False) == []
    assert count(archivum, "SELECT count(*) FROM ulduar.artifact") == 2


def project_id_of(archivum: Archivum, project: str) -> uuid.UUID:
    with archivum.superuser() as su:
        row = su.execute("SELECT project_id FROM ulduar.project WHERE name = %s", (project,)).fetchone()
    assert row is not None
    return row[0]


def artifacts_of(archivum: Archivum, project: str) -> int:
    query = "SELECT count(*) FROM ulduar.artifact WHERE project_id = %s"
    return count(archivum, query, project_id_of(archivum, project))


def database_time(archivum: Archivum) -> datetime:
    with archivum.superuser() as su:
        row = su.execute("SELECT now()").fetchone()
    assert row is not None
    return row[0]


def projects_with_old_artifacts(archivum: Archivum, tmp_path: Path, *days: int, lock_timeout_s: int) -> list[Config]:
    """One project per entry of *days* (alpha, beta, ...), each with an artifact that old and a 30 day rule.

    The rules are applied in the order of the project ids, which is the order the projects are onboarded in.
    """
    configs = []
    for project, age in zip(("alpha", "beta", "gamma"), days, strict=False):
        config = onboarded(archivum, tmp_path, project, lock_timeout_s=lock_timeout_s)
        old_artifacts(config, age)
        declare_history_retention(config, project, "artifact", 30)
        configs.append(config)
    return configs


def test_a_rule_that_fails_does_not_stop_the_others_and_the_error_says_what_was_applied(
    archivum: Archivum, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    alpha, _ = projects_with_old_artifacts(archivum, tmp_path, OLD_DAYS, OLDER_DAYS, lock_timeout_s=1)
    caplog.set_level(logging.INFO, logger="ulduar.freya.history")
    lock = retention_lock_name(project_id_of(archivum, "alpha"), "artifact")
    with archivum.superuser() as holder, holder.transaction():
        holder.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (lock,))
        with pytest.raises(ArchivumUnavailable) as caught:
            apply_history_retention(alpha, dry_run=False)
    message = str(caught.value)
    assert message.startswith("Retention failed for 1 of 2 histories, first artifact of project alpha — ")
    assert message.endswith("; applied: project beta artifact 1 row(s)")
    assert type(caught.value.__cause__) is ArchivumUnavailable
    assert (artifacts_of(archivum, "alpha"), artifacts_of(archivum, "beta")) == (1, 0)
    assert not partition_exists(archivum, "artifact", ms_ago(OLDER_DAYS))  # emptied by what was applied
    errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1 and errors[0].startswith("artifact retention of project alpha failed: ")


def test_a_failed_partition_drop_still_says_what_was_applied(archivum: Archivum, tmp_path: Path) -> None:
    [alpha] = projects_with_old_artifacts(archivum, tmp_path, OLD_DAYS, lock_timeout_s=1)
    with archivum.superuser() as holder, holder.transaction():
        holder.execute("LOCK TABLE ulduar.artifact IN ACCESS SHARE MODE")  # the delete passes, the drop does not
        with pytest.raises(ArchivumUnavailable) as caught:
            apply_history_retention(alpha, dry_run=False)
    message = str(caught.value)
    assert message.startswith("Dropping the emptied partitions failed: ")
    assert message.endswith("; applied: project alpha artifact 1 row(s)")
    assert artifacts_of(archivum, "alpha") == 0


def test_a_rule_and_the_partition_drop_failing_together_are_both_named(archivum: Archivum, tmp_path: Path) -> None:
    alpha, _ = projects_with_old_artifacts(archivum, tmp_path, OLD_DAYS, OLD_DAYS, lock_timeout_s=1)
    lock = retention_lock_name(project_id_of(archivum, "alpha"), "artifact")
    with archivum.superuser() as holder, holder.transaction():
        holder.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (lock,))
        holder.execute("LOCK TABLE ulduar.artifact IN ACCESS SHARE MODE")  # the delete passes, the drop does not
        with pytest.raises(ArchivumUnavailable) as caught:
            apply_history_retention(alpha, dry_run=False)
    message = str(caught.value)
    assert message.startswith("Retention failed for 1 of 2 histories, first artifact of project alpha — ")
    assert "; Dropping the emptied partitions failed: " in message
    assert message.endswith("; applied: project beta artifact 1 row(s)")


@pytest.mark.parametrize(
    ("login", "ending", "left"),
    [
        ("LOGIN", "; applied: project alpha artifact 1 row(s), project gamma artifact 1 row(s)", [0, 1, 0]),
        (
            "NOLOGIN",
            "; the connection was lost, 1 not tried; the emptied partitions were not dropped"
            "; applied: project alpha artifact 1 row(s)",
            [0, 1, 1],
        ),
    ],
    ids=["reconnects", "cannot reconnect"],
)
def test_after_a_lost_connection_retention_goes_on_when_it_can_connect_again(
    archivum: Archivum, tmp_path: Path, login: str, ending: str, left: list[int]
) -> None:
    alpha, _, _ = projects_with_old_artifacts(archivum, tmp_path, OLD_DAYS, OLD_DAYS, OLD_DAYS, lock_timeout_s=30)
    lock = retention_lock_name(project_id_of(archivum, "beta"), "artifact")
    with archivum.superuser() as holder, ThreadPoolExecutor(max_workers=1) as pool:
        holder.execute("SELECT pg_advisory_lock(hashtextextended(%s, 0))", (lock,))
        applying = pool.submit(apply_history_retention, alpha, dry_run=False)
        wait_until_blocked(archivum)
        holder.execute(sql.SQL("ALTER ROLE {} {}").format(sql.Identifier(archivum.ledger_role), sql.SQL(login)))
        holder.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
            " WHERE datname = current_database() AND wait_event_type = 'Lock'"
        )
        with pytest.raises(ArchivumUnavailable) as caught:
            applying.result(timeout=60)
    message = str(caught.value)
    assert message.startswith("Retention failed for 1 of 3 histories, first artifact of project beta — ")
    assert message.endswith(ending)
    assert [artifacts_of(archivum, p) for p in ("alpha", "beta", "gamma")] == left


def run_losing_the_connection(
    archivum: Archivum, config: Config, *, after: int, dry_run: bool
) -> list[RetentionResult]:
    """A retention run whose connection is closed before the rule at position *after*, with no rule having failed.

    Through the public call a connection is only found closed by a rule that fails on it, so this runs the loop
    itself, over the real connections: the one in use is closed and the role can no longer log in.
    """
    with _ledger_connections(config, "applying retention") as live:
        with _db.translated_transaction(live(), config.archivum, "Reading the retention rules") as tx:
            rules = _limited_rules(tx)
            now = _db.database_now(tx)
        handed = itertools.count()

        def closing() -> psycopg.Connection:
            if next(handed) == after:
                with archivum.superuser() as su:
                    su.execute(sql.SQL("ALTER ROLE {} NOLOGIN").format(sql.Identifier(archivum.ledger_role)))
                live().close()
            return live()

        return _run_rules(closing, config.archivum, rules, now, dry_run=dry_run)


@pytest.mark.parametrize("dry_run", [True, False], ids=["dry run", "real run"])
@pytest.mark.parametrize("after", [0, 1], ids=["before any rule", "after one rule"])
def test_a_run_that_cannot_reconnect_is_an_error_even_when_no_rule_failed(
    archivum: Archivum, tmp_path: Path, caplog: pytest.LogCaptureFixture, after: int, dry_run: bool
) -> None:
    alpha, _ = projects_with_old_artifacts(archivum, tmp_path, OLDER_DAYS, OLD_DAYS, lock_timeout_s=30)
    caplog.set_level(logging.INFO, logger="ulduar.freya.history")
    with pytest.raises(ArchivumUnavailable) as caught:
        run_losing_the_connection(archivum, alpha, after=after, dry_run=dry_run)
    message = str(caught.value)
    head = "Retention dry run stopped: " if dry_run else "Retention stopped: "
    done = "counted" if dry_run else "applied"
    listed = "project alpha artifact 1 row(s)" if after else "nothing"
    assert message.startswith(f"{head}Connecting to the Archivum failed: ")
    assert f"; the connection was lost, {2 - after} of 2 histories not tried" in message
    assert message.endswith(f"; {done}: {listed}")
    assert ("; the emptied partitions were not dropped" in message) == (bool(after) and not dry_run)
    assert str(caught.value.__cause__).startswith("Connecting to the Archivum failed: ")
    assert type(caught.value.__cause__) is ArchivumUnavailable
    assert not any("nothing to apply" in r.getMessage() for r in caplog.records)
    assert artifacts_of(archivum, "alpha") == (0 if after and not dry_run else 1)
    assert partition_exists(archivum, "artifact", ms_ago(OLDER_DAYS))


@pytest.mark.parametrize("slow", ["beta", "gamma"], ids=["in the middle", "last"])
def test_a_rule_over_the_call_budget_does_not_stop_the_others_or_the_partition_drop(
    archivum: Archivum, tmp_path: Path, slow: str
) -> None:
    projects = ("alpha", "beta", "gamma")
    alpha, _, _ = projects_with_old_artifacts(archivum, tmp_path, OLDER_DAYS, OLD_DAYS, OLD_DAYS, lock_timeout_s=30)
    budgeted = dataclasses.replace(alpha, archivum=dataclasses.replace(alpha.archivum, call_budget_s=2))
    lock = retention_lock_name(project_id_of(archivum, slow), "artifact")
    with archivum.superuser() as holder, holder.transaction():
        holder.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (lock,))
        with pytest.raises(ArchivumUnavailable) as caught:
            apply_history_retention(budgeted, dry_run=False)
    message = str(caught.value)
    assert message.startswith(f"Retention failed for 1 of 3 histories, first artifact of project {slow} — ")
    assert "transaction timeout" in message  # the server closed the connection
    applied = ", ".join(f"project {p} artifact 1 row(s)" for p in projects if p != slow)
    assert message.endswith(f"; applied: {applied}")
    assert [artifacts_of(archivum, p) for p in projects] == [int(p == slow) for p in projects]
    assert not partition_exists(archivum, "artifact", ms_ago(OLDER_DAYS))


def test_a_reconnect_refused_for_the_partition_drop_says_the_partitions_were_not_dropped(
    archivum: Archivum, tmp_path: Path
) -> None:
    alpha, _ = projects_with_old_artifacts(archivum, tmp_path, OLDER_DAYS, OLD_DAYS, lock_timeout_s=30)
    budgeted = dataclasses.replace(alpha, archivum=dataclasses.replace(alpha.archivum, call_budget_s=2))
    lock = retention_lock_name(project_id_of(archivum, "beta"), "artifact")  # the last rule
    with archivum.superuser() as holder, ThreadPoolExecutor(max_workers=1) as pool:
        holder.execute("SELECT pg_advisory_lock(hashtextextended(%s, 0))", (lock,))
        applying = pool.submit(apply_history_retention, budgeted, dry_run=False)
        wait_until_blocked(archivum)
        holder.execute(sql.SQL("ALTER ROLE {} NOLOGIN").format(sql.Identifier(archivum.ledger_role)))
        with pytest.raises(ArchivumUnavailable) as caught:
            applying.result(timeout=60)
    message = str(caught.value)
    assert message.startswith("Retention failed for 1 of 2 histories, first artifact of project beta — ")
    assert "; the emptied partitions were not dropped; Connecting to the Archivum failed: " in message
    assert message.endswith("; applied: project alpha artifact 1 row(s)")
    assert partition_exists(archivum, "artifact", ms_ago(OLDER_DAYS))


def test_a_reconnect_refused_for_the_drop_alone_says_the_partitions_were_not_dropped(
    archivum: Archivum, tmp_path: Path
) -> None:
    alpha, _ = projects_with_old_artifacts(archivum, tmp_path, OLDER_DAYS, OLD_DAYS, lock_timeout_s=30)
    with pytest.raises(ArchivumUnavailable) as caught:
        run_losing_the_connection(archivum, alpha, after=2, dry_run=False)  # after both rules
    message = str(caught.value)
    assert message.startswith("Connecting to the Archivum failed: ")
    assert message.endswith(
        "; the emptied partitions were not dropped"
        "; applied: project alpha artifact 1 row(s), project beta artifact 1 row(s)"
    )
    assert partition_exists(archivum, "artifact", ms_ago(OLDER_DAYS))


@pytest.mark.parametrize("skew_days", [3650, -3650], ids=["client ahead", "client behind"])
def test_the_client_clock_has_no_say_in_what_is_deleted(
    archivum: Archivum, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, skew_days: int
) -> None:
    alpha, _ = projects_with_old_artifacts(archivum, tmp_path, OLD_DAYS, 1, lock_timeout_s=5)
    old_artifacts(alpha, 1)
    skew, real_time_ns = timedelta(days=skew_days), time.time_ns

    class SkewedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):  # type: ignore[no-untyped-def, override]
            return datetime.now(tz) + skew

    monkeypatch.setattr("ulduar.freya.history.datetime", SkewedDatetime)
    monkeypatch.setattr(time, "time_ns", lambda: real_time_ns() + skew // timedelta(microseconds=1) * 1000)
    before = database_time(archivum)
    first, second = apply_history_retention(alpha, dry_run=False)
    assert [(r.project, r.rows) for r in (first, second)] == [("alpha", 1), ("beta", 0)]
    assert first.cutoff == second.cutoff  # one time for the whole run
    assert before <= first.cutoff + timedelta(days=30) <= database_time(archivum)
    assert (artifacts_of(archivum, "alpha"), artifacts_of(archivum, "beta")) == (1, 1)


def store_artifact_rule_over_the_limit(archivum: Archivum) -> None:
    """An artifact rule of project alpha that keeps 2,000,000,000 days, as recorded before step 4, declared now."""
    rule_id = _ids.uuid7()
    record_rule_over_the_limit(
        archivum,
        "history_retention_rule",
        "INSERT INTO ulduar.history_retention_rule (project_id, rule_id, event_at, history, keep_days)"
        " VALUES (%s, %s, %s, 'artifact', 2000000000)",
        (project_id_of(archivum, "alpha"), rule_id, _ids.uuid7_time(rule_id)),
    )


def test_a_stored_rule_over_the_limit_removes_nothing_and_stops_no_other(archivum: Archivum, tmp_path: Path) -> None:
    alpha, beta = onboarded(archivum, tmp_path, "alpha"), onboarded(archivum, tmp_path, "beta")
    old_artifacts(alpha, OLDER_DAYS)
    old_artifacts(beta, OLDER_DAYS)
    store_artifact_rule_over_the_limit(archivum)
    declare_history_retention(beta, "beta", "artifact", 30)
    for dry_run in (True, False):
        before = database_time(archivum)
        results = apply_history_retention(alpha, dry_run=dry_run)
        assert [(r.project, r.rows) for r in results] == [("alpha", 0), ("beta", 1)]
        assert results[0].cutoff >= before - timedelta(days=KEEP_DAYS_MAX)
    assert (artifacts_of(archivum, "alpha"), artifacts_of(archivum, "beta")) == (1, 0)


# --- a dry run goes on past a rule that fails ---


def with_three_rules(archivum: Archivum, tmp_path: Path, lock_timeout_s: int) -> Config:
    """Project alpha with 30 day rules, taken in the order `archive_check`, `artifact`, `lineage_edge`.

    It has one old artifact, and empty partitions older than that, which only a real run drops.
    """
    config = onboarded(archivum, tmp_path, lock_timeout_s=lock_timeout_s)
    old_artifacts(config, OLD_DAYS)
    with archivum.superuser() as su:
        su.execute("SELECT ulduar.ensure_partitions(%s, 0)", (datetime.now(UTC) - timedelta(days=OLDER_DAYS),))
    for history in ("archive_check", "artifact", "lineage_edge"):
        declare_history_retention(config, "alpha", history, 30)  # type: ignore[arg-type]
    return config


COUNTED_AFTER = "; counted: project alpha artifact 1 row(s), project alpha lineage_edge 0 row(s)"


def test_a_dry_run_counts_the_other_rules_when_one_fails(archivum: Archivum, tmp_path: Path) -> None:
    config = with_three_rules(archivum, tmp_path, lock_timeout_s=1)
    with archivum.superuser() as holder, holder.transaction():
        holder.execute("LOCK TABLE ulduar.archive_check IN ACCESS EXCLUSIVE MODE")
        with pytest.raises(ArchivumUnavailable) as caught:
            apply_history_retention(config)
    message = str(caught.value)
    head = "Retention dry run failed for 1 of 3 histories, first archive_check of project alpha — "
    assert message.startswith(head) and message.endswith(COUNTED_AFTER)
    assert "applied" not in message
    assert type(caught.value.__cause__) is ArchivumUnavailable
    assert artifacts_of(archivum, "alpha") == 1
    assert partition_exists(archivum, "artifact", ms_ago(OLDER_DAYS))


@pytest.mark.parametrize(
    ("login", "ending"),
    [("LOGIN", COUNTED_AFTER), ("NOLOGIN", "; the connection was lost, 2 not tried; counted: nothing")],
    ids=["reconnects", "cannot reconnect"],
)
def test_after_a_lost_connection_a_dry_run_goes_on_when_it_can_connect_again(
    archivum: Archivum, tmp_path: Path, login: str, ending: str
) -> None:
    config = with_three_rules(archivum, tmp_path, lock_timeout_s=30)
    with archivum.superuser() as holder, ThreadPoolExecutor(max_workers=1) as pool:
        with holder.transaction():
            holder.execute("LOCK TABLE ulduar.archive_check IN ACCESS EXCLUSIVE MODE")
            counting = pool.submit(apply_history_retention, config)
            wait_until_blocked(archivum)
            with archivum.superuser() as other:
                role = sql.Identifier(archivum.ledger_role)
                other.execute(sql.SQL("ALTER ROLE {} {}").format(role, sql.SQL(login)))
                other.execute(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                    " WHERE datname = current_database() AND wait_event_type = 'Lock'"
                )
            with pytest.raises(ArchivumUnavailable) as caught:
                counting.result(timeout=60)
    message = str(caught.value)
    assert message.startswith("Retention dry run failed for 1 of 3 histories, first archive_check of project alpha")
    assert message.endswith(ending)
    assert artifacts_of(archivum, "alpha") == 1


# --- redaction ---


def test_redacting_an_origin_sets_it_to_null_and_records_the_redaction(archivum: Archivum, tmp_path: Path) -> None:
    config = onboarded(archivum, tmp_path)
    with open_catalog(config) as catalog:
        artifact = catalog.register_artifact("raw_file", CHECKSUM, 1, origin="people/jane.csv")
        result = redact(config, "alpha", "artifact", artifact.artifact_id, "origin", "personal_data")
        after = catalog.get_artifact(artifact.artifact_id)
    assert after == dataclasses.replace(artifact, origin=None)
    assert (result.project, result.history, result.record_id, result.field, result.reason) == (
        "alpha",
        "artifact",
        artifact.artifact_id,
        "origin",
        "personal_data",
    )
    assert result.event_at == _ids.uuid7_time(result.redaction_id)
    with archivum.superuser() as su:
        recorded = su.execute("SELECT redaction_id, history, record_id, field, reason FROM ulduar.redaction").fetchall()
    assert recorded == [(result.redaction_id, "artifact", artifact.artifact_id, "origin", "personal_data")]


@pytest.mark.parametrize("field", ["name", "namespace"])
def test_redacting_a_dataset_field_replaces_it_with_the_redaction_id(
    archivum: Archivum, tmp_path: Path, field: str
) -> None:
    config = onboarded(archivum, tmp_path)
    with open_catalog(config) as catalog:
        dataset = catalog.register_dataset("people", "jane")
        result = redact(config, "alpha", "dataset", dataset.dataset_id, field, "secret")
        again = catalog.register_dataset("people", "jane")  # the original identity is free to register anew
    expected = f"redacted:{result.redaction_id}"
    with archivum.superuser() as su:
        row = su.execute(
            "SELECT namespace, name FROM ulduar.dataset WHERE dataset_id = %s", (dataset.dataset_id,)
        ).fetchone()
    assert row == ((expected, "jane") if field == "namespace" else ("people", expected))
    assert again.dataset_id != dataset.dataset_id


@pytest.mark.parametrize(
    ("history", "field", "reason"),
    [
        ("artifact", "kind", "secret"),
        ("artifact", "checksum", "secret"),
        ("dataset", "scope", "secret"),
        ("dataset", "origin", "secret"),
        ("lineage_edge", "run_id", "secret"),
        ("artifact", "origin", "because"),
    ],
)
def test_a_field_or_reason_outside_the_allowed_pairs_is_refused(
    archivum: Archivum, tmp_path: Path, history: str, field: str, reason: str
) -> None:
    config = archivum.config(tmp_path)  # refused before any connection: the Archivum need not exist
    with pytest.raises(ValueError, match="cannot be redacted|Reason"):
        redact(config, "alpha", history, uuid.uuid4(), field, reason)  # type: ignore[arg-type]


def test_redacting_an_unknown_or_foreign_record_is_refused_and_records_nothing(
    archivum: Archivum, tmp_path: Path
) -> None:
    alpha, beta = onboarded(archivum, tmp_path, "alpha"), onboarded(archivum, tmp_path, "beta")
    with open_catalog(alpha) as catalog:
        artifact = catalog.register_artifact("log", CHECKSUM, 1, origin="a")
    with pytest.raises(UnknownRecordError, match="not recorded in project alpha"):
        redact(alpha, "alpha", "artifact", uuid.uuid4(), "origin", "secret")
    with pytest.raises(UnknownRecordError, match="not recorded in project beta"):
        redact(beta, "beta", "artifact", artifact.artifact_id, "origin", "secret")
    with pytest.raises(UnknownRecordError, match="Project nowhere"):
        redact(alpha, "nowhere", "artifact", artifact.artifact_id, "origin", "secret")
    assert count(archivum, "SELECT count(*) FROM ulduar.redaction") == 0
    with open_catalog(alpha) as catalog:
        assert catalog.get_artifact(artifact.artifact_id).origin == "a"


def test_a_redaction_made_under_a_given_id_is_idempotent_and_takes_its_time_from_the_id(
    archivum: Archivum, tmp_path: Path
) -> None:
    config = onboarded(archivum, tmp_path)
    redaction_id = _ids.uuid7(ms_ago(3))
    with open_catalog(config) as catalog:
        artifact = catalog.register_artifact("raw_file", CHECKSUM, 1, origin="a")
    first = redact(config, "alpha", "artifact", artifact.artifact_id, "origin", "secret", redaction_id=redaction_id)
    assert first.redaction_id == redaction_id and first.event_at == _ids.uuid7_time(redaction_id)
    assert (
        redact(config, "alpha", "artifact", artifact.artifact_id, "origin", "secret", redaction_id=redaction_id)
        == first
    )
    with pytest.raises(UlduarError, match="already recorded with different content"):
        redact(config, "alpha", "artifact", artifact.artifact_id, "origin", "personal_data", redaction_id=redaction_id)
    assert count(archivum, "SELECT count(*) FROM ulduar.redaction") == 1
    with pytest.raises(ValueError, match="version 7"):
        redact(config, "alpha", "artifact", artifact.artifact_id, "origin", "secret", redaction_id=uuid.uuid4())
    with pytest.raises(UnknownRecordError, match="not recorded in project alpha"):
        redact(config, "alpha", "artifact", uuid.uuid4(), "origin", "secret", redaction_id=_ids.uuid7())
    assert count(archivum, "SELECT count(*) FROM ulduar.redaction") == 1


# --- re-applying removals (a rebuild's second step) ---


def removal_redaction(record_id: uuid.UUID, history: str = "artifact", field: str = "origin") -> Redaction:
    redaction_id = _ids.uuid7(ms_ago(2))
    return Redaction(
        redaction_id,
        "alpha",
        history,
        record_id,
        field,
        "secret",
        _ids.uuid7_time(redaction_id),  # type: ignore[arg-type]
    )


def removal_action(
    days: int, rows_removed: int, rule_id: uuid.UUID | None = None, history: str = "artifact"
) -> RetentionAction:
    rule_id = rule_id or _ids.uuid7(ms_ago(40))
    action_id = _ids.uuid7(ms_ago(1))
    cutoff = datetime.now(UTC) - timedelta(days=days)
    return RetentionAction(
        action_id,
        "alpha",
        history,
        rule_id,
        days,
        _ids.uuid7_time(rule_id),
        cutoff,
        rows_removed,
        _ids.uuid7_time(action_id),
    )


def test_a_redaction_is_reapplied_under_its_id_once_and_a_missing_record_is_counted(
    archivum: Archivum, tmp_path: Path
) -> None:
    config = onboarded(archivum, tmp_path)
    with open_catalog(config) as catalog:
        artifact = catalog.register_artifact("raw_file", CHECKSUM, 1, origin="a")
        dataset = catalog.register_dataset("people", "jane")
    wanted = removal_redaction(artifact.artifact_id)
    named = removal_redaction(dataset.dataset_id, "dataset", "name")
    absent = removal_redaction(uuid.uuid4())
    assert reapply_removals(config, [wanted, named, absent]) == ReapplyResult(2, 0, 1)
    assert reapply_removals(config, [wanted, named, absent]) == ReapplyResult(0, 2, 1)
    with archivum.superuser() as su:
        rows = su.execute(
            "SELECT redaction_id, event_at, record_id FROM ulduar.redaction ORDER BY record_id"
        ).fetchall()
        name = su.execute("SELECT name FROM ulduar.dataset").fetchone()
    assert sorted(rows) == sorted([(r.redaction_id, r.event_at, r.record_id) for r in (wanted, named)])
    assert name == (f"redacted:{named.redaction_id}",)
    with open_catalog(config) as catalog:
        assert catalog.get_artifact(artifact.artifact_id).origin is None


def test_a_history_retention_action_is_reapplied_with_its_rule_and_its_original_values(
    archivum: Archivum, tmp_path: Path
) -> None:
    config = onboarded(archivum, tmp_path)
    old, recent = old_artifacts(config, 300, 5)
    first = removal_action(100, rows_removed=7)
    second = removal_action(100, rows_removed=0, rule_id=first.rule_id)
    assert reapply_removals(config, [first]) == ReapplyResult(1, 0, 0)
    with open_catalog(config) as catalog:
        assert [a.artifact_id for a in catalog.find_artifacts()] == [recent]  # what the cutoff covers is gone
        assert old not in [a.artifact_id for a in catalog.find_artifacts()]
    assert reapply_removals(config, [first, second]) == ReapplyResult(1, 1, 0)
    with archivum.superuser() as su:
        rules = su.execute(
            "SELECT rule_id, history, keep_days, event_at FROM ulduar.history_retention_rule ORDER BY recorded_at"
        ).fetchall()
        actions = su.execute(
            "SELECT action_id, event_at, rule_id, history, cutoff, rows_removed FROM ulduar.history_retention_action"
            " ORDER BY action_id"
        ).fetchall()
    [restored, appended] = rules  # restored once, shared by both actions
    assert restored == (first.rule_id, "artifact", 100, first.rule_event_at)
    assert appended[1:3] == ("artifact", None)
    assert actions == [
        (a.action_id, a.event_at, a.rule_id, a.history, a.cutoff, a.rows_removed)
        for a in sorted((first, second), key=lambda a: a.action_id)
    ]


def test_a_restored_rule_never_replaces_a_later_rule_as_the_one_in_force(archivum: Archivum, tmp_path: Path) -> None:
    config = onboarded(archivum, tmp_path)
    declare_history_retention(config, "alpha", "artifact", 30)
    older = removal_action(10, 0, rule_id=_ids.uuid7(ms_ago(40)))  # a rule declared before the one in force

    def rules() -> list[tuple[int, uuid.UUID]]:
        with archivum.superuser() as su:
            return su.execute(
                "SELECT keep_days, rule_id FROM ulduar.history_retention_rule ORDER BY recorded_at"
            ).fetchall()

    assert reapply_removals(config, [older]) == ReapplyResult(1, 0, 0)
    found = rules()
    assert [keep for keep, _ in found] == [30, 10, 30]  # the restored rule, then a new record that keeps the 30
    assert found[1][1] == older.rule_id and found[2][1] not in (found[0][1], older.rule_id)
    [result] = apply_history_retention(config)  # a dry run: the rule in force is the new record of the later one
    assert result.rule_id == found[2][1]
    assert reapply_removals(config, [older]) == ReapplyResult(0, 1, 0)
    assert len(rules()) == 3  # nothing more is appended once the action is present


def test_a_restored_rule_deletes_nothing_until_retention_is_declared_again(
    archivum: Archivum, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    config = onboarded(archivum, tmp_path)
    old_artifacts(config, 300)
    caplog.set_level(logging.INFO, logger="ulduar.freya.history")
    action = removal_action(100, rows_removed=1)
    assert reapply_removals(config, [action]) == ReapplyResult(1, 0, 0)
    assert artifacts_of(archivum, "alpha") == 0  # the action itself removes what it removed
    old_artifacts(config, OLD_DAYS)
    assert apply_history_retention(config, dry_run=False) == []
    assert artifacts_of(archivum, "alpha") == 1
    logged = f"restored retention rule {action.rule_id}: artifact keeps for ever until declared again"
    assert logged in [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    declare_history_retention(config, "alpha", "artifact", 100)
    assert [r.rows for r in apply_history_retention(config, dry_run=False)] == [1]


@pytest.mark.parametrize("order", [(0, 1), (1, 0)], ids=["older first", "newer first"])
@pytest.mark.parametrize("declared", [None, "before", "between"])
def test_rules_restored_in_a_row_leave_only_a_declared_rule_in_force(
    archivum: Archivum, tmp_path: Path, order: tuple[int, int], declared: str | None
) -> None:
    config = onboarded(archivum, tmp_path)
    actions = [removal_action(10, 0, rule_id=_ids.uuid7(ms_ago(days))) for days in (60, 40)]
    first, second = (actions[i] for i in order)
    if declared == "before":
        declare_history_retention(config, "alpha", "artifact", 30)
    assert reapply_removals(config, [first]) == ReapplyResult(1, 0, 0)
    if declared == "between":
        declare_history_retention(config, "alpha", "artifact", 30)
    assert reapply_removals(config, [second]) == ReapplyResult(1, 0, 0)
    old_artifacts(config, 50, 20)  # a restored 10 days would take both, the declared 30 days only the older
    assert [r.rows for r in apply_history_retention(config)] == ([] if declared is None else [1])
    rules = count(archivum, "SELECT count(*) FROM ulduar.history_retention_rule")
    assert reapply_removals(config, [first, second]) == ReapplyResult(0, 2, 0)
    assert count(archivum, "SELECT count(*) FROM ulduar.history_retention_rule") == rules


def declared_days_ago(archivum: Archivum, days: int, keep_days: int) -> tuple[uuid.UUID, datetime]:
    """An artifact rule of project alpha declared *days* ago, written by superuser; its id and time."""
    rule_id = _ids.uuid7(ms_ago(days))
    declared_at = _ids.uuid7_time(rule_id)
    with archivum.superuser() as su:
        su.execute(
            "INSERT INTO ulduar.history_retention_rule (project_id, rule_id, event_at, history, keep_days)"
            " VALUES (%s, %s, %s, 'artifact', %s)",
            (project_id_of(archivum, "alpha"), rule_id, declared_at, keep_days),
        )
    return rule_id, declared_at


def rule_in_force(archivum: Archivum) -> tuple[uuid.UUID, int | None, datetime]:
    """The id, `keep_days` and time of the artifact rule recorded last."""
    with archivum.superuser() as su:
        row = su.execute(
            "SELECT rule_id, keep_days, event_at FROM ulduar.history_retention_rule"
            " WHERE history = 'artifact' ORDER BY recorded_at DESC LIMIT 1"
        ).fetchone()
    assert row is not None
    return row


@pytest.mark.parametrize("order", [(0, 1), (1, 0)], ids=["older first", "newer first"])
def test_restores_around_a_declared_rule_keep_for_ever_in_every_order(
    archivum: Archivum, tmp_path: Path, order: tuple[int, int]
) -> None:
    config = onboarded(archivum, tmp_path)
    declared_days_ago(archivum, 50, 10)
    actions = [removal_action(100, 0, rule_id=_ids.uuid7(ms_ago(days))) for days in (60, 40)]
    for position in order:
        assert reapply_removals(config, [actions[position]]) == ReapplyResult(1, 0, 0)
    old_artifacts(config, 50, 20)
    assert rule_in_force(archivum)[1] is None
    assert apply_history_retention(config, dry_run=False) == []
    assert artifacts_of(archivum, "alpha") == 2
    declared = declare_history_retention(config, "alpha", "artifact", 30)
    [result] = apply_history_retention(config)
    assert (result.rule_id, result.rows) == (declared.rule_id, 1)


@pytest.mark.parametrize("order", [(0, 1), (1, 0)], ids=["older first", "newer first"])
def test_restores_of_rules_older_than_the_one_in_force_leave_it_in_force_with_its_own_time(
    archivum: Archivum, tmp_path: Path, order: tuple[int, int]
) -> None:
    config = onboarded(archivum, tmp_path)
    rule_id, declared_at = declared_days_ago(archivum, 50, 30)
    actions = [removal_action(100, 0, rule_id=_ids.uuid7(ms_ago(days))) for days in (60, 55)]
    for position in order:
        assert reapply_removals(config, [actions[position]]) == ReapplyResult(1, 0, 0)
        copy_id, keep_days, event_at = rule_in_force(archivum)
        assert (keep_days, event_at) == (30, declared_at) and copy_id != rule_id
    old_artifacts(config, 50, 20)
    assert [r.rows for r in apply_history_retention(config)] == [1]
    declared = declare_history_retention(config, "alpha", "artifact", 10)
    [result] = apply_history_retention(config)
    assert (result.rule_id, result.rows) == (declared.rule_id, 2)


def test_a_restore_repeats_a_stored_rule_over_the_limit_as_the_limit(archivum: Archivum, tmp_path: Path) -> None:
    config = onboarded(archivum, tmp_path)
    store_artifact_rule_over_the_limit(archivum)
    _, _, declared_at = rule_in_force(archivum)
    older = removal_action(10, 0, rule_id=_ids.uuid7(ms_ago(40)))
    assert reapply_removals(config, [older]) == ReapplyResult(1, 0, 0)
    assert rule_in_force(archivum)[1:] == (KEEP_DAYS_MAX, declared_at)


@pytest.mark.parametrize(
    ("project", "history"),
    [("beta", "artifact"), ("alpha", "lineage_edge")],
    ids=["another project", "another history"],
)
def test_a_restore_looks_only_at_the_rules_of_its_own_project_and_history(
    archivum: Archivum, tmp_path: Path, project: str, history: str
) -> None:
    configs = {name: onboarded(archivum, tmp_path, name) for name in ("alpha", "beta")}
    declare_history_retention(configs[project], project, history, 30)  # type: ignore[arg-type]
    assert reapply_removals(configs["alpha"], [removal_action(10, 0)]) == ReapplyResult(1, 0, 0)
    with archivum.superuser() as su:
        rules = su.execute(
            "SELECT keep_days FROM ulduar.history_retention_rule WHERE project_id = %s AND history = 'artifact'"
            " ORDER BY recorded_at",
            (project_id_of(archivum, "alpha"),),
        ).fetchall()
    assert rules == [(10,), (None,)]  # nothing declared elsewhere is repeated here


def test_reapplying_refuses_an_unknown_project_and_anything_that_is_not_a_removal(
    archivum: Archivum, tmp_path: Path
) -> None:
    config = onboarded(archivum, tmp_path)
    assert reapply_removals(config, []) == ReapplyResult(0, 0, 0)
    with pytest.raises(UnknownRecordError, match="Project nowhere is not onboarded"):
        reapply_removals(config, [dataclasses.replace(removal_redaction(uuid.uuid4()), project="nowhere")])
    with pytest.raises(UnknownRecordError, match="Project nowhere is not onboarded"):
        reapply_removals(config, [dataclasses.replace(removal_action(10, 0), project="nowhere")])
    with pytest.raises(ValueError, match="neither a Redaction nor a RetentionAction"):
        reapply_removals(config, ["redact everything"])  # type: ignore[list-item]
    with pytest.raises(ValueError, match="History 'dataset' is not one of"):
        reapply_removals(config, [removal_action(10, 0, history="dataset")])
    assert count(archivum, "SELECT count(*) FROM ulduar.history_retention_action") == 0


def test_a_bad_removal_is_refused_before_any_sql_and_nothing_is_applied(archivum: Archivum, tmp_path: Path) -> None:
    config = onboarded(archivum, tmp_path)
    with open_catalog(config) as catalog:
        artifact = catalog.register_artifact("raw_file", CHECKSUM, 1, origin="a")
    valid = removal_redaction(artifact.artifact_id)
    not_v7 = uuid.uuid4()
    bad: list[tuple[Redaction | RetentionAction, str]] = [
        (removal_redaction(artifact.artifact_id, "lineage_edge", "origin"), "lineage_edge.origin cannot be redacted"),
        (removal_redaction(artifact.artifact_id, "artifact", "dataset_id"), "artifact.dataset_id cannot be redacted"),
        (dataclasses.replace(valid, reason="boredom"), "Reason 'boredom' is not one of"),  # type: ignore[arg-type]
        (dataclasses.replace(valid, redaction_id=not_v7), str(not_v7)),
        (removal_action(10, 0, history="dataset"), "History 'dataset' is not one of"),
        (dataclasses.replace(removal_action(10, 0), keep_days=0), "keep_days 0 must be a positive integer or None"),
        (dataclasses.replace(removal_action(10, 0), keep_days=KEEP_DAYS_MAX + 1), "over the limit of 36500 days"),
        (dataclasses.replace(removal_action(10, 0), action_id=not_v7), str(not_v7)),
        (dataclasses.replace(removal_action(10, 0), rule_id=not_v7), str(not_v7)),
    ]
    for removal, message in bad:
        for removals in ([removal], [valid, removal]):  # a valid removal first is not applied either
            with pytest.raises(ValueError, match=message):
                reapply_removals(config, removals)
    assert count(archivum, "SELECT count(*) FROM ulduar.redaction") == 0
    assert count(archivum, "SELECT count(*) FROM ulduar.history_retention_action") == 0
    assert count(archivum, "SELECT count(*) FROM ulduar.artifact WHERE origin = 'a'") == 1
    assert reapply_removals(config, [dataclasses.replace(removal_action(10, 0), keep_days=None)]) == ReapplyResult(
        1, 0, 0
    )  # keep for ever is a valid action


def test_a_recording_role_reads_the_redactions_and_actions_of_its_own_project_only(
    archivum: Archivum, tmp_path: Path
) -> None:
    alpha, beta = onboarded(archivum, tmp_path, "alpha"), onboarded(archivum, tmp_path, "beta")
    for config, name in ((alpha, "alpha"), (beta, "beta")):
        [artifact] = old_artifacts(config, 300)
        redact(config, name, "artifact", artifact, "origin", "secret")
        declare_history_retention(config, name, "artifact", 100)
    assert len(apply_history_retention(alpha, dry_run=False)) == 2
    for config in (alpha, beta):
        with open_catalog(config) as catalog:
            seen = catalog.transaction(
                "Counting the redactions and actions",
                lambda tx: (
                    tx.execute("SELECT count(*), count(DISTINCT project_id) FROM ulduar.redaction").fetchone(),
                    tx.execute(
                        "SELECT count(*), count(DISTINCT project_id) FROM ulduar.history_retention_action"
                    ).fetchone(),
                ),
            )
        assert seen == ((1, 1), (1, 1))  # one row each, and all of them the role's own project's
    env = recorder_of(archivum, alpha).env
    assert isinstance(failure(alpha, env, "DELETE FROM ulduar.redaction"), psycopg.errors.InsufficientPrivilege)
    assert isinstance(
        failure(alpha, env, "INSERT INTO ulduar.history_retention_action (project_id) VALUES (gen_random_uuid())"),
        psycopg.errors.InsufficientPrivilege,
    )


# --- retention and redaction records are never removed ---


def maintenance_failure(config: Config, mode: str, statement: str) -> psycopg.Error:
    """The driver error of *statement* as the ledger role with the maintenance setting *mode* in force."""
    assert config.archivum.ledger_dsn_env
    with _db.open_connection(config.archivum.ledger_dsn_env, config.archivum) as conn:
        with pytest.raises(psycopg.Error) as caught, _db.transaction(conn, config.archivum) as tx:
            tx.execute("SELECT set_config(%s, %s, true)", (MAINTENANCE_SETTING, mode))
            tx.execute(statement)
    return caught.value


@pytest.mark.parametrize("mode", ["retention", "redaction"])
@pytest.mark.parametrize("table", ["history_retention_rule", "history_retention_action", "redaction"])
@pytest.mark.parametrize("statement", ["DELETE FROM ulduar.{}", "UPDATE ulduar.{} SET recorded_at = now()"])
def test_retention_and_redaction_records_cannot_be_changed_even_in_maintenance_mode(
    archivum: Archivum, tmp_path: Path, table: str, mode: str, statement: str
) -> None:
    config = onboarded(archivum, tmp_path)
    old, recent = old_artifacts(config, OLD_DAYS, 1)
    declare_history_retention(config, "alpha", "artifact", 30)
    apply_history_retention(config, dry_run=False)
    redact(config, "alpha", "artifact", recent, "origin", "secret")
    assert count(archivum, f"SELECT count(*) FROM ulduar.{table}") == 1
    error = maintenance_failure(config, mode, statement.format(table))
    assert error.sqlstate == "42501"
    assert "append-only" in (error.diag.message_primary or "")
    assert old != recent


# --- the ledger role is required ---


def test_every_ledger_call_without_a_ledger_variable_is_a_configuration_error(
    archivum: Archivum, tmp_path: Path
) -> None:
    config = without_ledger(onboarded(archivum, tmp_path))
    record_id = uuid.uuid4()
    calls = [
        lambda: onboard_project(config, "alpha", "any_role"),
        lambda: declare_history_retention(config, "alpha", "artifact", 30),
        lambda: apply_history_retention(config),
        lambda: redact(config, "alpha", "artifact", record_id, "origin", "secret"),
    ]
    for call in calls:
        with pytest.raises(ConfigurationError, match="archivum.ledger_dsn_env is not set"):
            call()


def test_ledger_transaction_commits_what_it_wrote_and_rolls_back_on_an_error(
    archivum: Archivum, tmp_path: Path
) -> None:
    config = onboarded(archivum, tmp_path)
    scopes = "SELECT count(*) FROM ulduar.scope WHERE scope = 'extra'"
    insert = "INSERT INTO ulduar.scope (project_id, scope) SELECT project_id, 'extra' FROM ulduar.project"
    with ledger_transaction(config, "Adding a scope") as tx:
        tx.execute(insert)
        assert tx.execute("SHOW statement_timeout").fetchone() == ("30s",)  # the session's limits, for this transaction
    assert count(archivum, scopes) == 1
    with pytest.raises(RuntimeError), ledger_transaction(config, "Adding another scope") as tx:
        tx.execute(insert.replace("extra", "second"))
        raise RuntimeError("the work failed")
    assert count(archivum, "SELECT count(*) FROM ulduar.scope WHERE scope = 'second'") == 0


def test_ledger_transaction_raises_a_driver_error_as_the_packages_and_checks_the_schema(
    archivum: Archivum, tmp_path: Path
) -> None:
    with pytest.raises(SchemaVersionError, match="not installed"), ledger_transaction(archivum.config(tmp_path), "x"):
        pass
    config = onboarded(archivum, tmp_path)
    with pytest.raises(UlduarError, match="Breaking things failed: ") as caught:
        with ledger_transaction(config, "Breaking things") as tx:
            tx.execute("SELECT 1 FROM ulduar.no_such_table")
    assert not isinstance(caught.value, psycopg.Error)


def test_ledger_transaction_without_a_ledger_variable_names_what_needs_the_ledger_role(
    archivum: Archivum, tmp_path: Path
) -> None:
    config = without_ledger(onboarded(archivum, tmp_path))
    with pytest.raises(ConfigurationError, match="archivum.ledger_dsn_env is not set — Doing a thing needs the ledger"):
        with ledger_transaction(config, "Doing a thing"):
            pass
    with pytest.raises(ConfigurationError, match="— clearing needs the ledger role"):
        with ledger_transaction(config, "Doing a thing", purpose="clearing"):
            pass


def test_a_ledger_call_before_install_is_a_schema_version_error(archivum: Archivum, tmp_path: Path) -> None:
    config = archivum.config(tmp_path)
    with pytest.raises(SchemaVersionError, match="not installed"):
        apply_history_retention(config)
    with pytest.raises(SchemaVersionError, match="not installed"):
        onboard_project(config, "alpha", archivum.recorders[-1].role)


# --- a maintenance mode passes only its own operation ---


@pytest.mark.parametrize(
    ("mode", "statement"),
    [
        ("redaction", "DELETE FROM ulduar.artifact"),
        ("retention", "UPDATE ulduar.artifact SET origin = 'x'"),
        ("redaction", "DELETE FROM ulduar.dataset"),
        ("retention", "UPDATE ulduar.dataset SET name = 'x'"),
        ("redaction", "DELETE FROM ulduar.lineage_edge"),
        ("redaction", "UPDATE ulduar.lineage_edge SET run_id = NULL"),
        ("retention", "UPDATE ulduar.lineage_edge SET run_id = NULL"),
    ],
)
def test_a_maintenance_mode_does_not_allow_the_other_modes_operation(
    archivum: Archivum, tmp_path: Path, mode: str, statement: str
) -> None:
    config = onboarded(archivum, tmp_path)
    with open_catalog(config) as catalog:
        child, parent = catalog.register_artifact("log", CHECKSUM, 1, origin="a"), catalog.register_dataset("n", "d")
        catalog.add_lineage(child, [parent])
    error = maintenance_failure(config, mode, statement)
    assert error.sqlstate == "42501"
    assert "append-only" in (error.diag.message_primary or "")
    assert count(archivum, "SELECT count(*) FROM ulduar.artifact WHERE origin = 'a'") == 1


# --- retention races: a recorder holding locks, and a rule declared meanwhile ---


def insert_current_artifact(tx: psycopg.Connection, project_id: uuid.UUID) -> None:
    artifact_id = _ids.uuid7()
    tx.execute(
        "INSERT INTO ulduar.artifact (project_id, scope, artifact_id, event_at, kind, checksum_algorithm, checksum,"
        " size_bytes) VALUES (%s, 'default', %s, %s, 'log', 'sha256', %s, 1)",
        (project_id, artifact_id, _ids.uuid7_time(artifact_id), CHECKSUM),
    )


def test_retention_does_not_deadlock_with_a_recorder_that_holds_locks_and_reads_every_partition(
    archivum: Archivum, tmp_path: Path
) -> None:
    config = onboarded(archivum, tmp_path, lock_timeout_s=30)
    old_artifacts(config, OLD_DAYS)
    declare_history_retention(config, "alpha", "artifact", 30)
    with open_catalog(config) as catalog:
        project_id = catalog.project.project_id
    holding = threading.Event()

    def recorder() -> int:
        with _db.open_connection(recorder_of(archivum, config).env, config.archivum) as conn:
            with _db.transaction(conn, config.archivum) as tx:
                insert_current_artifact(tx, project_id)  # the locks of an insert: the parent and this month's partition
                holding.set()
                wait_until_blocked(archivum)  # retention is queued for the parent
                row = tx.execute("SELECT count(*) FROM ulduar.artifact").fetchone()  # every partition, pruned none
        assert row is not None
        return int(row[0])

    with ThreadPoolExecutor(max_workers=2) as pool:
        recording = pool.submit(recorder)
        assert holding.wait(timeout=30)
        applying = pool.submit(apply_history_retention, config, dry_run=False)
        assert recording.result(timeout=60) == 1  # its own row; a deadlock would end one of the two with an error
        [result] = applying.result(timeout=60)
    assert (result.history, result.rows) == ("artifact", 1)
    assert not partition_exists(archivum, "artifact", ms_ago(OLD_DAYS))
    assert count(archivum, "SELECT count(*) FROM ulduar.artifact") == 1


def test_retention_does_not_deadlock_with_an_edge_recorder_waiting_for_its_project_lock(
    archivum: Archivum, tmp_path: Path
) -> None:
    config = onboarded(archivum, tmp_path, lock_timeout_s=30)
    with open_catalog(config) as catalog:
        child, parent = catalog.register_dataset("n", "child"), catalog.register_dataset("n", "parent")
        lineage_lock = lineage_lock_name(catalog.project.project_id)
    old_artifacts(config, OLD_DAYS)
    declare_history_retention(config, "alpha", "artifact", 30)

    def record_edge() -> int:
        with open_catalog(config) as catalog:
            return len(catalog.add_lineage(child, [parent]))

    with archivum.superuser() as holder, ThreadPoolExecutor(max_workers=2) as pool:
        holder.execute("SELECT pg_advisory_lock(hashtextextended(%s, 0))", (lineage_lock,))
        edge = pool.submit(record_edge)
        wait_until_blocked(archivum)  # the edge holds its table lock and waits for the project's lineage lock
        applying = pool.submit(apply_history_retention, config, dry_run=False)
        wait_until_blocked(archivum, 2)  # retention's partition drop waits for that table lock
        holder.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (lineage_lock,))
        # a deadlock ends one of the two with ArchivumUnavailable; a timeout fails the test instead of hanging it
        assert edge.result(timeout=60) == 1
        [result] = applying.result(timeout=60)
    assert (result.history, result.rows) == ("artifact", 1)
    assert not partition_exists(archivum, "artifact", ms_ago(OLD_DAYS))
    assert count(archivum, "SELECT count(*) FROM ulduar.lineage_edge") == 1


def test_a_dry_run_does_not_deadlock_with_a_recorder_making_a_partition(archivum: Archivum, tmp_path: Path) -> None:
    config = onboarded(archivum, tmp_path, lock_timeout_s=30)
    old_artifacts(config, OLD_DAYS)
    declare_history_retention(config, "alpha", "artifact", 30)
    declare_history_retention(config, "alpha", "lineage_edge", 30)
    long_ago = 430  # a month without a partition: recording there makes the recorder retry through ensure_partitions

    with archivum.superuser() as holder, ThreadPoolExecutor(max_workers=2) as pool:
        with holder.transaction():
            holder.execute("LOCK TABLE ulduar.lineage_edge IN ACCESS EXCLUSIVE MODE")
            recording = pool.submit(old_artifacts, config, long_ago)
            wait_until_blocked(archivum)  # ensure_partitions is queued first for lineage_edge
            counting = pool.submit(apply_history_retention, config)
            # the dry run counted the artifacts and now waits for lineage_edge behind the recorder; the recorder
            # then needs artifact, which a count still in its transaction would hold: a deadlock
            wait_until_blocked(archivum, 2)
        # a deadlock ends one of the two with ArchivumUnavailable; a timeout fails the test instead of hanging it
        assert len(recording.result(timeout=60)) == 1
        results = counting.result(timeout=60)
    assert [(r.history, r.rows) for r in results] == [("artifact", 1), ("lineage_edge", 0)]
    assert partition_exists(archivum, "artifact", ms_ago(long_ago))


@pytest.mark.parametrize("later_keep_days", [None, 1000])
def test_applying_honours_a_rule_declared_after_it_read_the_rules(
    archivum: Archivum, tmp_path: Path, later_keep_days: int | None
) -> None:
    config = onboarded(archivum, tmp_path, lock_timeout_s=30)
    old_artifacts(config, OLD_DAYS)
    declare_history_retention(config, "alpha", "artifact", 30)
    project_id = count_project_id(archivum)
    lock = retention_lock_name(project_id, "artifact")
    later_rule = _ids.uuid7()
    with archivum.superuser() as holder, ThreadPoolExecutor(max_workers=1) as pool:
        holder.execute("SELECT pg_advisory_lock(hashtextextended(%s, 0))", (lock,))
        applying = pool.submit(apply_history_retention, config, dry_run=False)
        wait_until_blocked(archivum)  # it read keep 30 and waits for the lock before deleting
        holder.execute(
            "INSERT INTO ulduar.history_retention_rule (project_id, rule_id, event_at, history, keep_days)"
            " VALUES (%s, %s, %s, 'artifact', %s)",
            (project_id, later_rule, _ids.uuid7_time(later_rule), later_keep_days),
        )
        holder.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (lock,))
        results = applying.result(timeout=30)
    assert count(archivum, "SELECT count(*) FROM ulduar.artifact") == 1  # the 200-day-old row stays under both
    assert count(archivum, "SELECT count(*) FROM ulduar.history_retention_action") == (
        0 if later_keep_days is None else 1
    )
    if later_keep_days is None:
        assert results == []
    else:
        [result] = results
        assert (result.rule_id, result.rows) == (later_rule, 0)
        assert result.cutoff < datetime.now(UTC) - timedelta(days=999)


def count_project_id(archivum: Archivum) -> uuid.UUID:
    with archivum.superuser() as su:
        row = su.execute("SELECT project_id FROM ulduar.project WHERE name = 'alpha'").fetchone()
    assert row is not None
    project_id: uuid.UUID = row[0]
    return project_id


def test_declaring_waits_for_the_retention_lock_of_its_project_and_history(archivum: Archivum, tmp_path: Path) -> None:
    config = onboarded(archivum, tmp_path, lock_timeout_s=30)
    lock = retention_lock_name(count_project_id(archivum), "artifact")
    with archivum.superuser() as holder, ThreadPoolExecutor(max_workers=1) as pool:
        holder.execute("SELECT pg_advisory_lock(hashtextextended(%s, 0))", (lock,))
        declaring = pool.submit(declare_history_retention, config, "alpha", "artifact", 30)
        wait_until_blocked(archivum)
        assert count(archivum, "SELECT count(*) FROM ulduar.history_retention_rule") == 0
        holder.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (lock,))
        assert declaring.result(timeout=30).keep_days == 30
    assert count(archivum, "SELECT count(*) FROM ulduar.history_retention_rule") == 1


def test_among_declares_serialised_by_the_retention_lock_the_one_that_commits_last_wins(
    archivum: Archivum, tmp_path: Path
) -> None:
    config = onboarded(archivum, tmp_path, lock_timeout_s=30)
    project_id = count_project_id(archivum)
    lock = retention_lock_name(project_id, "artifact")
    earlier = _ids.uuid7()
    with archivum.superuser() as holder, ThreadPoolExecutor(max_workers=1) as pool:
        holder.execute("SELECT pg_advisory_lock(hashtextextended(%s, 0))", (lock,))
        declaring = pool.submit(declare_history_retention, config, "alpha", "artifact", 10)
        wait_until_blocked(archivum)  # the waiter's transaction began here, before the holder's
        with holder.transaction():  # so the holder's now() is later than the waiter's, though it commits first
            holder.execute(
                "INSERT INTO ulduar.history_retention_rule (project_id, rule_id, event_at, history, keep_days)"
                " VALUES (%s, %s, %s, 'artifact', 20)",
                (project_id, earlier, _ids.uuid7_time(earlier)),
            )
        holder.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (lock,))
        waiter = declaring.result(timeout=30)
    [result] = apply_history_retention(config)
    assert result.rule_id == waiter.rule_id  # the later insert, not the later transaction start, is the latest rule


# --- artifacts whose object is archived, and the check histories (step 2) ---


def register_archived(config: Config, artifact_ids: list[uuid.UUID]) -> None:
    """Register the artifacts' objects as archived, as the recording role does through the catalog's hook."""

    def work(tx: psycopg.Connection) -> None:
        for artifact_id in artifact_ids:
            tx.execute(
                "INSERT INTO ulduar.archive_registration (project_id, scope, artifact_id, event_at)"
                " SELECT project_id, scope, artifact_id, event_at FROM ulduar.artifact WHERE artifact_id = %s",
                (artifact_id,),
            )

    with open_catalog(config) as catalog:
        catalog.transaction("Registering test objects", work)


def confirm_deletion(config: Config) -> None:
    """Record, as the recording role, an intent and its confirmation for the content of `CHECKSUM` in `default`."""

    def work(tx: psycopg.Connection) -> None:
        intent, outcome = _ids.uuid7(), _ids.uuid7()
        insert = (
            "INSERT INTO ulduar.archive_deletion (project_id, deletion_id, event_at, scope, checksum, size_bytes,"
            " stage, intent_id, cause) SELECT project_id, %s, %s, 'default', %s, 1, %s, %s, 'incomplete_put'"
            " FROM ulduar.project WHERE name = 'alpha'"
        )
        tx.execute(insert, (intent, _ids.uuid7_time(intent), CHECKSUM, "intent", None))
        tx.execute(insert, (outcome, _ids.uuid7_time(outcome), CHECKSUM, "confirmed", intent))

    with open_catalog(config) as catalog:
        catalog.transaction("Recording a test deletion", work)


def test_an_artifact_whose_object_is_archived_does_not_age_out_until_a_deletion_is_confirmed(
    archivum: Archivum, tmp_path: Path
) -> None:
    config = onboarded(archivum, tmp_path)
    [archived, plain, recent] = old_artifacts(config, OLDER_DAYS, OLD_DAYS, 1)
    register_archived(config, [archived, recent])
    rule = declare_history_retention(config, "alpha", "artifact", 30)
    [result] = apply_history_retention(config)
    assert (result.rule_id, result.rows) == (rule.rule_id, 1)  # only the one never archived
    [result] = apply_history_retention(config, dry_run=False)
    assert result.rows == 1
    with open_catalog(config) as catalog:
        assert {a.artifact_id for a in catalog.find_artifacts()} == {archived, recent}
    assert count(archivum, "SELECT count(*) FROM ulduar.archive_registration") == 2
    confirm_deletion(config)
    [result] = apply_history_retention(config, dry_run=False)
    assert result.rows == 1  # the old one, its object gone: its registration goes with it
    with open_catalog(config) as catalog:
        assert [a.artifact_id for a in catalog.find_artifacts()] == [recent]
    assert count(archivum, "SELECT count(*) FROM ulduar.archive_registration WHERE artifact_id = %s", archived) == 0
    assert count(archivum, "SELECT count(*) FROM ulduar.archive_registration") == 1
    assert count(archivum, "SELECT sum(rows_removed) FROM ulduar.history_retention_action") == 2


def test_a_registration_after_a_confirmed_deletion_archives_the_content_again(
    archivum: Archivum, tmp_path: Path
) -> None:
    config = onboarded(archivum, tmp_path)
    [before, after] = old_artifacts(config, OLDER_DAYS, OLD_DAYS)
    register_archived(config, [before])
    confirm_deletion(config)
    register_archived(config, [after])  # the same content, stored again after the deletion
    is_archived = (
        "SELECT ulduar.artifact_is_archived(project_id, artifact_id) FROM ulduar.artifact WHERE artifact_id = %s"
    )
    assert count(archivum, f"SELECT ({is_archived})::int", before) == 0
    assert count(archivum, f"SELECT ({is_archived})::int", after) == 1


def old_check_rows(archivum: Archivum, project: str, days: int) -> None:
    """An old archive_check and archive_finding, written by superuser (the library never makes history of that age)."""
    check_id, finding_id = _ids.uuid7(ms_ago(days)), _ids.uuid7(ms_ago(days))
    with archivum.superuser() as su:
        su.execute("SELECT ulduar.ensure_partitions(%s, 0)", (_ids.uuid7_time(check_id),))
        su.execute(
            "INSERT INTO ulduar.archive_check (project_id, check_id, event_at, scope, kind, mode, objects_checked,"
            " findings) SELECT project_id, %s, %s, 'default', 'verification', 'full', 1, 0 FROM ulduar.project"
            " WHERE name = %s",
            (check_id, _ids.uuid7_time(check_id), project),
        )
        su.execute(
            "INSERT INTO ulduar.archive_finding (project_id, finding_id, event_at, check_id, scope, outcome)"
            " SELECT project_id, %s, %s, %s, 'default', 'passed' FROM ulduar.project WHERE name = %s",
            (finding_id, _ids.uuid7_time(finding_id), check_id, project),
        )


@pytest.mark.parametrize("history", ["archive_check", "archive_finding"])
def test_the_check_histories_age_out_by_their_own_age_and_their_partitions_are_dropped(
    archivum: Archivum, tmp_path: Path, history: str
) -> None:
    config = onboarded(archivum, tmp_path)
    old_check_rows(archivum, "alpha", OLD_DAYS)
    old_check_rows(archivum, "alpha", 1)
    declare_history_retention(config, "alpha", history, 30)  # type: ignore[arg-type]
    [dry] = apply_history_retention(config)
    assert (dry.history, dry.rows, dry.dry_run) == (history, 1, True)
    [result] = apply_history_retention(config, dry_run=False)
    assert (result.history, result.rows) == (history, 1)
    assert count(archivum, f"SELECT count(*) FROM ulduar.{history}") == 1
    other = "archive_finding" if history == "archive_check" else "archive_check"
    assert count(archivum, f"SELECT count(*) FROM ulduar.{other}") == 2  # a rule covers its own history only
    assert not partition_exists(archivum, history, ms_ago(OLD_DAYS))
    assert partition_exists(archivum, other, ms_ago(OLD_DAYS))


def test_the_histories_that_age_out_are_the_ones_the_schema_accepts(archivum: Archivum, tmp_path: Path) -> None:
    onboarded(archivum, tmp_path)
    with archivum.superuser() as su:
        row = su.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
            " WHERE conrelid = 'ulduar.history_retention_rule'::regclass AND contype = 'c'"
            " AND conname = 'history_retention_rule_history_check'"
        ).fetchone()
    assert row is not None
    assert sorted(re.findall(r"'([a-z_]+)'", row[0])) == sorted(HISTORIES)


# --- a registration and artifact retention take turns (step 4) ---

REGISTER = "INSERT INTO ulduar.archive_registration (project_id, scope, artifact_id, event_at) VALUES (%s, %s, %s, %s)"


def registration_params(config: Config, artifact_id: uuid.UUID) -> tuple[object, ...]:
    """The values of `REGISTER` for *artifact_id*, taken from its id: the artifact row is not read."""
    with open_catalog(config) as catalog:
        return catalog.project.project_id, catalog.scope, artifact_id, _ids.uuid7_time(artifact_id)


def register_by_id(config: Config, artifact_id: uuid.UUID) -> None:
    """Register *artifact_id* as the recording role does, in a transaction of its own."""
    params = registration_params(config, artifact_id)
    with open_catalog(config) as catalog:
        catalog.transaction("Registering a test object", lambda tx: tx.execute(REGISTER, params))


@contextmanager
def registration_open(config: Config, artifact_id: uuid.UUID) -> Iterator[None]:
    """A recording role's registration of *artifact_id* that stays uncommitted until the block ends."""
    assert config.archivum.dsn_env
    params = registration_params(config, artifact_id)
    with _db.open_connection(config.archivum.dsn_env, config.archivum) as conn:
        with _db.transaction(conn, config.archivum) as tx:
            tx.execute(REGISTER, params)
            yield


def test_holding_the_artifact_retention_lock_by_name_blocks_a_registration(archivum: Archivum, tmp_path: Path) -> None:
    config = onboarded(archivum, tmp_path, lock_timeout_s=30)
    [artifact] = old_artifacts(config, OLD_DAYS)
    lock = retention_lock_name(count_project_id(archivum), "artifact")
    with archivum.superuser() as holder, ThreadPoolExecutor(max_workers=1) as pool:
        holder.execute("SELECT pg_advisory_lock(hashtextextended(%s, 0))", (lock,))
        registering = pool.submit(register_by_id, config, artifact)
        wait_until_blocked(archivum)
        assert count(archivum, "SELECT count(*) FROM ulduar.archive_registration") == 0
        holder.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (lock,))
        registering.result(timeout=30)
    assert count(archivum, "SELECT count(*) FROM ulduar.archive_registration") == 1


def test_a_registration_waiting_for_artifact_retention_is_refused_once_the_artifact_is_deleted(
    archivum: Archivum, tmp_path: Path
) -> None:
    config = onboarded(archivum, tmp_path, lock_timeout_s=30)
    [artifact] = old_artifacts(config, OLD_DAYS)
    declare_history_retention(config, "alpha", "artifact", 30)
    with archivum.superuser() as holder, ThreadPoolExecutor(max_workers=2) as pool:
        with holder.transaction():
            holder.execute("LOCK TABLE ulduar.history_retention_action IN SHARE MODE")
            applying = pool.submit(apply_history_retention, config, dry_run=False)
            wait_until_blocked(archivum)  # it holds its lock, has deleted the artifact and waits to record that
            registering = pool.submit(register_by_id, config, artifact)
            wait_until_blocked(archivum, 2)  # the delete is uncommitted: only the lock keeps the registration out
        [result] = applying.result(timeout=60)
        with pytest.raises(UnknownRecordError):
            registering.result(timeout=60)
    assert result.rows == 1
    assert count(archivum, "SELECT count(*) FROM ulduar.artifact") == 0
    assert count(archivum, "SELECT count(*) FROM ulduar.archive_registration") == 0


def test_artifact_retention_waits_for_a_registration_in_progress_and_keeps_the_artifact(
    archivum: Archivum, tmp_path: Path
) -> None:
    config = onboarded(archivum, tmp_path, lock_timeout_s=30)
    [artifact] = old_artifacts(config, OLD_DAYS)
    declare_history_retention(config, "alpha", "artifact", 30)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with registration_open(config, artifact):
            applying = pool.submit(apply_history_retention, config, dry_run=False)
            wait_until_blocked(archivum)
        [result] = applying.result(timeout=60)
    assert result.rows == 0
    assert count(archivum, "SELECT count(*) FROM ulduar.artifact") == 1
    assert count(archivum, "SELECT count(*) FROM ulduar.archive_registration") == 1


def test_registrations_do_not_wait_for_each_other(archivum: Archivum, tmp_path: Path) -> None:
    config = onboarded(archivum, tmp_path, lock_timeout_s=1)
    [first, second] = old_artifacts(config, OLD_DAYS, 1)
    with registration_open(config, first):
        register_by_id(config, second)  # waiting for the first one's transaction would pass lock_timeout
    assert count(archivum, "SELECT count(*) FROM ulduar.archive_registration") == 2


def test_a_registration_kept_waiting_past_the_lock_timeout_fails_and_records_nothing(
    archivum: Archivum, tmp_path: Path
) -> None:
    config = onboarded(archivum, tmp_path, lock_timeout_s=1)
    [artifact] = old_artifacts(config, OLD_DAYS)
    lock = retention_lock_name(count_project_id(archivum), "artifact")
    with archivum.superuser() as holder:
        holder.execute("SELECT pg_advisory_lock(hashtextextended(%s, 0))", (lock,))
        with pytest.raises(ArchivumUnavailable):
            register_by_id(config, artifact)
    assert count(archivum, "SELECT count(*) FROM ulduar.archive_registration") == 0
