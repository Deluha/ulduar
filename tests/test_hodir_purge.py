"""ulduar.hodir purge: the explicit, recorded removal of an object archived by mistake (H16, D39).

Runs on a real Archivum and, per backend, a real directory, an unversioned bucket and a versioned bucket of the local
object store (only the bucket cases are marked `s3`; the purge must remove every version). The D37 race injects a put
of the same content, in another thread, through a wrapper that forwards to the real deleting store (hard rule 9, H22).
"""

from __future__ import annotations

import hashlib
import itertools
import logging
import os
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from threading import Event
from typing import Any

import pytest
from psycopg.conninfo import conninfo_to_dict

from tests.conftest import (
    ARCHIVE_BACKENDS,
    ARCHIVE_SETTINGS_FIXTURES,
    Archivum,
    Fault,
    archive_config,
    count,
    digest,
    faulty_archive,
)
from ulduar import _ids
from ulduar.config import ArchiveSettings, Config
from ulduar.errors import (
    ArchiveFormatError,
    ArchiveUnavailable,
    ConfigurationError,
    UlduarError,
    UnknownRecordError,
)
from ulduar.freya import Artifact, open_catalog
from ulduar.hodir import Archive, _layout, open_archive, purge
from ulduar.hodir import _store as store_module
from ulduar.hodir._store import DeletingStore, open_store

BACKENDS = [*ARCHIVE_BACKENDS, pytest.param("s3-versioned", id="s3-versioned", marks=pytest.mark.s3)]
SETTINGS_FIXTURES = {**ARCHIVE_SETTINGS_FIXTURES, "s3-versioned": "archive_settings_s3_versioned"}
MISTAKE = b"archived by mistake"
REASON = "recorded_by_mistake"
_FILES = itertools.count()


@pytest.fixture(params=BACKENDS)
def config(request: pytest.FixtureRequest, archivum: Archivum, tmp_path: Path) -> Config:
    """An onboarded config (project `alpha`) with the archive of each backend in turn, a versioned bucket included."""
    return archive_config(archivum, tmp_path, request.getfixturevalue(SETTINGS_FIXTURES[request.param]))


# --- helpers ---


def put(config: Config, tmp_path: Path, content: bytes = MISTAKE, *, scope: str | None = None) -> Artifact:
    """Archive *content* as a new artifact in its own session."""
    path = tmp_path / f"content-{next(_FILES)}.bin"
    path.write_bytes(content)
    with open_archive(config) as session:
        return session.put_file(path, "report", scope=scope)


def purge_it(config: Config, content: bytes = MISTAKE, *, reason: str = REASON, scope: str = "default") -> Any:
    return purge(config, scope=scope, checksum=digest_of(content), reason=reason)


def digest_of(content: bytes) -> bytes:
    return hashlib.sha256(content).digest()


def store_of(config: Config) -> DeletingStore:
    assert config.archive is not None
    return open_store(config.archive, deleting=True)


def object_key_of(artifact: Artifact) -> str:
    return _layout.object_key("alpha", artifact.scope, artifact.checksum)


def manifest_key_of(artifact: Artifact) -> str:
    return _layout.manifest_key("alpha", artifact.scope, artifact.artifact_id)


def deletion_rows(archivum: Archivum) -> list[tuple[Any, ...]]:
    with archivum.superuser() as su:
        return su.execute(
            "SELECT deletion_id, stage, intent_id, cause, rule_id, scope, checksum, size_bytes, reason"
            " FROM ulduar.archive_deletion ORDER BY recorded_at, deletion_id"
        ).fetchall()


def stages(archivum: Archivum) -> list[str]:
    return [row[1] for row in deletion_rows(archivum)]


def stored_records(config: Config) -> list[_layout.DeletionRecord]:
    """Every deletion record the store holds, decoded."""
    store = store_of(config)
    found = []
    for stored in store.list("alpha/_records"):
        with store.read(stored.key) as stream:
            found.append(_layout.DeletionRecord.decode(stream.read()))
    return found


def gone(store: DeletingStore, *keys: str) -> bool:
    """True when nothing of any of the keys remains, not even a version."""
    return all(store.head(key) is None and not store.any_version_left(key) for key in keys)


