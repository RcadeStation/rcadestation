"""Games that are a whole folder: PS3 discs copied as files (PS3_GAME/...) and
Wii U games in the decrypted "loadiine" form (code/ content/ meta/). The desktop
app runs them in RPCS3 and Cemu, and gets them as one stream (api_library: tree).

A game's row: rel_path is the file the emulator boots, inside the folder
(PS3_GAME/USRDIR/EBOOT.BIN, code/<name>.rpx); extra_files says {"tree": folder}
(and for Wii U {"update": folder} when an update in the same form sits next to it).
"""
from __future__ import annotations

import hashlib
import json
import posixpath
import re
import struct

# never sent: the disc's own PS3 system update (RPCS3 has its firmware already) and junk
SKIP_DIRS = {"ps3_update"}
SKIP_FILES = re.compile(r"(?i)(\.url|\.nfo|thumbs\.db|desktop\.ini|\.ds_store)$")


def sfo_fields(data: bytes) -> dict:
    """PARAM.SFO's text fields (TITLE, TITLE_ID...)."""
    if data[:4] != b"\0PSF" or len(data) < 20:
        return {}
    keys, vals, n = struct.unpack_from("<III", data, 8)
    out = {}
    for i in range(min(n, 64)):
        at = 20 + 16 * i
        if at + 16 > len(data):
            break
        koff, fmt, ln, _mx, doff = struct.unpack_from("<HHIII", data, at)
        k = data[keys + koff:data.index(b"\0", keys + koff)].decode("ascii", "replace")
        if fmt in (0x0204, 0x0004):          # utf-8 text
            out[k] = data[vals + doff:vals + doff + ln].split(b"\0")[0].decode("utf-8", "replace").strip()
    return out


def _xml(text: str, tag: str) -> str:
    m = re.search(rf"<{tag}[^>]*>([^<]*)<", text)
    return m.group(1).strip() if m else ""


def find(src, files, by_path: dict) -> tuple[list[dict], set[str]]:
    """The folder games among a folder's files: (games as group_files makes them, the files they own).
    src reads relative to the library folder (scanner._Rel)."""
    games, owned = [], set()
    roots = {}
    for f in files:
        low = f.path.lower()
        if low.endswith("/ps3_game/param.sfo") or low == "ps3_game/param.sfo":
            root = posixpath.dirname(posixpath.dirname(f.path))
            roots[root] = ("ps3", f)
        elif low.endswith("/code/app.xml") or low == "code/app.xml":
            root = posixpath.dirname(posixpath.dirname(f.path))
            roots[root] = ("wiiu", f)
    _iso_games(src, files, games, owned)
    if not roots:
        return games, owned
    under = {r: [] for r in roots}
    for f in files:
        for r in roots:
            if not r or f.path.startswith(r + "/"):
                under[r].append(f)
                break
    wiiu = []
    for root, (kind, marker) in roots.items():
        mine = under[root]
        size = sum(f.size for f in mine)
        name = posixpath.basename(root) or "game"
        if kind == "ps3":
            boot = next((f for f in mine if f.path.lower().endswith("ps3_game/usrdir/eboot.bin")), None)
            if not boot:
                continue
            try:
                sfo = sfo_fields(src.read_bytes(marker.path, 64 * 1024))
            except OSError:
                sfo = {}
            title = sfo.get("TITLE") or name
            # a folder named after its serial ("BLES01815-[Tales of Xillia]") reads better by its title
            stem = name if not re.match(r"^[A-Z]{4}\d{5}", name) else f"{title}"
            owned.update(f.path for f in mine)
            games.append({"main": boot, "extra": [], "size": size, "stem": stem, "tree": root, "serial": sfo.get("TITLE_ID")})
        else:
            try:
                app = src.read_text(marker.path, 64 * 1024)
            except OSError:
                continue
            tid = _xml(app, "title_id").upper()
            rpx = next((f for f in mine if posixpath.dirname(f.path) == posixpath.join(root, "code") and f.name.lower().endswith(".rpx")), None)
            owned.update(f.path for f in mine)
            wiiu.append({"tid": tid, "rpx": rpx, "root": root, "size": size, "name": name,
                         "version": int(_xml(app, "title_version") or "0", 16)})
    # Wii U: games (00050000...) and the updates for them (0005000E...), matched by the rest of the id
    ups = {}
    for w in wiiu:
        if w["tid"].startswith("0005000E"):
            prev = ups.get(w["tid"][8:])
            if not prev or w["version"] > prev["version"]:
                ups[w["tid"][8:]] = w
    for w in wiiu:
        if w["tid"][:8] in ("0005000E", "0005000C") or not w["rpx"]:
            continue        # (updates go with their game; DLC isn't a game)
        stem = re.sub(r"\s*\[[A-Z0-9]{6}\]\s*$", "", w["name"])
        up = ups.get(w["tid"][8:])
        games.append({"main": w["rpx"], "extra": [], "size": w["size"] + (up["size"] if up else 0), "stem": stem,
                      "tree": w["root"], "update": up["root"] if up else None, "serial": w["tid"]})
    return games, owned


