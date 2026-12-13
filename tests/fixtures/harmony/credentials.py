"""Explicit developer-only vault substitutes; never imported by product code."""
import os
from pathlib import Path
from opendirector_local.harmony_asset import unavailable
from opendirector_local.harmony_credentials import ALIAS


class MemoryVault:
    def __init__(self):
        self.key = None
        self.available = True
        self.creates = 0

    def read(self, alias):
        assert alias == ALIAS
        if not self.available:
            raise unavailable()
        return self.key

    def create(self, alias, key):
        assert alias == ALIAS
        if not self.available:
            raise unavailable()
        self.creates += 1
        if self.key is None:
            self.key = key
        return self.key


class FileVault:
    """Only for isolated host restarts: this file contains a test master key."""
    def __init__(self, path):
        self.path = Path(path)

    def read(self, alias):
        assert alias == ALIAS
        try:
            return self.path.read_bytes()
        except FileNotFoundError:
            return None

    def create(self, alias, key):
        assert alias == ALIAS
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            return self.read(alias)
        with os.fdopen(fd, 'wb') as file:
            file.write(key); file.flush(); os.fsync(file.fileno())
        return self.read(alias)