class HookedStore:
    """A deleting store that forwards to a real one and runs a hook before the intent's record is written."""

    def __init__(self, store: DeletingStore, on_first_record: Callable[[], None]) -> None:
        self._store = store
        self._on_first_record: Callable[[], None] | None = on_first_record

    def __getattr__(self, name: str) -> Any:
        return getattr(self._store, name)

    def put_bytes_new(self, key: str, data: bytes) -> bool:
        if "/_records/" in key and self._on_first_record is not None:
            hook, self._on_first_record = self._on_first_record, None
            hook()
        return self._store.put_bytes_new(key, data)


class BreakingStore:
    """A deleting store that raises *error* at its *nth* delete, once, after making it (*made*) or instead of it."""

    def __init__(self, store: DeletingStore, nth: int, made: bool, error: Exception) -> None:
        self._store = store
        self._nth = nth
        self._made = made
        self._error = error
        self._deletes = 0

    def __getattr__(self, name: str) -> Any:
        return getattr(self._store, name)

    def delete_every_version(self, key: str) -> None:
        self._deletes += 1
        if self._deletes != self._nth or self._made:
            self._store.delete_every_version(key)
        if self._deletes == self._nth:
            raise self._error


class SteppedStore:
    """A deleting store that runs a test's hook after the object's delete and before the outcome's record."""

    def __init__(
        self,
        store: DeletingStore,
        *,
        after_object_delete: Callable[[], object] = lambda: None,
        before_outcome_record: Callable[[], object] = lambda: None,
    ) -> None:
        self._store = store
        self._after_object_delete = after_object_delete
        self._before_outcome_record = before_outcome_record
        self._records = 0

    def __getattr__(self, name: str) -> Any:
        return getattr(self._store, name)

    def delete_every_version(self, key: str) -> None:
        self._store.delete_every_version(key)
        if "/_objects/" in key:
            self._after_object_delete()

    def put_bytes_new(self, key: str, data: bytes) -> bool:
        if "/_records/" in key:
            self._records += 1
            if self._records == 2:  # the first is the intent's
                self._before_outcome_record()
        return self._store.put_bytes_new(key, data)


def wrap_deleting(monkeypatch: pytest.MonkeyPatch, wrap: Callable[[DeletingStore], Any]) -> None:
    """Hand a maintenance call its deleting store wrapped by *wrap*."""

    def opened(settings: ArchiveSettings, *, deleting: bool = False) -> Any:
        return wrap(open_store(settings, deleting=True)) if deleting else open_store(settings)

    monkeypatch.setattr(store_module, "open_store", opened)


def interrupted_put(config: Config, tmp_path: Path, content: bytes = MISTAKE) -> str:
    """The key of the manifest a put of *content* leaves when it stops before recording its artifact."""
    with open_archive(config):
        pass
    record_id = _ids.uuid7()
    path = tmp_path / f"content-{next(_FILES)}.bin"
    path.write_bytes(content)
    with faulty_archive(config, method="put_bytes_new") as (session, _), pytest.raises(Fault):
        session.put_file(path, "report", record_id=record_id)
    return _layout.manifest_key("alpha", "default", record_id)


