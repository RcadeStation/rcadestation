"""Uniform access to ROM sources: a local folder or an SMB share.

SMB is spoken directly (smbprotocol), so the container needs no privileges
or kernel cifs mounts.
"""
from __future__ import annotations

import logging
import os
import posixpath
import stat as statmod
import concurrent.futures
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Iterator

from .config import BROWSE_ROOT


@dataclass
class Entry:
    name: str
    path: str          # relative to the source root, posix style
    is_dir: bool
    size: int
    mtime: int


def _clean(rel: str) -> str:
    rel = posixpath.normpath("/" + (rel or "").replace("\\", "/")).lstrip("/")
    if rel in (".", ""):
        return ""
    if rel.startswith(".."):
        raise ValueError("path escapes source")
    return rel


class Source:
    def listdir(self, rel: str) -> list[Entry]: ...
    def open(self, rel: str) -> BinaryIO: ...
    def size(self, rel: str) -> int: ...

    def walk(self, rel: str, failed: list[str] | None = None) -> Iterator[Entry]:
        """Yield every file below rel (depth-first). If rel itself can't be listed the
        OSError is raised: a share that's offline or a folder that was renamed isn't an
        empty folder. A folder further down that can't be listed is skipped, and its path
        added to `failed`, so a scan can tell its files apart from deleted ones."""
        root = _clean(rel)
        stack = [root]
        while stack:
            d = stack.pop()
            try:
                entries = self.listdir(d)
            except OSError:
                if d == root:
                    raise
                if failed is not None:
                    failed.append(d)
                continue
            for e in entries:
                if e.name.startswith("."):
                    continue
                if e.is_dir:
                    stack.append(e.path)
                else:
                    yield e

    def read_text(self, rel: str, limit: int = 1 << 20) -> str:
        return self.read_bytes(rel, limit).decode("utf-8", "replace")

    def read_bytes(self, rel: str, limit: int = 1 << 20) -> bytes:
        with self.open(rel) as f:
            return f.read(limit)


class LocalSource(Source):
    def __init__(self, root: str):
        root_path = Path(root or "/")
        if not root_path.is_absolute():
            root_path = BROWSE_ROOT / root_path
        self.root = root_path.resolve()

    def _abs(self, rel: str) -> Path:
        p = (self.root / _clean(rel)).resolve()
        if p != self.root and self.root not in p.parents:
            raise ValueError("path escapes source")
        return p

    def listdir(self, rel: str) -> list[Entry]:
        base = _clean(rel)
        out = []
        with os.scandir(self._abs(base)) as it:
            for de in it:
                try:
                    st = de.stat()
                except OSError:
                    continue
                out.append(Entry(de.name, posixpath.join(base, de.name) if base else de.name,
                                 statmod.S_ISDIR(st.st_mode), st.st_size, int(st.st_mtime)))
        return out

    def open(self, rel: str) -> BinaryIO:
        return open(self._abs(rel), "rb")

    def size(self, rel: str) -> int:
        return self._abs(rel).stat().st_size

    def local_path(self, rel: str) -> Path:
        return self._abs(rel)

    def exists(self, rel: str) -> bool:
        return self._abs(rel).exists()

    def makedirs(self, rel: str) -> None:
        self._abs(rel).mkdir(parents=True, exist_ok=True)

    def writable(self, rel: str = "") -> bool:
        """Can files be created here (or in the nearest folder that exists)? A read-only /roms mount can't."""
        p = self._abs(rel)
        while not p.exists() and p != self.root:
            p = p.parent
        return os.access(p, os.W_OK)

    def write_new(self, rel: str, data) -> None:
        """Create a file; never replaces one (FileExistsError)."""
        p = self._abs(rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "xb") as f:
            _put(f, data)


def _put(f, data) -> None:
    """Write bytes, or copy an open file (disc uploads are too big to hold in memory)."""
    if hasattr(data, "read"):
        data.seek(0)
        while chunk := data.read(4 << 20):
            f.write(chunk)
    else:
        f.write(data)


