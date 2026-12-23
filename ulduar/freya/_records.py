"""What Freya's catalog and lineage modules share: their frozen records and the partition retry.

Private: the facade re-exports the records, a consumer never imports this module. The records sit here, below the
catalog and lineage modules, so neither imports the other to build one; the history records sit in `history`. The
schema's names, vocabularies and validators are in `ulduar._schema`.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, TypeVar
from uuid import UUID

import psycopg
from psycopg import sql

from ulduar import _db
from ulduar._schema import Connection, qualified
from ulduar.config import ArchivumSettings

logger = logging.getLogger(__name__)

# `INSERT` into a partitioned table whose month has no partition: check_violation, and no constraint is named.
_CHECK_VIOLATION = "23514"
# How often the missing partitions are created and the insert run again before the failure is the caller's.
_PARTITION_ROUNDS = 3

Result = TypeVar("Result")


@dataclass(frozen=True, slots=True)
class Project:
    """A project of the Archivum, as the configuration names it."""

    project_id: UUID
    name: str


@dataclass(frozen=True, slots=True)
class NodeRef:
    """A lineage node: an artifact or a dataset, by id."""

    kind: Literal["artifact", "dataset"]
    id: UUID


@dataclass(frozen=True, slots=True)
class Dataset:
    """A dataset, identified by project, scope, namespace and name; `event_at` is the time inside its id."""

    dataset_id: UUID
    project_id: UUID
    scope: str
    namespace: str
    name: str
    event_at: datetime
    recorded_at: datetime

    @property
    def ref(self) -> NodeRef:
        return NodeRef("dataset", self.dataset_id)


@dataclass(frozen=True, slots=True)
class Artifact:
    """An archived object's catalog entry: SHA-256 checksum, size, kind, origin and the dataset it belongs to."""

    artifact_id: UUID
    project_id: UUID
    scope: str
    kind: str
    checksum: bytes
    size: int
    origin: str | None
    dataset_id: UUID | None
    event_at: datetime
    recorded_at: datetime

    @property
    def ref(self) -> NodeRef:
        return NodeRef("artifact", self.artifact_id)


@dataclass(frozen=True, slots=True)
class LineageEdge:
    """A recorded fact: *child* was derived from *parent*, optionally by the run *run_id*."""

    edge_id: UUID
    child: NodeRef
    parent: NodeRef
    run_id: UUID | None
    event_at: datetime
    recorded_at: datetime


@dataclass(frozen=True, slots=True)
class LineageNode:
    """A node reached by a lineage walk, *depth* edges from the node it started at (at least 1)."""

    ref: NodeRef
    depth: int


def _is_missing_partition(error: psycopg.Error) -> bool:
    return error.sqlstate == _CHECK_VIOLATION and error.diag.constraint_name is None


def _budget_left(deadline: float, settings: ArchivumSettings) -> float:
    """The seconds left until *deadline*; past it, the error a transaction over the budget raises.

    A driver error, so the caller's `_db.translated` words it and makes it `ArchivumUnavailable`.
    """
    left = deadline - time.monotonic()
    if left <= 0:
        raise psycopg.errors.TransactionTimeout(f"the call budget of {settings.call_budget_s} s is used up")
    return left


def _create_partitions(
    conn: Connection, settings: ArchivumSettings, event_ats: Sequence[datetime], budget_left_s: float
) -> None:
    """Create the missing partitions of every month of *event_ats*, in one transaction."""
    months = {(moment.year, moment.month): moment for moment in (at.astimezone(UTC) for at in event_ats)}
    made: dict[tuple[int, int], int] = {}
    with _db.transaction(conn, settings, budget_left_s=budget_left_s) as tx:
        for key, moment in months.items():
            row = tx.execute(sql.SQL("SELECT {}(%s, 0)").format(qualified("ensure_partitions")), (moment,)).fetchone()
            assert row is not None
            made[key] = row[0]
    for (year, month), partitions in made.items():
        if partitions > 0:
            logger.info("created %d time partition(s) for %04d-%02d", partitions, year, month)


def insert_with_partition_retry(
    conn: Connection, settings: ArchivumSettings, event_ats: Sequence[datetime], insert: Callable[[Connection], Result]
) -> Result:
    """Run *insert* in a transaction; while a month it writes to has no partition, create them and run it again.

    A retention run may drop a new, still empty partition before the insert reaches it, so up to
    `_PARTITION_ROUNDS` rounds of creating and inserting follow the first attempt. All of them share one
    `call_budget_s`. *insert* must be safe to run again (the same ids, or idempotent): a failed transaction
    keeps nothing.
    """
    deadline = time.monotonic() + settings.call_budget_s
    rounds = 0
    while True:
        try:
            with _db.transaction(conn, settings, budget_left_s=_budget_left(deadline, settings)) as tx:
                return insert(tx)
        except psycopg.Error as e:
            if rounds == _PARTITION_ROUNDS or not _is_missing_partition(e):
                raise
        rounds += 1
        _create_partitions(conn, settings, event_ats, _budget_left(deadline, settings))