class UntouchedStore:
    """A store that fails the test on any call: what a refused request must never reach."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"the store was called: {name}")


# --- what a purge removes and records ---


def test_a_purge_removes_the_object_every_version_and_the_manifest_and_records_both_stages(
    config: Config, archivum: Archivum, tmp_path: Path
) -> None:
    mistake = put(config, tmp_path)
    keep = put(config, tmp_path, b"keep this")
    outcome = purge_it(config)
    assert (outcome.stage, outcome.cause, outcome.detail, outcome.scope) == ("confirmed", "purge", None, "default")
    assert (outcome.checksum, outcome.size) == (mistake.checksum, mistake.size)
    store = store_of(config)
    assert gone(store, object_key_of(mistake), manifest_key_of(mistake))
    assert store.head(object_key_of(keep)) is not None and store.head(manifest_key_of(keep)) is not None
    intent, confirmed = deletion_rows(archivum)
    assert (intent[1], intent[2], confirmed[1], confirmed[2]) == ("intent", None, "confirmed", intent[0])
    for row in (intent, confirmed):
        assert (row[3], row[4], row[5], row[6], row[7], row[8]) == (
            "purge",
            None,
            "default",
            mistake.checksum,
            mistake.size,
            REASON,
        )
    records = sorted(stored_records(config), key=lambda record: record.deletion_id)
    assert [(r.stage, r.cause, r.reason) for r in records] == [
        ("intent", "purge", REASON),
        ("confirmed", "purge", REASON),
    ]
    assert outcome.deletion_id == intent[0]
    with open_archive(config) as session:
        with pytest.raises(UnknownRecordError, match="is not in the archive"):
            session.get(mistake, tmp_path / "gone")
        session.get(keep, tmp_path / "kept")
        assert not [f for f in session.reconcile().findings if f.checksum == mistake.checksum]
    assert count(archivum, "SELECT count(*) FROM ulduar.artifact WHERE artifact_id = %s", mistake.artifact_id) == 1


def test_an_object_registered_twice_is_purged_for_both_artifacts(
    config: Config, archivum: Archivum, tmp_path: Path
) -> None:
    first, second = put(config, tmp_path), put(config, tmp_path)
    assert first.artifact_id != second.artifact_id and first.checksum == second.checksum
    outcome = purge_it(config)
    assert outcome.stage == "confirmed"
    assert gone(store_of(config), object_key_of(first), manifest_key_of(first), manifest_key_of(second))
    assert stages(archivum) == ["intent", "confirmed"]
    with open_archive(config) as session:
        for artifact in (first, second):
            with pytest.raises(UnknownRecordError):
                session.get(artifact, tmp_path / f"gone-{artifact.artifact_id}")


def test_an_object_in_the_store_that_no_registration_names_is_purged(
    config: Config, archivum: Archivum, tmp_path: Path
) -> None:
    key = _layout.object_key("alpha", "default", digest_of(MISTAKE))
    assert config.archive is not None
    with open_archive(config):
        pass
    assert open_store(config.archive).put_bytes_new(key, MISTAKE)
    outcome = purge_it(config)
    assert (outcome.stage, outcome.size) == ("confirmed", len(MISTAKE))
    assert gone(store_of(config), key)
    assert stages(archivum) == ["intent", "confirmed"]


# --- what is refused ---


def test_an_address_the_project_does_not_know_is_refused(config: Config, archivum: Archivum, tmp_path: Path) -> None:
    put(config, tmp_path, b"something else")
    short = _layout.short_checksum(digest_of(MISTAKE))
    with pytest.raises(UnknownRecordError, match=f"No archived object {short} in scope default"):
        purge_it(config)
    assert stages(archivum) == []


@pytest.mark.parametrize(
    ("arguments", "error", "message"),
    [
        ({"reason": "because"}, ValueError, "personal_data, secret, recorded_by_mistake"),
        ({"checksum": b"short"}, ValueError, "SHA-256 digest of 32 bytes, got 5 bytes"),
        ({"checksum": "text"}, ValueError, "got a str"),
        ({"scope": "Not A Name!"}, ValueError, "scope"),
        ({"scope": "other"}, UnknownRecordError, "Scope other is not onboarded"),
    ],
)
def test_a_bad_argument_is_refused_before_any_store_call(
    config: Config,
    archivum: Archivum,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    arguments: dict[str, Any],
    error: type[Exception],
    message: str,
) -> None:
    put(config, tmp_path)
    monkeypatch.setattr(store_module, "open_store", lambda settings, *, deleting=False: UntouchedStore())
    given: dict[str, Any] = {"scope": "default", "checksum": digest_of(MISTAKE), "reason": REASON} | arguments
    with pytest.raises(error, match=message):
        purge(config, **given)
    assert stages(archivum) == []


def test_a_purge_against_a_store_without_a_marker_is_refused_and_records_nothing(
    config: Config, archivum: Archivum, tmp_path: Path
) -> None:
    kept = put(config, tmp_path)
    assert config.archive is not None
    wrong = replace(config, archive=replace(config.archive, prefix="elsewhere"))
    with pytest.raises(ArchiveFormatError, match="holds no format marker"):
        purge_it(wrong)
    assert stages(archivum) == []
    assert list(store_of(wrong).list("")) == []
    assert store_of(config).head(object_key_of(kept)) is not None


def test_a_config_without_an_archive_is_refused(config: Config) -> None:
    with pytest.raises(ConfigurationError, match="archive"):
        purge(replace(config, archive=None), scope="default", checksum=digest("x"), reason=REASON)


def test_a_purge_of_an_object_already_purged_is_skipped_and_records_nothing(
    config: Config, archivum: Archivum, tmp_path: Path
) -> None:
    put(config, tmp_path)
    assert purge_it(config).stage == "confirmed"
    again = purge_it(config)
    assert (again.stage, again.deletion_id, again.cause) == ("skipped", None, "purge")
    assert again.detail is not None and "already gone" in again.detail
    assert stages(archivum) == ["intent", "confirmed"]
    assert len(stored_records(config)) == 2


# --- an object that cannot be deleted stays an open intent ---


def test_the_writer_credential_leaves_the_intent_open_and_the_deleter_resumes_it_with_the_same_reason(
    archive_settings_s3: ArchiveSettings, archivum: Archivum, tmp_path: Path
) -> None:
    config = archive_config(archivum, tmp_path, archive_settings_s3)
    mistake = put(config, tmp_path)
    assert archive_settings_s3.writer is not None
    as_writer = replace(config, archive=replace(archive_settings_s3, deleter=archive_settings_s3.writer))
    opened = purge_it(as_writer)
    assert opened.stage == "open" and opened.detail is not None and "AccessDenied" in opened.detail
    assert store_of(config).head(object_key_of(mistake)) is not None
    assert stages(archivum) == ["intent"]
    assert [record.stage for record in stored_records(config)] == ["intent"]
    with pytest.raises(UlduarError, match=rf"reason {REASON}, not personal_data"):
        purge_it(config, reason="personal_data")
    assert stages(archivum) == ["intent"]
    assert store_of(config).head(object_key_of(mistake)) is not None
    done = purge_it(config)
    assert (done.stage, done.deletion_id) == ("confirmed", opened.deletion_id)
    assert stages(archivum) == ["intent", "confirmed"]
    assert gone(store_of(config), object_key_of(mistake), manifest_key_of(mistake))
    assert {row[8] for row in deletion_rows(archivum)} == {REASON}


def test_an_open_intent_of_another_cause_is_not_settled_as_a_purge(
    config: Config, archivum: Archivum, tmp_path: Path
) -> None:
    mistake = put(config, tmp_path)
    deletion_id = _ids.uuid7()
    with archivum.superuser() as su:
        su.execute(
            "INSERT INTO ulduar.archive_deletion (project_id, deletion_id, event_at, scope, checksum, size_bytes,"
            " stage, cause) SELECT project_id, %s, %s, 'default', %s, %s, 'intent', 'incomplete_put'"
            " FROM ulduar.project WHERE name = 'alpha'",
            (deletion_id, _ids.uuid7_time(deletion_id), mistake.checksum, mistake.size),
        )
    with pytest.raises(UlduarError, match="open incomplete_put deletion"):
        purge_it(config)
    assert stages(archivum) == ["intent"]
    assert store_of(config).head(object_key_of(mistake)) is not None


# --- a purge against a put of the same content (D37) ---


def test_a_put_between_the_intent_and_the_deletion_cancels_the_purge_and_a_second_purge_removes_it(
    config: Config, archivum: Archivum, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = put(config, tmp_path)
    stray = interrupted_put(config, tmp_path)
    with ThreadPoolExecutor(max_workers=1) as pool:
        racing: list[Artifact] = []

        def put_the_same() -> None:
            racing.append(pool.submit(put, config, tmp_path).result(timeout=30))

        monkeypatch.setattr(
            store_module,
            "open_store",
            lambda settings, *, deleting=False: HookedStore(open_store(settings, deleting=deleting), put_the_same),
        )
        outcome = purge_it(config)
    assert outcome.stage == "cancelled" and outcome.detail is not None
    assert store_of(config).head(object_key_of(old)) is not None
    assert store_of(config).head(stray) is not None
    assert stages(archivum) == ["intent", "cancelled"]
    with open_archive(config) as session:
        session.get(racing[0], tmp_path / "new")
        session.get(old, tmp_path / "old")
    monkeypatch.setattr(store_module, "open_store", open_store)
    second = purge_it(config)
    assert second.stage == "confirmed" and second.deletion_id != outcome.deletion_id
    assert gone(store_of(config), object_key_of(old), manifest_key_of(old), manifest_key_of(racing[0]), stray)
    assert stages(archivum) == ["intent", "cancelled", "intent", "confirmed"]


# --- secrets ---


def test_no_credential_appears_in_the_log_records_of_a_purge(
    config: Config, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    assert config.archive is not None
    names = [config.archivum.dsn_env, config.archivum.ledger_dsn_env]
    for credential in (config.archive.writer, config.archive.deleter):
        names += [] if credential is None else [credential.access_key_env, credential.secret_key_env]
    secrets = [os.environ[name] for name in names if name]
    secrets += [conninfo_to_dict(dsn)["password"] for dsn in secrets[:2]]  # the connection strings come first
    assert all(secrets)
    mistake = put(config, tmp_path)
    caplog.set_level(logging.DEBUG, logger="ulduar")
    purge_it(config)
    records = [r for r in caplog.records if r.name.startswith("ulduar")]
    messages = [r.getMessage() for r in records if r.name == "ulduar.hodir._purge"]
    short = _layout.short_checksum(mistake.checksum)
    assert messages == [f"purge of object {short} in scope default for {REASON}: confirmed"]
    text = "\n".join(f"{r.getMessage()} {r.exc_text or ''} {r.args}" for r in records)
    assert not [secret for secret in secrets if secret in text]


def test_an_unregistered_object_deleted_before_its_outcome_was_recorded_is_confirmed_by_the_next_purge(
    config: Config, archivum: Archivum, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = _layout.object_key("alpha", "default", digest_of(MISTAKE))
    assert config.archive is not None
    with open_archive(config):
        pass
    assert open_store(config.archive).put_bytes_new(key, MISTAKE)
    lost = ArchiveUnavailable("injected after the delete")
    wrap_deleting(monkeypatch, lambda store: BreakingStore(store, 1, True, lost))
    opened = purge_it(config)
    assert opened.stage == "open" and gone(store_of(config), key)
    monkeypatch.setattr(store_module, "open_store", open_store)
    done = purge_it(config)
    assert (done.stage, done.deletion_id, done.size) == ("confirmed", opened.deletion_id, len(MISTAKE))
    assert stages(archivum) == ["intent", "confirmed"]


# --- what a delete marker hides, and the manifests no registration names ---


def hide(config: Config, client: Any, key: str) -> None:
    """A delete marker over *key*, as another program's plain delete leaves one in a versioned bucket."""
    assert config.archive is not None and config.archive.bucket is not None
    client.delete_object(Bucket=config.archive.bucket, Key=f"{config.archive.prefix}/{key}")
    assert store_of(config).head(key) is None and store_of(config).any_version_left(key)


