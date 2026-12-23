"""Purge: an explicit, recorded removal of an object that was archived by mistake (D39).

Input: a `Config` with an `[archive]` section, the object's scope and checksum and a reason; the recording role and
the deleter credential. Output: the `DeletionOutcome` of the deletion. Sits above the one deletion protocol
(`_deletion`) and the record sweep; the facade `ulduar.hodir` re-exports it.

A purge is the one deletion nothing declared: the caller asks for it and names why (`personal_data`, `secret` or
`recorded_by_mistake`, the reasons of a redaction). It removes the object, every version of it and its manifests
(those of every registration of it, and those of the same content that no registration names, as an interrupted put
leaves one), and records an intent and an outcome with cause `purge` and the reason. The catalog's entries are
append-only and stay: redacting them is a separate, explicit call of Freya.
"""

from __future__ import annotations

import logging
from typing import NamedTuple
from uuid import UUID

from ulduar._schema import REDACTION_REASONS, check_checksum
from ulduar.config import Config, check_name
from ulduar.errors import UlduarError, UnknownRecordError
from ulduar.freya import Catalog, Connection, open_catalog
from ulduar.hodir import _archivum, _layout
from ulduar.hodir._deletion import delete_address, manifest_keys
from ulduar.hodir._layout import DeletionRecord
from ulduar.hodir._records import DeletionOutcome
from ulduar.hodir._registration import unregistered_manifests
from ulduar.hodir._store import WritingStore, open_maintenance_store
from ulduar.hodir._sync import sync_records

logger = logging.getLogger(__name__)

CAUSE = "purge"


class _Known(NamedTuple):
    """What the Archivum holds about one address: its registrations, whether one is live, its open intent."""

    artifact_ids: list[UUID]
    live: bool
    intent: DeletionRecord | None


def purge(config: Config, *, scope: str, checksum: bytes, reason: str) -> DeletionOutcome:
    """Remove the object (*scope*, *checksum*) with every version and manifest, and record why (*reason*).

    *reason* is one of Freya's `REDACTION_REASONS`. The object must be known to the project: it has a registration,
    live or not, or an open purge, or the store holds a version of it (a delete marker hides none). It goes through the
    deletion protocol with cause `purge` under the deleter credential, so an intent is committed and written to the
    store first, and a registration recorded after it (a put of the same content) cancels the purge; purge again to
    remove that too. A refused delete (the writer credential, an object lock) leaves the intent open, and purging again
    with the same *reason* resumes it; another *reason* is `UlduarError`, so a record never claims a reason it was not
    given, and so is an open intent of another cause (settle it first). An object already gone (a confirmed deletion
    after its last registration, no version in the store) is `skipped`, and nothing is recorded. A manifest of the
    scope that does not decode, or that the store refuses, is left, with a warning; one the store cannot hand over
    now (`ArchiveUnavailable`) stops the purge before anything is recorded. A manifest that a put writes after the
    purge read the strays stays if that put then dies: with the object removed, purging again is `skipped`
    (`UnknownRecordError` when the content was never registered) and `clean_incomplete` leaves it. The catalog's
    entries are untouched; redact them with `freya.redact`. Records the Archivum holds that the store lacks are copied
    to it afterwards.
    `ConfigurationError` without `[archive]` or the deleter; `ValueError` for a bad *scope*, *checksum* or *reason*,
    before any I/O; `UnknownRecordError` for a scope the project lacks or an object it does not know;
    `ArchiveFormatError`, with nothing written or recorded, for a store without a format marker, or with a foreign one.
    """
    check_name(scope, "scope")
    check_checksum(checksum)
    if reason not in REDACTION_REASONS:
        raise ValueError(f"Reason {reason!r} is not one of {', '.join(REDACTION_REASONS)}")
    short = _layout.short_checksum(checksum)
    with open_catalog(config) as catalog:
        project = catalog.project
        known = _read_known(catalog, scope, checksum)
        _, store, deleting = open_maintenance_store(config, deleting=True)
        assert deleting is not None  # asked for above
        left = deleting.version_size(_layout.object_key(project.name, scope, checksum))
        size = _size_to_purge(catalog, known, left, scope, checksum, reason)
        if known.intent is None and not known.live and left is None:
            logger.info("purge of object %s in scope %s: skipped, already gone", short, scope)
            sync_records(catalog, store)
            return DeletionOutcome(scope, checksum, size, None, "skipped", CAUSE, "the object is already gone")
        strays = _stray_manifests(catalog, store, scope, checksum)  # read ahead of the deletion's transactions
        try:
            outcome = delete_address(
                catalog,
                deleting,
                project,
                scope,
                checksum,
                size,
                cause=CAUSE,
                reason=reason,
                still_due=lambda tx: True,
                manifests=lambda tx: manifest_keys(tx, project, scope, checksum),
                strays=strays,
            )
        finally:  # a call that stops on an error still copies the records it wrote, as far as the connection allows
            sync_records(catalog, store)
    logger.info("purge of object %s in scope %s for %s: %s", short, scope, reason, outcome.stage)
    return outcome


def _read_known(catalog: Catalog, scope: str, checksum: bytes) -> _Known:
    """What the Archivum holds about the address; `UnknownRecordError` for a scope the project lacks."""
    project = catalog.project

    def read(tx: Connection) -> _Known:
        _archivum.check_scope(tx, project, scope)
        return _Known(
            _archivum.address_artifacts(tx, project.project_id, scope, checksum),
            _archivum.address_is_live(tx, project.project_id, scope, checksum),
            _archivum.find_open_intent(tx, project, scope, checksum),
        )

    short = _layout.short_checksum(checksum)
    return catalog.transaction(f"Reading what is recorded of object {short} of scope {scope}", read)


def _size_to_purge(
    catalog: Catalog,
    known: _Known,
    left: int | None,
    scope: str,
    checksum: bytes,
    reason: str,
) -> int:
    """The size the purge records: the open intent's, else the registration's, else that of the version *left*.

    `UnknownRecordError` for an address with none of the three; `UlduarError` for an intent this purge cannot resume.
    """
    short = _layout.short_checksum(checksum)
    if known.intent is not None:
        _check_resumable(known.intent, reason, short, scope)
        return known.intent.size
    if known.artifact_ids:
        return catalog.get_artifact(known.artifact_ids[0]).size
    if left is None:
        raise UnknownRecordError(f"No archived object {short} in scope {scope}")
    return left


def _stray_manifests(catalog: Catalog, store: WritingStore, scope: str, checksum: bytes) -> list[str]:
    """The keys of the manifests of this content that no registration names; one that does not decode is left."""
    return [
        found.stored.key
        for found in unregistered_manifests(catalog, store, scope, skip_unreadable=True)
        if found.manifest.checksum == checksum
    ]


def _check_resumable(intent: DeletionRecord, reason: str, short: str, scope: str) -> None:
    """`UlduarError` unless the open *intent* is a purge's with this *reason*; the protocol would settle it as is."""
    if intent.cause != CAUSE:
        raise UlduarError(
            f"Object {short} in scope {scope} has an open {intent.cause} deletion; settle it before purging the object"
        )
    if intent.reason != reason:
        raise UlduarError(
            f"Object {short} in scope {scope} has an open purge recorded with reason {intent.reason}, not {reason};"
            " purge it again with that reason"
        )
