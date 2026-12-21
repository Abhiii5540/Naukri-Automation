"""Small private objects with create-only and version-checked writes.

Version zero means missing. Use expected=0 to claim a run or application,
the value returned by get to update it, or None for an unconditional write.
All local writers must use this store on the same local filesystem.
"""

import os
import re
import tempfile
from contextlib import contextmanager
from pathlib import Path


class Conflict(RuntimeError):
    """Another writer already created or changed the object."""


def _parts(key: str) -> list[str]:
    parts = key.split("/")
    for part in parts:
        if (not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", part)
                or part.endswith(".")
                or re.fullmatch(r"con|prn|aux|nul|com[0-9]|lpt[0-9]", part.split(".")[0], re.I)):
            raise ValueError("Invalid storage key")
    return parts


def _validate_write(data: bytes, expected: int | None) -> None:
    if not isinstance(data, bytes):
        raise TypeError("Storage values must be bytes")
    if expected is not None and (type(expected) is not int or expected < 0):
        raise ValueError("Invalid expected generation")


class LocalStore:
    """Store raw files privately. The modification time is the local version."""

    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)

    @contextmanager
    def _locked(self, key: str):
        # A single advisory lock covers check + replace and keeps Windows
        # readers from holding an open file while another worker replaces it.
        path = self.root.joinpath(*_parts(key))
        lock = self.root / ".store.lock"
        if lock.is_symlink():
            raise ValueError("Unsafe storage lock")
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(lock, flags, 0o600), "r+b") as handle:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                if path.resolve() != path or path.is_symlink():
                    raise ValueError("Unsafe storage path")
                yield path
            finally:
                if os.name == "nt":
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(handle, fcntl.LOCK_UN)

    def get(self, key: str) -> tuple[bytes, int]:
        with self._locked(key) as path:
            try:
                stream = path.open("rb")
            except FileNotFoundError:
                return b"", 0
            with stream:
                version = os.fstat(stream.fileno()).st_mtime_ns
                if version <= 0:
                    raise RuntimeError("Invalid file timestamp")
                return stream.read(), version

    def put(self, key: str, data: bytes, expected: int | None = None) -> int:
        _validate_write(data, expected)
        with self._locked(key) as path:
            try:
                current = path.stat().st_mtime_ns
            except FileNotFoundError:
                current = 0
            if expected is not None and current != expected:
                raise Conflict("Local generation changed")
            parent = self.root
            for name in path.relative_to(self.root).parts[:-1]:
                parent /= name
                parent.mkdir(mode=0o700, exist_ok=True)
            fd, temp = tempfile.mkstemp(dir=parent, prefix=".pending-")
            staged = Path(temp)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                version = staged.stat().st_mtime_ns
                if version <= current:
                    # Coarse clocks can give successive writes identical mtimes.
                    os.utime(staged, ns=(version, current + 1_000_000))
                    version = staged.stat().st_mtime_ns
                    if version <= current:
                        raise RuntimeError("Storage timestamp did not advance")
                if expected == 0:
                    try:
                        os.link(staged, path)
                    except FileExistsError:
                        raise Conflict("Object already claimed") from None
                else:
                    os.replace(staged, path)
                return version
            finally:
                staged.unlink(missing_ok=True)
