"""The one deletion protocol: intent, its record, then delete under the address lock and record the outcome.

Input: a catalog session, a deleting store and one object (project, scope, checksum, size) with the cause of its
deletion. Output: a `DeletionOutcome`. Private: retention uses it now, the incomplete-put cleanup and the purge use it
later, so a deletion is the same protocol whatever the cause (hard rule 5, H15, D37).

Transaction 1 records the intent (or finds the open one of its own cause a failed run left) and commits; the
intent's record is then written to the store; transaction 2 takes the address lock and, when no version of the
object is left (an earlier attempt deleted it), records `confirmed`, unless a put registered the content after the
intent and the object is not due: the put overrode the deletion, so it records `cancelled` and logs an error, for the
object is missing. Else it either records `cancelled` (a later put relied on the object, or it is not due) or deletes
every version of the object and records `confirmed`. A confirmation removes the manifests of the content that no
registration names (the caller's *strays*) first, in the same transaction. The lock is held for those deletes, the
check that no version of the object is left and the outcome row only, so a put of the same content waits for the
outcome and then finds the object gone or still there, never half-deleted. From the first delete on the transaction
has no time limit, so the call budget cannot free the lock under a running delete. If the session dies during a
delete, or the store runs a request after the client gave up, a late delete can remove what a put has just written:
the missing-object rule reports an object while the intent is still open, else only a verification or a
reconciliation does.

The manifests of the registrations are deleted after the commit, best effort. One left behind names no object, which
is harmless until the same content is put again (a rebuild adopts a manifest whose object exists, so it would bring
the deleted artifact back): `clean_incomplete` deletes it once it is past the grace period. A retried put of its
artifact is refused, before it stores anything or, when the deletion commits while it runs, at its registration; so
this later delete takes no manifest a registration still needs. Refused at its registration, it has stored the object
and the manifest again: `clean_incomplete` removes them once past the grace period, a live object excepted. A
deletion that cannot finish (a version remains, the store refused, the Archivum was slow) leaves the intent open: the
next run resumes it.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from uuid import UUID

from ulduar.errors import ArchiveUnavailable, ArchivumUnavailable, IntegrityError, UlduarError
from ulduar.freya import Catalog, Connection, Project
from ulduar.hodir import _archivum, _layout
from ulduar.hodir._layout import DeletionRecord
from ulduar.hodir._records import DeletionOutcome, Stage
from ulduar.hodir._store import DeletingStore

logger = logging.getLogger(__name__)

# What `_settle` returns: the outcome row (None when nothing was recorded), the stage reached, why, and the keys of
# the registrations' manifests to delete once the outcome is committed.
_Settled = tuple[DeletionRecord | None, Stage, str | None, list[str]]


def delete_address(
    catalog: Catalog,
    store: DeletingStore,
    project: Project,
    scope: str,
    checksum: bytes,
    size: int,
    *,
    cause: str,
    rule_id: UUID | None = None,
    reason: str | None = None,
    still_due: Callable[[Connection], bool],
    manifests: Callable[[Connection], list[str]],
    strays: Sequence[str] = (),
) -> DeletionOutcome:
    """Delete the object (*scope*, *checksum*) under the protocol above; the stage reached is the outcome's.

    *still_due* is asked in transaction 1, under the address lock, unless an open intent is resumed: False records
    nothing and the outcome is `skipped`. It is asked again in transaction 2, also under the lock: False cancels the
    intent. An open intent of another *cause* is not this deletion's to resume: the outcome is `skipped` and nothing
    is recorded. *manifests* returns, in transaction 2, the keys of the manifests to remove after the commit; *strays*
    are the keys of manifests no registration names, removed in transaction 2 itself when it confirms. A store that
    cannot delete (an `ArchiveUnavailable`; an `IntegrityError` for a directory, link or special file at
    the key) or an Archivum that is too slow (an `ArchivumUnavailable`) leaves the outcome `open`, with the error as
    its detail; a failure to write the intent's record raises and deletes nothing; a failure to write an outcome's
    record or to delete a manifest after the commit is logged only.
    """
    short = _layout.short_checksum(checksum)

    def begin(tx: Connection) -> tuple[DeletionRecord | None, str]:
        _archivum.lock_address(tx, project.project_id, scope, checksum)
        intent = _archivum.find_open_intent(tx, project, scope, checksum)
        if intent is not None:
            if intent.cause != cause:
                return None, f"an open {intent.cause} deletion is pending"
            return intent, ""
        if not still_due(tx):
            return None, "the object is not due any more"
        return _archivum.insert_intent(tx, project, scope, checksum, size, cause, rule_id, reason), ""

    intent, why_not = catalog.transaction(f"Recording the intent to delete object {short} of scope {scope}", begin)
    if intent is None:
        return DeletionOutcome(scope, checksum, size, None, "skipped", cause, why_not)
    store.put_bytes_new(_layout.record_key(project.name, intent.deletion_id), intent.encode())
    try:
        recorded, stage, detail, leftovers = catalog.transaction(
            f"Deleting object {short} of scope {scope}",
            lambda tx: _settle(tx, store, project, intent, still_due, manifests, strays),
        )
    except (ArchiveUnavailable, ArchivumUnavailable, IntegrityError) as e:  # rolled back: the intent stays open
        if isinstance(e, ArchivumUnavailable):
            _require_connection(catalog, e)  # a lost connection stops the run; a timeout lets it go on
        logger.warning("deletion %s of object %s in scope %s stays open: %s", intent.deletion_id, short, scope, e)
        recorded, stage, detail, leftovers = None, "open", str(e), []
    if recorded is not None:
        _write_record(store, project, recorded)
    _delete_manifests(store, leftovers)
    return DeletionOutcome(scope, checksum, intent.size, intent.deletion_id, stage, intent.cause, detail)


def _require_connection(catalog: Catalog, error: ArchivumUnavailable) -> None:
    """Return when the catalog session answers a trivial statement; else raise *error*, the one that was caught."""
    try:
        catalog.transaction("Checking the Archivum connection", lambda tx: tx.execute("SELECT 1"))
    except UlduarError:
        raise error from None


def _settle(
    tx: Connection,
    store: DeletingStore,
    project: Project,
    intent: DeletionRecord,
    still_due: Callable[[Connection], bool],
    manifests: Callable[[Connection], list[str]],
    strays: Sequence[str],
) -> _Settled:
    """Transaction 2, under the address lock: confirm the deletion, cancel it, or delete the object and confirm it.

    No version left means a previous attempt deleted the object and failed before recording it: it is confirmed, so
    a half-done deletion does not leave registrations live without their object. The exception is a put that
    registered the object after the intent and is not due: `cancelled` and an error, the registration staying live
    until the object is put again. Such a put whose registration is due too is confirmed, with a detail and a warning.
    Otherwise nothing is deleted that is not due at the moment of
    deletion: a registration after the intent, or a *still_due* that now says no (a rule lengthened since, an intent
    resumed after the cause went away), cancels it. The deletes run without the transaction's time limits
    (`hold_lock_through_delete`). Only a confirmation removes the *strays*: a put waiting on the lock then finds its
    manifest gone and writes it again. A failed delete rolls all of this back to the open intent.
    """
    scope, checksum = intent.scope, intent.checksum
    _archivum.lock_address(tx, project.project_id, scope, checksum)
    current = _archivum.find_open_intent(tx, project, scope, checksum)
    if current is None or current.deletion_id != intent.deletion_id:
        return None, "skipped", "another run settled the intent", []
    key = _layout.object_key(project.name, scope, checksum)
    if not store.any_version_left(key):
        return _settle_missing(tx, store, project, intent, still_due, manifests, strays)
    if _archivum.registered_after(tx, project.project_id, scope, checksum, intent.recorded_at):
        outcome = _archivum.insert_outcome(tx, project, intent, "cancelled")
        return outcome, "cancelled", "a put registered the object after the intent", []
    if not still_due(tx):
        outcome = _archivum.insert_outcome(tx, project, intent, "cancelled")
        return outcome, "cancelled", "the object is not due any more", []
    _archivum.hold_lock_through_delete(tx)
    store.delete_every_version(key)
    if store.any_version_left(key):
        logger.warning(
            "deletion %s of object %s in scope %s stays open: a version remains",
            intent.deletion_id,
            _layout.short_checksum(checksum),
            scope,
        )
        return None, "open", "a version of the object remains", []
    _delete_strays(tx, store, strays)
    return _archivum.insert_outcome(tx, project, intent, "confirmed"), "confirmed", None, manifests(tx)


def _settle_missing(
    tx: Connection,
    store: DeletingStore,
    project: Project,
    intent: DeletionRecord,
    still_due: Callable[[Connection], bool],
    manifests: Callable[[Connection], list[str]],
    strays: Sequence[str],
) -> _Settled:
    """Settle an intent whose object has no version left, under the address lock (`_settle`)."""
    scope, checksum, detail = intent.scope, intent.checksum, None
    if _archivum.registered_after(tx, project.project_id, scope, checksum, intent.recorded_at):
        short = _layout.short_checksum(checksum)
        if not still_due(tx):
            detail = "a put registered the object after the intent, but the object is missing: put it again"
            logger.error(
                "deletion %s of object %s in scope %s is cancelled: %s", intent.deletion_id, short, scope, detail
            )
            return _archivum.insert_outcome(tx, project, intent, "cancelled"), "cancelled", detail, []
        detail = "the object is gone, though a put had registered it after the intent"
        logger.warning("deletion %s of object %s in scope %s: %s", intent.deletion_id, short, scope, detail)
    _delete_strays(tx, store, strays)
    return _archivum.insert_outcome(tx, project, intent, "confirmed"), "confirmed", detail, manifests(tx)


def _delete_strays(tx: Connection, store: DeletingStore, keys: Sequence[str]) -> None:
    """Delete the manifests no registration names, under the address lock of *tx*; a failure is the deletion's."""
    if keys:
        _archivum.hold_lock_through_delete(tx)
    for key in keys:
        store.delete_every_version(key)


def manifest_keys(tx: Connection, project: Project, scope: str, checksum: bytes) -> list[str]:
    """The keys of the manifests of every registration of the object, live or not."""
    return [
        _layout.manifest_key(project.name, scope, artifact_id)
        for artifact_id in _archivum.address_artifacts(tx, project.project_id, scope, checksum)
    ]


def _write_record(store: DeletingStore, project: Project, record: DeletionRecord) -> None:
    """Write the record of a committed outcome; the Archivum is the authority, so a failure is only logged."""
    try:
        store.put_bytes_new(_layout.record_key(project.name, record.deletion_id), record.encode())
    except (ArchiveUnavailable, IntegrityError) as e:
        logger.warning("the record of deletion %s was not written to the archive: %s", record.deletion_id, e)


def _delete_manifests(store: DeletingStore, keys: list[str]) -> None:
    """Delete the manifests of a confirmed deletion, best effort; `clean_incomplete` deletes one that stays."""
    for key in keys:
        try:
            store.delete_every_version(key)
        except (ArchiveUnavailable, IntegrityError) as e:
            logger.warning("the manifest %s was not deleted from the archive: %s", key, e)