def test_a_delete_marker_does_not_hide_an_unregistered_object_from_a_purge(
    archive_settings_s3_versioned: ArchiveSettings, archivum: Archivum, tmp_path: Path, s3_client: Any
) -> None:
    config = archive_config(archivum, tmp_path, archive_settings_s3_versioned)
    key = _layout.object_key("alpha", "default", digest_of(MISTAKE))
    with open_archive(config):
        pass
    assert config.archive is not None and config.archive.bucket is not None
    assert open_store(config.archive).put_bytes_new(key, MISTAKE)
    s3_client.put_object(Bucket=config.archive.bucket, Key=f"{config.archive.prefix}/{key}", Body=b"newer")
    hide(config, s3_client, key)
    outcome = purge_it(config)
    assert (outcome.stage, outcome.size) == ("confirmed", len(b"newer"))  # the newest version that is left
    assert gone(store_of(config), key)
    assert stages(archivum) == ["intent", "confirmed"]


def test_a_delete_marker_does_not_make_a_purge_skip_an_object_already_deleted_once(
    archive_settings_s3_versioned: ArchiveSettings, archivum: Archivum, tmp_path: Path, s3_client: Any
) -> None:
    config = archive_config(archivum, tmp_path, archive_settings_s3_versioned)
    mistake = put(config, tmp_path)
    assert purge_it(config).stage == "confirmed"
    assert config.archive is not None
    assert open_store(config.archive).put_bytes_new(object_key_of(mistake), MISTAKE)  # came back, unregistered
    hide(config, s3_client, object_key_of(mistake))
    again = purge_it(config)
    assert again.stage == "confirmed"
    assert gone(store_of(config), object_key_of(mistake))