_smb_lock = threading.Lock()      # guards only the swap of _pool: never held across a network call
SMB_TIMEOUT = 15
_pool = None
_last_warn, _quiet = 0.0, 0     # (one warning per 10 s when many calls time out together)


def _smb_pool():
    global _pool
    with _smb_lock:
        if _pool is None:
            _pool = concurrent.futures.ThreadPoolExecutor(32, thread_name_prefix="smb")
        return _pool


def _smb_reset():
    """Drops every cached SMB connection, and the worker threads stuck on them.

    A share that stops answering leaves its calls hanging, and closing a dead connection
    can hang too (it says goodbye on the dead link). So the connections leave smbclient's
    cache at once (later calls open new ones), each is closed in a thread of its own that
    nobody waits for, and later calls get a new pool of workers. Nothing here blocks."""
    global _pool
    with _smb_lock:
        old, _pool = _pool, None
    if old is not None:
        old.shutdown(wait=False, cancel_futures=True)
    try:
        from smbclient._pool import _SMB_CONNECTIONS as cache
    except Exception:
        return
    for name in list(cache.keys()):
        conn = cache.pop(name, None)
        if conn is not None:
            threading.Thread(target=_close_quietly, args=(conn,), name="smb-close", daemon=True).start()


def _close_quietly(conn):
    try:
        conn.disconnect()
    except Exception:
        pass


def _timed(fn, what: str, host: str):
    """Runs one SMB call on the pool, giving up after SMB_TIMEOUT seconds."""
    try:
        fut = _smb_pool().submit(fn)
    except RuntimeError:               # (the pool was just dropped by a reset)
        fut = _smb_pool().submit(fn)
    try:
        return fut.result(timeout=SMB_TIMEOUT)
    except concurrent.futures.TimeoutError:
        global _last_warn, _quiet
        now = time.monotonic()
        if now - _last_warn > 10:
            more = f" ({_quiet} more since the last warning)" if _quiet else ""
            log.warning("SMB %s got no answer in %ss, reconnecting to %s%s", what, SMB_TIMEOUT, host, more)
            _last_warn, _quiet = now, 0
        else:
            _quiet += 1
        _smb_reset()
        raise OSError(f"The share {host} isn't answering") from None
    except concurrent.futures.CancelledError:
        raise OSError(f"The share {host} isn't answering") from None   # (queued on a pool a reset dropped)


class _TimedFile:
    """An open file on the share whose reads and seeks give up after SMB_TIMEOUT.
    A read on a dead connection would otherwise hold a web worker forever, and with
    enough of them the whole server stops answering. The client asks again for the
    rest of its range, on a new connection."""

    def __init__(self, fh, host: str):
        self.fh, self.host = fh, host

    def read(self, n=-1):
        return _timed(lambda: self.fh.read(n), "read", self.host)

    def readinto(self, b):
        data = self.read(len(b))
        b[:len(data)] = data
        return len(data)

    def seek(self, pos, whence=0):
        return _timed(lambda: self.fh.seek(pos, whence), "seek", self.host)

    def tell(self):
        return self.fh.tell()

    def readable(self):
        return True

    def seekable(self):
        return True

    @property
    def closed(self):
        return self.fh.closed

    def close(self):
        # (closing says goodbye to the share: never wait on it)
        threading.Thread(target=_close_quietly_file, args=(self.fh,), daemon=True).start()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def __getattr__(self, name):       # (anything else: the file's own, untimed)
        return getattr(self.fh, name)


def _close_quietly_file(fh):
    try:
        fh.close()
    except Exception:
        pass


log = logging.getLogger("rcade.storage")


