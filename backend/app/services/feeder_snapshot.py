"""Crash-safe publication for the feeder CSV and its verification sidecar."""

from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .providers.csv_provider import MAX_CSV_BYTES


def live_meta_path(csv_path: Path) -> Path:
    return csv_path.with_suffix(".meta.json")


def _journal_path(csv_path: Path) -> Path:
    return csv_path.with_suffix(".pending.json")


def _read_bytes(path: Path, limit: int) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Feeder snapshot file exceeds its size limit")
    return data


def _read_metadata(path: Path, limit: int) -> dict:
    meta = json.loads(_read_bytes(path, limit).decode("utf-8"))
    if not isinstance(meta, dict):
        raise ValueError("Feeder snapshot metadata must be an object")
    return meta


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_pair(csv_path: Path) -> tuple[bytes, dict, bool] | None:
    try:
        meta = _read_metadata(live_meta_path(csv_path), 16_384)
        data = _read_bytes(csv_path, MAX_CSV_BYTES)
        digest = _digest(data)
        if meta.get("sha256") == digest:
            return data, meta, False

        # The only incomplete publication state has the old sidecar and the
        # exact new CSV. The journal holds the old bytes until the commit.
        pending = _read_metadata(_journal_path(csv_path), 6 * MAX_CSV_BYTES + 32_768)
        previous = pending.get("previous_csv")
        if (
            pending.get("next_sha256") == digest
            and pending.get("previous_meta") == meta
            and isinstance(previous, str)
        ):
            old_data = previous.encode("utf-8")
            if len(old_data) <= MAX_CSV_BYTES and meta.get("sha256") == _digest(old_data):
                return old_data, meta, True
    except (OSError, ValueError, RecursionError):
        pass
    return None


def read_snapshot(csv_path: Path) -> tuple[bytes, dict] | None:
    try:
        with _publication_lock(csv_path, mode="rb"):
            pair = _read_pair(csv_path)
    except OSError:
        # Legacy/read-only copies can omit the lock file. Retry if the
        # first read happened to coincide with its first publication.
        pair = _read_pair(csv_path)
        if pair is None:
            pair = _read_pair(csv_path)
    return pair[:2] if pair is not None else None


@contextmanager
def _publication_lock(csv_path: Path, *, mode: str = "a+b"):
    with csv_path.with_suffix(".lock").open(mode) as lock:
        if os.name == "nt":
            import msvcrt

            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        yield  # Closing the descriptor releases the lock, including on error.


def _sync_directory(directory: Path) -> None:
    if os.name != "nt":
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _atomic_write(path: Path, data: bytes) -> None:
    with NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as pending:
        temp_path = Path(pending.name)
        try:
            pending.write(data)
            pending.flush()
            os.fsync(pending.fileno())
            pending.close()
            temp_path.replace(path)
            _sync_directory(path.parent)
        finally:
            pending.close()
            temp_path.unlink(missing_ok=True)


def _json_bytes(meta: dict) -> bytes:
    return (json.dumps(meta, indent=2) + "\n").encode("utf-8")


def _order(meta: dict) -> tuple[datetime, datetime] | None:
    try:
        start = datetime.fromisoformat(meta.get("window_start", meta.get("start")))
        fetched_at = datetime.fromisoformat(meta["fetched_at"])
        if start.tzinfo is not None and fetched_at.tzinfo is not None:
            return start, fetched_at
    except (KeyError, TypeError, ValueError):
        pass
    return None


def publish_snapshot(csv_path: Path, data: bytes, meta: dict) -> bool:
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    journal = _journal_path(csv_path)
    next_sha = _digest(data)
    with _publication_lock(csv_path):
        previous = _read_pair(csv_path)
        previous_csv = None
        if previous is not None:
            old_data, old_meta, interrupted = previous
            if interrupted:
                _atomic_write(csv_path, old_data)
            old_order = _order(old_meta)
            new_order = _order(meta)
            if old_order is not None and new_order is not None and old_order > new_order:
                return False
            try:
                previous_csv = old_data.decode("utf-8")
            except UnicodeError:
                pass
        if previous_csv is not None and old_meta["sha256"] != next_sha:
            _atomic_write(journal, _json_bytes({
                "previous_csv": previous_csv,
                "previous_meta": old_meta,
                "next_sha256": next_sha,
            }))
        else:
            journal.unlink(missing_ok=True)
            _sync_directory(csv_path.parent)
        _atomic_write(csv_path, data)
        _atomic_write(live_meta_path(csv_path), _json_bytes({**meta, "sha256": next_sha}))
        journal.unlink(missing_ok=True)
        _sync_directory(csv_path.parent)
    return True