def _iso_games(src, files, games: list, owned: set) -> None:
    """PS3 games kept as a plain ISO of the game's folder (isotree.py): a folder game whose
    files are read out of the image. (Each image is read once: the result is kept.)"""
    from . import isotree
    from .config import DATA_DIR
    for f in files:
        if not f.name.lower().endswith(".iso") or f.size < 64 * 1024:
            continue
        key = hashlib.sha1(f"{f.path}\n{f.size}\n{f.mtime}".encode()).hexdigest()
        cache = DATA_DIR / "trees" / f"iso-{key}.json"
        try:
            info = json.loads(cache.read_text())
        except (OSError, ValueError):
            info = None
        if info is None:
            try:
                with src.open(f.path) as fh:
                    def read(o, n, fh=fh):
                        fh.seek(o)
                        return fh.read(n)
                    found = isotree.game(read)
                    sfo = {}
                    if found:
                        hit = next((x for x in found[1] if x[0].lower() == "ps3_game/param.sfo"), None)
                        if hit:
                            sfo = sfo_fields(read(hit[2], min(hit[1], 64 * 1024)))
            except OSError:
                continue
            info = {"root": found[0], "files": found[1], "title": sfo.get("TITLE"), "serial": sfo.get("TITLE_ID")} if found else {}
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(info))
        if not info:
            continue          # a disc image RPCS3 boots as it is
        stem = re.sub(r"\s*\[[A-Z]{4}\d{5}\]\s*$", "", f.name[:-4]) or info.get("title") or f.name
        owned.add(f.path)
        games.append({"main": f, "extra": [], "size": f.size, "stem": stem, "tree": f.path, "iso": info["root"],
                      "iso_files": [tuple(x) for x in info["files"]], "serial": info.get("serial")})


def pkg_info(src, f) -> dict:
    """A PS3 package read as its game folder (pkgtree.py), {} if it can't be streamed.
    (Each package is read once: the result is kept.)"""
    from . import pkgtree
    from .config import DATA_DIR
    key = hashlib.sha1(f"{f.path}\n{f.size}\n{f.mtime}".encode()).hexdigest()
    cache = DATA_DIR / "trees" / f"pkg-{key}.json"
    try:
        return json.loads(cache.read_text())
    except (OSError, ValueError):
        pass
    try:
        with src.open(f.path) as fh:
            def read(o, n, fh=fh):
                fh.seek(o)
                return fh.read(n)
            info = pkgtree.read_package(read) or {}
    except OSError:
        return {}
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(info))
    return info


def store_iso(folder_id: int, rel: str, files) -> None:
    """The list of a game in a plain ISO (path, size, offset in the image)."""
    path = _list_path(folder_id, rel)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps([list(x) for x in files]))
    tmp.replace(path)


def _keep(rel: str) -> bool:
    parts = rel.split("/")
    return not (any(p.lower() in SKIP_DIRS for p in parts[:-1]) or SKIP_FILES.search(parts[-1]))


def manifest(src, root: str) -> list[tuple[str, int]]:
    """Every file of a folder game, in a fixed order: (path inside the folder, size)."""
    out = []
    for e in src.walk(root):
        rel = posixpath.relpath(e.path, root)
        if _keep(rel):
            out.append((rel, e.size))
    out.sort()
    return out


# ---- the file lists, kept from the library scan. Walking a share for a game of 20,000
# files took the server over 100 s (past Cloudflare's limit for a request); the scan walks
# them anyway. The list and the tar read the same copy, so file numbers always agree.
def _list_path(folder_id: int, rel_root: str):
    from .config import DATA_DIR
    key = hashlib.sha1(f"{folder_id}\n{rel_root}".encode()).hexdigest()
    return DATA_DIR / "trees" / f"{key}.json"


