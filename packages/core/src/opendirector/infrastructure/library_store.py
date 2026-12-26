"""Content-addressed storage for the global library.

Layout (under the repository state dir, never inside any project):

    projects/.opendirector/library/index.json
    projects/.opendirector/library/blobs/<sha256>

Blobs are keyed by content hash, so the same bytes stored twice occupy one
file (invariant L6). Deleting a library item only flips its state to 'trashed';
bytes are removed only when no item references them any more (invariant L5).
"""
import hashlib
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

from filelock import FileLock, Timeout

from opendirector.domain.creation.base import Fingerprint
from opendirector.domain.creation.library import (
    LibraryIndex, LibraryItem, LibraryMediaKind, LibraryMediaMetadata,
    LibraryOrigin, LibrarySubjectSnapshot,
)
from opendirector.domain.projects import ProjectError
from opendirector.infrastructure.local_projects import child, read_json, write_json

INDEX = 'index.json'
BLOBS = 'blobs'
LOCK = 'library.lock'
MAX_ITEMS = 100000
STAGING_PREFIX = '.library-'
STAGING_SUFFIX = '.tmp'

logger = logging.getLogger(__name__)

MEDIA_BY_MIME_PREFIX = (('image/', 'image'), ('video/', 'video'), ('audio/', 'audio'))


def media_kind(mime: str, name: str = '') -> LibraryMediaKind:
    lowered = (mime or '').lower()
    for prefix, kind in MEDIA_BY_MIME_PREFIX:
        if lowered.startswith(prefix):
            return kind
    return 'file'


def fingerprint(data: bytes) -> str:
    return 'sha256:' + hashlib.sha256(data).hexdigest()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


class LibraryStore:
    """Reads and writes the global library index and its blobs."""

    def __init__(self, state_dir: Path):
        self.root = Path(state_dir) / 'library'
        self.blobs = self.root / BLOBS
        self.index_path = self.root / INDEX
        self.root.mkdir(parents=True, exist_ok=True)
        self.blobs.mkdir(parents=True, exist_ok=True)
        self.lock = FileLock(self.root / LOCK, timeout=15)
        self.maintain()

    # -- index -------------------------------------------------------------

    def read(self) -> LibraryIndex:
        if not self.index_path.exists():
            return LibraryIndex()
        return LibraryIndex.model_validate(read_json(self.index_path))

    def write(self, index: LibraryIndex) -> None:
        write_json(self.index_path, index.model_dump(mode='json'))

    class _Transaction:
        def __init__(self, store):
            self.store = store
            self.index = None

        def __enter__(self):
            self.store.lock.acquire()
            try:
                self.index = self.store.read()
            except BaseException:
                self.store.lock.release()
                raise
            return self

        def __exit__(self, kind, value, traceback):
            try:
                if kind is None:
                    self.store.write(self.index)
            finally:
                self.store.lock.release()
            return False

        def commit_partial(self):
            """Persist the in-memory index before physical cleanup runs."""
            self.store.write(self.index)

    def transaction(self):
        return self._Transaction(self)

    # -- blobs -------------------------------------------------------------

    def blob_path(self, sha: str) -> Path:
        return child(self.blobs, sha)

    def has_blob(self, sha: str) -> bool:
        return self.blob_path(sha).exists()

    def put_blob(self, data: bytes) -> str:
        writer = self.open_blob_writer()
        try:
            writer.write(data)
            return writer.commit()
        finally:
            writer.abort()

    def open_blob_writer(self) -> 'BlobWriter':
        """Stage bytes on disk so a stream never has to fit in memory."""
        return BlobWriter(self)

    def read_blob(self, sha: str) -> bytes:
        with self.open_blob(sha) as stream:
            return stream.read()

    def open_blob(self, sha: str):
        path = self.blob_path(sha)
        if not path.exists():
            raise ProjectError('库素材已丢失，请重新导入。', 410)
        return path.open('rb')

    def drop_blob(self, sha: str) -> None:
        self.blob_path(sha).unlink(missing_ok=True)

    @staticmethod
    def _staging_lock_path(path: Path) -> Path:
        return path.with_name(path.name + '.lock')

    def maintain(self) -> list[str] | None:
        """Reclaim unreferenced blobs and abandoned staging files at startup.

        The persisted index is read and collected under the library lock. Any
        failure (including an unreadable index or a held lock) fails closed so
        API startup still succeeds without deleting from uncertain state.
        """
        try:
            with self.lock:
                index = self.read()
                return self.collect(index)
        except Exception:
            logger.exception('library.maintenance.failed')
            return None

    def collect(self, index: LibraryIndex) -> list[str]:
        """Remove blob files that no item (active or trashed) still references.

        Must be called with a persisted index so a crash cannot orphan bytes.
        Also removes abandoned `.library-*.tmp` staging files and their lock
        sidecars, while keeping staging whose liveness lock is still held by a
        concurrent upload.
        """
        keep = index.referenced()
        removed = []
        with self.lock:
            entries = list(self.blobs.iterdir())
            for path in entries:
                if not path.is_file() or path.is_symlink() or path.name.startswith('.'):
                    continue
                if path.name not in keep:
                    path.unlink(missing_ok=True)
                    removed.append(path.name)
            for path in entries:
                if not path.is_file() or path.is_symlink():
                    continue
                if not (path.name.startswith(STAGING_PREFIX)
                        and path.name.endswith(STAGING_SUFFIX)):
                    continue
                lock_path = self._staging_lock_path(path)
                staging_lock = FileLock(lock_path)
                try:
                    staging_lock.acquire(timeout=0)
                except Timeout:
                    continue
                try:
                    path.unlink(missing_ok=True)
                    removed.append(path.name)
                finally:
                    try:
                        staging_lock.release()
                    finally:
                        lock_path.unlink(missing_ok=True)
            for path in entries:
                if not path.is_file() or path.is_symlink():
                    continue
                if not (path.name.startswith(STAGING_PREFIX)
                        and path.name.endswith(STAGING_SUFFIX + '.lock')):
                    continue
                temporary = path.with_name(path.name[:-len('.lock')])
                if temporary.exists():
                    continue
                staging_lock = FileLock(path)
                try:
                    staging_lock.acquire(timeout=0)
                except Timeout:
                    continue
                try:
                    staging_lock.release()
                finally:
                    path.unlink(missing_ok=True)
        return removed

    # -- item construction -------------------------------------------------

    def new_asset(self, blob: str, name: str, mime: str, origin: LibraryOrigin,
                  metadata: LibraryMediaMetadata | None = None) -> LibraryItem:
        kind = media_kind(mime, name)
        facts = metadata or LibraryMediaMetadata(mimeType=mime or 'application/octet-stream', size=0)
        return LibraryItem(
            id=uuid4(), kind='asset', name=name, createdAt=now(), blob=blob,
            mediaKind=kind, metadata=facts, origin=origin,
        )

    def new_subject(self, name: str, subject: LibrarySubjectSnapshot, origin: LibraryOrigin,
                    preview: str | None = None) -> LibraryItem:
        return LibraryItem(
            id=uuid4(), kind='subject', name=name, createdAt=now(),
            subject=subject, preview=preview, origin=origin,
        )