def test_a_purge_removes_the_manifest_an_interrupted_put_left_and_no_other(
    config: Config, archivum: Archivum, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    registered = put(config, tmp_path)
    stray_key, other_key = (interrupted_put(config, tmp_path, content) for content in (MISTAKE, b"keep this"))
    unreadable = _layout.manifest_key("alpha", "default", _ids.uuid7())
    assert store_of(config).put_bytes_new(unreadable, b"not-a-manifest-secret-text")
    outcome = purge_it(config)
    assert outcome.stage == "confirmed"
    store = store_of(config)
    assert gone(store, object_key_of(registered), manifest_key_of(registered), stray_key)
    assert store.head(other_key) is not None
    assert store.head(unreadable) is not None
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any(unreadable in warning for warning in warnings)
    assert "secret-text" not in caplog.text


class AfterManifestStore:
    """A writing store that runs a test's hook once, right after a put has written its manifest."""

    def __init__(self, store: Any, hook: Callable[[], None]) -> None:
        self._store = store
        self._hook: Callable[[], None] | None = hook

    def __getattr__(self, name: str) -> Any:
        return getattr(self._store, name)

    def put_bytes_new(self, key: str, data: bytes) -> bool:
        written = self._store.put_bytes_new(key, data)
        if "/_manifests/" in key and self._hook is not None:
            hook, self._hook = self._hook, None
            hook()
        return written


@pytest.mark.parametrize("archived_again", [False, True], ids=["purged", "purged and archived again"])
def test_a_put_that_a_purge_overtakes_writes_its_manifest_again(
    config: Config, archivum: Archivum, tmp_path: Path, archived_again: bool
) -> None:
    with open_archive(config):
        pass
    path = tmp_path / "overtaken.bin"
    path.write_bytes(MISTAKE)
    purged: list[str] = []

    def overtake() -> None:
        purged.append(purge_it(config).stage)
        if archived_again:  # the object is back when the put registers, its manifest is not
            put(config, tmp_path)

    assert config.archive is not None
    with open_catalog(config) as catalog:
        store = AfterManifestStore(open_store(config.archive), overtake)
        artifact = Archive(catalog, store, config.archive).put_file(path, "report")  # type: ignore[arg-type]
    assert purged == ["confirmed"]
    assert store_of(config).head(object_key_of(artifact)) is not None
    assert store_of(config).head(manifest_key_of(artifact)) is not None


def test_a_put_waiting_for_the_purge_of_its_content_keeps_its_manifest(
    config: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with open_archive(config):
        pass
    path = tmp_path / "overtaken.bin"
    path.write_bytes(MISTAKE)
    wrote, deleted, put_done = Event(), Event(), Event()

    def pause_put() -> None:
        wrote.set()
        assert deleted.wait(60)  # the purge holds the address lock: the put's registration queues behind it

    def overtaken() -> Artifact:
        assert config.archive is not None
        try:
            with open_catalog(config) as catalog:
                store = AfterManifestStore(open_store(config.archive), pause_put)
                return Archive(catalog, store, config.archive).put_file(path, "report")  # type: ignore[arg-type]
        finally:
            put_done.set()

    def wait_for_the_put() -> None:
        assert put_done.wait(60)  # after the commit, so the put has registered before the purge goes on

    wrap_deleting(
        monkeypatch,
        lambda store: SteppedStore(store, after_object_delete=deleted.set, before_outcome_record=wait_for_the_put),
    )
    with ThreadPoolExecutor(max_workers=1) as pool:
        putting = pool.submit(overtaken)
        assert wrote.wait(60)
        assert purge_it(config).stage == "confirmed"
        artifact = putting.result(timeout=60)
    assert store_of(config).head(object_key_of(artifact)) is not None
    assert store_of(config).head(manifest_key_of(artifact)) is not None


class AfterManifestReadStore:
    """A writing store that runs a test's hook once, right after a manifest has been read."""

    def __init__(self, store: Any, hook: Callable[[], None]) -> None:
        self._store = store
        self._hook: Callable[[], None] | None = hook

    def __getattr__(self, name: str) -> Any:
        return getattr(self._store, name)

    @contextmanager
    def read(self, key: str) -> Iterator[Any]:
        with self._store.read(key) as stream:
            yield stream
        if "/_manifests/" in key and self._hook is not None:
            hook, self._hook = self._hook, None
            hook()


def test_a_manifest_a_purge_removed_while_a_rebuild_held_it_is_not_adopted(
    config: Config, archivum: Archivum, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    interrupted_put(config, tmp_path)
    others: list[Artifact] = []

    def purge_and_archive_again() -> None:
        assert purge_it(config).stage == "confirmed"
        others.append(put(config, tmp_path))

    assert config.archive is not None
    with open_catalog(config) as catalog:
        store = AfterManifestReadStore(open_store(config.archive), purge_and_archive_again)
        rebuilt = Archive(catalog, store, config.archive).rebuild()  # type: ignore[arg-type]
    assert rebuilt.adopted == () and len(others) == 1
    assert count(archivum, "SELECT count(*) FROM ulduar.artifact") == 1  # the later put's, none from the manifest
    assert any("was not adopted" in record.getMessage() for record in caplog.records)


class UnreachableManifestStore:
    """A store that cannot hand over a manifest, as one that is unreachable for a while."""

    def __init__(self, store: Any) -> None:
        self._store = store

    def __getattr__(self, name: str) -> Any:
        return getattr(self._store, name)

    def read(self, key: str) -> Any:
        if "/_manifests/" in key:
            raise ArchiveUnavailable("injected")
        return self._store.read(key)


def test_a_manifest_the_store_cannot_hand_over_stops_a_purge_before_anything_is_recorded(
    config: Config, archivum: Archivum, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stray = interrupted_put(config, tmp_path)
    key = _layout.object_key("alpha", "default", digest_of(MISTAKE))

    wrap_deleting(monkeypatch, UnreachableManifestStore)  # a purge reads and deletes through the one deleting store
    with pytest.raises(ArchiveUnavailable, match="injected"):
        purge_it(config)
    assert deletion_rows(archivum) == [] and stored_records(config) == []
    assert store_of(config).head(key) is not None and store_of(config).head(stray) is not None
    monkeypatch.setattr(store_module, "open_store", open_store)
    assert purge_it(config).stage == "confirmed"
    assert gone(store_of(config), key, stray)


# --- a purge that stops while it removes the manifests no registration names ---


@pytest.mark.parametrize(
    ("nth", "made", "left"),
    [
        pytest.param(2, False, 2, id="at the first manifest"),
        pytest.param(3, False, 1, id="between the manifests"),
    ],
)
def test_a_purge_that_fails_among_its_deletes_stays_open_and_resumes(
    config: Config,
    archivum: Archivum,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    nth: int,
    made: bool,
    left: int,
) -> None:
    strays = [interrupted_put(config, tmp_path) for _ in range(2)]
    key = _layout.object_key("alpha", "default", digest_of(MISTAKE))
    wrap_deleting(monkeypatch, lambda store: BreakingStore(store, nth, made, ArchiveUnavailable("injected")))
    opened = purge_it(config)
    assert opened.stage == "open" and gone(store_of(config), key)
    assert sum(store_of(config).head(stray) is not None for stray in strays) == left
    assert stages(archivum) == ["intent"]
    monkeypatch.setattr(store_module, "open_store", open_store)
    done = purge_it(config)  # the object is already gone: the resumed purge still removes the manifests
    assert (done.stage, done.deletion_id) == ("confirmed", opened.deletion_id)
    assert gone(store_of(config), key, *strays)
    assert stages(archivum) == ["intent", "confirmed"]


def die() -> None:
    raise Fault("the process dies here")


@pytest.mark.parametrize(
    ("wrap", "recorded", "again"),
    [
        pytest.param(
            lambda store: BreakingStore(store, 3, True, Fault("the process dies here")),
            ["intent"],
            "confirmed",
            id="before the commit",
        ),
        pytest.param(
            lambda store: SteppedStore(store, before_outcome_record=die),
            ["intent", "confirmed"],
            "skipped",
            id="after the commit",
        ),
    ],
)
def test_a_purge_that_dies_around_its_commit_leaves_no_manifest_behind(
    config: Config,
    archivum: Archivum,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    wrap: Callable[[DeletingStore], Any],
    recorded: list[str],
    again: str,
) -> None:
    key = object_key_of(put(config, tmp_path))
    strays = [interrupted_put(config, tmp_path) for _ in range(2)]
    wrap_deleting(monkeypatch, wrap)
    with pytest.raises(Fault):
        purge_it(config)
    assert stages(archivum) == recorded
    assert gone(store_of(config), key, *strays)
    monkeypatch.setattr(store_module, "open_store", open_store)
    assert purge_it(config).stage == again
    assert stages(archivum) == ["intent", "confirmed"]