class SMBSource(Source):
    """Every call carries the credentials, so when the server drops an idle
    session the library can log back in on its own (it would otherwise
    reconnect anonymously and fail). A failed call resets the connection and
    is retried once."""

    def __init__(self, host: str, share: str, path: str = "", user: str = "", password: str = "", domain: str = ""):
        import smbclient  # noqa: F401  (imported lazily: only needed for SMB)
        self.host, self.share = host.strip().strip("\\/"), share.strip().strip("\\/")
        self.base = _clean(path)
        self.user, self.password, self.domain = user or "", password or "", domain or ""
        self.auth = {}
        if self.user:
            self.auth = {"username": (f"{self.domain}\\{self.user}" if self.domain else self.user), "password": self.password}

    def _unc(self, rel: str) -> str:
        full = posixpath.join(self.base, _clean(rel)) if self.base else _clean(rel)
        return "\\\\" + self.host + "\\" + self.share + ("\\" + full.replace("/", "\\") if full else "")

    def _retry(self, fn):
        """A call that fails, or gets no answer in SMB_TIMEOUT seconds (a connection the
        share stopped answering on hangs every later call, the server's game files with
        it), drops the cached connections and is tried once more. Nothing waits longer."""
        for attempt in (0, 1):
            try:
                return _timed(fn, "call", self.host)
            except Exception as e:
                if isinstance(e, (FileNotFoundError, NotADirectoryError, IsADirectoryError)) or getattr(e, "errno", None) in (2, 20, 21):
                    raise                      # (an answer, not a broken connection)
                if "isn't answering" not in str(e):
                    log.info("SMB call failed (%s), reconnecting to %s", type(e).__name__, self.host)
                    _smb_reset()
                err = e
            if attempt:
                raise err

    def listdir(self, rel: str) -> list[Entry]:
        import smbclient
        base = _clean(rel)

        def go():
            out = []
            for de in smbclient.scandir(self._unc(base), **self.auth):
                st = de.stat()
                out.append(Entry(de.name, posixpath.join(base, de.name) if base else de.name,
                                 de.is_dir(), st.st_size, int(st.st_mtime)))
            return out
        return self._retry(go)

    def open(self, rel: str) -> BinaryIO:
        import smbclient
        fh = self._retry(lambda: smbclient.open_file(self._unc(rel), mode="rb", share_access="r", **self.auth))
        return _TimedFile(fh, self.host)

    def size(self, rel: str) -> int:
        import smbclient
        return self._retry(lambda: smbclient.stat(self._unc(rel), **self.auth).st_size)

    def exists(self, rel: str) -> bool:
        import smbclient
        try:
            self._retry(lambda: smbclient.stat(self._unc(rel), **self.auth))
            return True
        except FileNotFoundError:
            return False
        except OSError as e:
            if getattr(e, "errno", None) == 2:
                return False
            raise

    def makedirs(self, rel: str) -> None:
        import smbclient
        self._retry(lambda: smbclient.makedirs(self._unc(rel), exist_ok=True, **self.auth))

    def writable(self, rel: str = "") -> bool:
        return True     # the share account decides; a failed write says so

    def write_new(self, rel: str, data) -> None:
        """Create a file; never replaces one (FileExistsError)."""
        import smbclient
        def go():
            try:
                with smbclient.open_file(self._unc(rel), mode="xb", **self.auth) as f:
                    _put(f, data)
            except OSError as e:
                if getattr(e, "errno", None) == 17:
                    raise FileExistsError(rel) from None
                raise
        self._retry(go)


def from_row(row: dict) -> Source:
    if row["kind"] == "smb":
        return SMBSource(row["smb_host"], row["smb_share"], row.get("path") or "",
                         row.get("smb_user") or "", row.get("smb_pass") or "", row.get("smb_domain") or "")
    return LocalSource(row["path"])


_cache: dict[int, tuple[tuple, Source]] = {}


def get_source(row: dict) -> Source:
    key = tuple(row.get(k) for k in ("kind", "path", "smb_host", "smb_share", "smb_user", "smb_pass", "smb_domain"))
    hit = _cache.get(row["id"])
    if hit and hit[0] == key:
        return hit[1]
    src = from_row(row)
    _cache[row["id"]] = (key, src)
    return src