def store_lists(folder_id: int, files, roots) -> None:
    """At scan time: the lists of the folder games at `roots` (paths in the library folder),
    from the scan's own file entries (path relative to the folder, size)."""
    for root in {r for r in roots if r is not None}:
        pre = root + "/" if root else ""
        out = sorted((f.path[len(pre):], f.size) for f in files
                     if f.path.startswith(pre) and _keep(f.path[len(pre):]))
        path = _list_path(folder_id, root)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(out))
        tmp.replace(path)


def game_list(folder_id: int, rel_root: str, src, full_root: str) -> list[tuple[str, int]]:
    """A folder game's list as the scan kept it (walked now, and kept, if it isn't there)."""
    path = _list_path(folder_id, rel_root)
    try:
        return [tuple(x) for x in json.loads(path.read_text())]
    except (OSError, ValueError):
        pass
    out = manifest(src, full_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out))
    return out


# ---- one stream for the app: an uncompressed tar (ustar, long or non-ASCII names in pax records)
def _octal(n: int, width: int) -> bytes:
    return f"{n:0{width - 1}o}".encode() + b"\0"


def _header(name: bytes, size: int, mtime: int, kind: bytes = b"0") -> bytes:
    h = bytearray(512)
    h[0:len(name[:100])] = name[:100]
    h[100:108] = _octal(0o644, 8)
    h[108:116] = _octal(0, 8)
    h[116:124] = _octal(0, 8)
    h[124:136] = _octal(size, 12)
    h[136:148] = _octal(mtime, 12)
    h[148:156] = b" " * 8
    h[156:157] = kind
    h[257:263] = b"ustar\0"
    h[263:265] = b"00"
    h[148:156] = _octal(sum(h), 7) + b" "
    return bytes(h)


def _pad(n: int) -> bytes:
    return b"\0" * (-n % 512)


def tar_entry_header(path: str, size: int) -> bytes:
    name = path.encode("utf-8")
    out = b""
    if len(name) > 99 or not path.isascii():
        rec = b" path=" + name + b"\n"
        # "<len> path=<name>\n" where <len> counts itself
        n = len(rec) + 1
        while n != len(str(n)) + len(rec):
            n = len(str(n)) + len(rec)
        body = str(n).encode() + rec
        out += _header(b"././@PaxHeader", len(body), 0, b"x") + body + _pad(len(body))
        name = name[:99].decode("utf-8", "ignore").encode()
    return out + _header(name, size, 0)


SMALL = 4 << 20          # files up to this size are read ahead, several at a time


def _read_whole(src, path: str, size: int, offset: int = 0) -> bytes:
    with src.open(path) as f:
        if offset:
            f.seek(offset)
        return f.read(size)


def tar_stream(src, root: str, files: list[tuple], chunk: int = 1 << 20, ahead: int = 16):
    """The tar of `files` (manifest order) below root, read from src as it goes.
    On a network share every file costs a round trip to open: a folder of thousands of
    small files (a game's voice clips) crawled one at a time, so the small ones coming
    next are read by a few threads while the current one is sent."""
    from concurrent.futures import ThreadPoolExecutor
    # (a game inside a plain ISO, isotree.py: each file is (path, size, offset in the image at root))
    full = lambda f: root if len(f) > 2 else (posixpath.join(root, f[0]) if root else f[0])
    at = lambda f: f[2] if len(f) > 2 else 0
    pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="tar")
    pending = {}           # index -> future of a small file's bytes
    try:
        for i, entry in enumerate(files):
            rel, size = entry[0], entry[1]
            # keep up to `ahead` small files on their way
            j = i
            while len(pending) < ahead and j < len(files):
                if j not in pending and files[j][1] <= SMALL:
                    pending[j] = pool.submit(_read_whole, src, full(files[j]), files[j][1], at(files[j]))
                j += 1
                if j - i > ahead * 4:
                    break
            yield tar_entry_header(rel, size)
            sent = 0
            if i in pending:
                b = pending.pop(i).result()[:size]
                sent = len(b)
                if b:
                    yield b
            else:
                with src.open(full(entry)) as f:
                    if at(entry):
                        f.seek(at(entry))
                    while sent < size:
                        b = f.read(min(chunk, size - sent))
                        if not b:
                            break
                        sent += len(b)
                        yield b
            if sent < size:            # (the file shrank since it was listed: keep the tar's shape)
                yield b"\0" * (size - sent)
            yield _pad(size)
        yield b"\0" * 1024
    finally:
        for f in pending.values():
            f.cancel()
        pool.shutdown(wait=False, cancel_futures=True)
