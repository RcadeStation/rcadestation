"""Uniform access to ROM sources: a local folder or an SMB share.

SMB is spoken directly (smbprotocol), so the container needs no privileges
or kernel cifs mounts.
"""
from __future__ import annotations

import logging
import os
import posixpath
import stat as statmod
import threading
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
        with self.open(rel) as f:
            return f.read(limit).decode("utf-8", "replace")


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


_smb_lock = threading.Lock()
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
        import smbclient
        try:
            return fn()
        except Exception as e:
            # stale/expired session: drop cached connections and try once more
            log.info("SMB call failed (%s), reconnecting to %s", type(e).__name__, self.host)
            with _smb_lock:
                try:
                    smbclient.reset_connection_cache()
                except Exception:
                    pass
            return fn()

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
        return self._retry(lambda: smbclient.open_file(self._unc(rel), mode="rb", share_access="r", **self.auth))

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