class BlobWriter:
    """Hash and fsync one staged blob without holding its bytes in memory."""

    def __init__(self, store: LibraryStore):
        self.store = store
        self.digest = hashlib.sha256()
        self.size = 0
        self.closed = False
        self.path = None
        self.lock_path = None
        self._staging_lock = None
        while True:
            token = uuid4().hex
            path = store.blobs / f'{STAGING_PREFIX}{token}{STAGING_SUFFIX}'
            lock_path = store._staging_lock_path(path)
            # Staging spans thread-pool calls and its final abort runs on the event loop.
            staging_lock = FileLock(lock_path, thread_local=False)
            try:
                staging_lock.acquire(timeout=0)
            except Timeout:
                continue
            try:
                fd = os.open(
                    path,
                    os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0),
                    0o600,
                )
            except FileExistsError:
                staging_lock.release()
                lock_path.unlink(missing_ok=True)
                continue
            except BaseException:
                staging_lock.release()
                lock_path.unlink(missing_ok=True)
                raise
            self.path = path
            self.lock_path = lock_path
            self._staging_lock = staging_lock
            self.stream = os.fdopen(fd, 'wb')
            break

    def write(self, data: bytes) -> None:
        if not data:
            return
        self.digest.update(data)
        self.size += len(data)
        self.stream.write(data)

    def _release_staging(self) -> None:
        staging_lock, lock_path = self._staging_lock, self.lock_path
        if staging_lock is None:
            return
        self._staging_lock = None
        try:
            if staging_lock.is_locked:
                staging_lock.release()
        finally:
            if lock_path is not None:
                try:
                    lock_path.unlink(missing_ok=True)
                except OSError:
                    pass

    def commit(self) -> str:
        self.stream.flush()
        os.fsync(self.stream.fileno())
        self.stream.close()
        self.closed = True
        sha = self.digest.hexdigest()
        path = self.store.blob_path(sha)
        if path.exists():
            self.path.unlink(missing_ok=True)
        else:
            os.replace(self.path, path)
        self._release_staging()
        return sha

    def abort(self) -> None:
        try:
            if not self.closed:
                try:
                    self.stream.close()
                finally:
                    self.closed = True
        finally:
            try:
                if self.path is not None:
                    self.path.unlink(missing_ok=True)
            finally:
                self._release_staging()
