"""SQLite storage. One file at $DATA_DIR/rcadestation.db."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from typing import Any, Iterator

from .config import DB_PATH

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    is_admin      INTEGER NOT NULL DEFAULT 0,
    prefs         TEXT NOT NULL DEFAULT '{}',
    ra_username   TEXT,
    ra_api_key    TEXT,
    avatar        TEXT,
    last_seen     INTEGER,
    email         TEXT,
    created_at    INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token      TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
);

-- A place ROMs live: a folder inside the container, or an SMB share.
CREATE TABLE IF NOT EXISTS sources (
    id         INTEGER PRIMARY KEY,
    kind       TEXT NOT NULL CHECK (kind IN ('local','smb')),
    name       TEXT NOT NULL,
    path       TEXT NOT NULL DEFAULT '',     -- local root, or path inside the share
    smb_host   TEXT, smb_share TEXT, smb_user TEXT, smb_pass TEXT, smb_domain TEXT
);

-- A folder inside a source that holds games for one system.
CREATE TABLE IF NOT EXISTS folders (
    id        INTEGER PRIMARY KEY,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    path      TEXT NOT NULL,                -- relative to the source root
    system_id TEXT NOT NULL,
    UNIQUE (source_id, path)
);

CREATE TABLE IF NOT EXISTS games (
    id           INTEGER PRIMARY KEY,
    folder_id    INTEGER NOT NULL REFERENCES folders(id) ON DELETE CASCADE,
    system_id    TEXT NOT NULL,
    rel_path     TEXT NOT NULL,             -- main file, relative to the folder
    extra_files  TEXT NOT NULL DEFAULT '[]',-- other files that belong to it (bins for a cue, discs for an m3u)
    file_name    TEXT NOT NULL,
    size         INTEGER NOT NULL DEFAULT 0,
    mtime        INTEGER NOT NULL DEFAULT 0,
    title        TEXT NOT NULL,
    sort_title   TEXT NOT NULL,
    region       TEXT,
    matched_name TEXT,                      -- libretro/No-Intro name we matched
    cover        TEXT, snap TEXT, title_img TEXT,
    genre TEXT, year TEXT, developer TEXT, publisher TEXT, players TEXT,
    scraped_at   INTEGER,
    ra_hash      TEXT,                      -- RetroAchievements ROM hash (cart systems)
    dup_of       INTEGER,
    description  TEXT,                   -- set when another version of this game is preferred (1G1R)
    seen_scan    INTEGER NOT NULL DEFAULT 0,
    UNIQUE (folder_id, rel_path)
);
CREATE INDEX IF NOT EXISTS games_system ON games(system_id, sort_title);

CREATE TABLE IF NOT EXISTS favorites (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    added_at INTEGER NOT NULL,
    PRIMARY KEY (user_id, game_id)
);

CREATE TABLE IF NOT EXISTS play_stats (
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    game_id     INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    seconds     INTEGER NOT NULL DEFAULT 0,
    launches    INTEGER NOT NULL DEFAULT 0,
    last_played INTEGER,
    PRIMARY KEY (user_id, game_id)
);

CREATE TABLE IF NOT EXISTS states (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    game_id    INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    slot       INTEGER NOT NULL,            -- 0 = auto (on exit), 1..9 manual
    core       TEXT NOT NULL,
    size       INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    UNIQUE (user_id, game_id, slot)
);

CREATE TABLE IF NOT EXISTS saves (
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    game_id    INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    file_name  TEXT NOT NULL,
    size       INTEGER NOT NULL,
    sha1       TEXT NOT NULL,
    updated_at INTEGER NOT NULL,
    rtc        INTEGER,                     -- cartridge clock (see saves.py)
    PRIMARY KEY (user_id, game_id)
);

CREATE TABLE IF NOT EXISTS soundtest_lists (     -- Sound Test playlists (kind 'fav' = the one Favorites list)
    id       INTEGER PRIMARY KEY,
    user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name     TEXT NOT NULL,
    kind     TEXT NOT NULL DEFAULT 'list',
    items    TEXT NOT NULL DEFAULT '[]',        -- [{gid, file, track}]
    created  INTEGER NOT NULL,
    updated  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS soundtest_lists_user ON soundtest_lists(user_id);

CREATE TABLE IF NOT EXISTS ps3cache_files (     -- shared PS3 caches (ps3cache.py): which game's session added a file
    game_id  INTEGER NOT NULL,                  -- 0: the firmware's (every game's)
    cpu      TEXT NOT NULL,                     -- LLVM's CPU name, or 'any' (shader programs)
    path     TEXT NOT NULL,                     -- under RPCS3's cache folder
    size     INTEGER NOT NULL,
    by       TEXT,
    added    INTEGER NOT NULL,
    PRIMARY KEY (cpu, path)
);
CREATE INDEX IF NOT EXISTS ps3cache_files_game ON ps3cache_files(game_id, cpu);

CREATE TABLE IF NOT EXISTS soundtest_albums (    -- soundtracks of games that aren't in the library (uploaded albums)
    id         INTEGER PRIMARY KEY,             -- Sound Test calls it game -id (its music folder: soundtest/-id)
    title      TEXT NOT NULL,
    system_id  TEXT NOT NULL DEFAULT '',
    year       INTEGER,
    developer  TEXT,
    cover      TEXT,                            -- under media/, like a game's
    added_by   TEXT,
    added      INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS soundtest_plays (     -- what was listened to (Discover)
    user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    game_id  INTEGER NOT NULL,
    file     TEXT NOT NULL,
    track    INTEGER NOT NULL DEFAULT 0,
    plays    INTEGER NOT NULL DEFAULT 0,
    skips    INTEGER NOT NULL DEFAULT 0,
    last     INTEGER NOT NULL,
    PRIMARY KEY (user_id, game_id, file, track)
);
"""

_local = threading.local()
_init_lock = threading.Lock()
_initialized = False


MIGRATIONS = [
    ("users", "ra_api_key", "TEXT"),
    ("games", "ra_hash", "TEXT"),
    ("games", "dup_of", "INTEGER"),
    ("users", "avatar", "TEXT"),
    ("users", "last_seen", "INTEGER"),
    ("users", "email", "TEXT"),
    ("games", "description", "TEXT"),
    ("games", "added_at", "INTEGER"),          # when a scan first found it ("New in your library")
    ("users", "rank", "TEXT"),                 # '' | 'contributor' (may upload missing games) | 'curator' (also grants contributor)
    ("games", "board", "TEXT"),                # arcade: Neo Geo, CPS-2, … or the maker (category bubbles)
    ("games", "series", "TEXT"),               # arcade: Street Fighter, Metal Slug, …
    ("saves", "rtc", "INTEGER"),               # cartridge clock (see saves.py)
    ("games", "famous", "INTEGER"),            # arcade: rank in the Arcade Legends list (1 = most famous)
    ("games", "aka", "TEXT"),                  # its other names, one a line (Wikidata: wikidata.fill_other_names)
    ("users", "status", "TEXT"),               # null (online), away, dnd, invisible: set by the player (lobby.py)
    ("states", "engine", "TEXT"),              # null: the browser's core; "native": the desktop app's (cores.STATE_PORTABLE)
]


def _migrate(c: sqlite3.Connection) -> None:
    """Add columns introduced after a database was created."""
    for table, col, typ in MIGRATIONS:
        cols = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
        if col not in cols:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
    # games contributors added through the missing-games list (verified dumps only)
    c.execute("CREATE TABLE IF NOT EXISTS uploads (id INTEGER PRIMARY KEY, user_id INTEGER, game_id INTEGER, system_id TEXT NOT NULL,"
              " title TEXT NOT NULL, file_name TEXT NOT NULL, size INTEGER NOT NULL, sha1 TEXT NOT NULL, created_at INTEGER NOT NULL)")
    # sessions are stored by token hash (64 hex chars); older plain tokens are dropped
    c.execute("DELETE FROM sessions WHERE length(token) <> 64")
    c.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_email ON users(email COLLATE NOCASE) WHERE email IS NOT NULL")
    # seconds played per user per day (UTC day number): "this week" on the home page
    c.execute("CREATE TABLE IF NOT EXISTS play_log (user_id INTEGER NOT NULL, day INTEGER NOT NULL,"
              " seconds INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (user_id, day))")
    # multiplayer sessions (home page "Multiplayer sessions"); players = JSON list of user ids
    c.execute("CREATE TABLE IF NOT EXISTS mp_sessions (id INTEGER PRIMARY KEY, game_id INTEGER NOT NULL,"
              " host_id INTEGER NOT NULL, players TEXT NOT NULL DEFAULT '[]', started_at INTEGER NOT NULL,"
              " ended_at INTEGER, sync INTEGER NOT NULL DEFAULT 0)")
    # (a session cut off by a server restart keeps ended_at NULL: shown without a length)
    # time to beat from IGDB, per game (igdb_id NULL = no match; see igdb.py)
    c.execute("CREATE TABLE IF NOT EXISTS beat_times (game_id INTEGER PRIMARY KEY, igdb_id INTEGER, igdb_name TEXT, igdb_slug TEXT,"
              " main INTEGER, extra INTEGER, complete INTEGER, count INTEGER, fetched_at INTEGER NOT NULL)")
    # RetroAchievements time-to-beat medians per game (ra_id NULL = no set found; see beat.py)
    c.execute("CREATE TABLE IF NOT EXISTS ra_progress (game_id INTEGER PRIMARY KEY, ra_id INTEGER, data TEXT, fetched_at INTEGER NOT NULL)")
    # platforms/origin (IGDB), Wikipedia facts, played-before marks and memories (see gameinfo.py)
    from .gameinfo import init_tables
    init_tables(c)
    # in-game save history (see saves.py)
    from .saves import init_tables as init_saves
    init_saves(c)
    # Pass the controller relays (see relay.py)
    from .relay import init_tables as init_relays
    init_relays(c)
    # games' content checksums, for library completeness (see filecrc.py)
    from .filecrc import init_tables as init_crc
    init_crc(c)
    # nightly boot tests (see boottest.py)
    from .boottest import init_tables as init_boottest
    init_boottest(c)
    # safe core updates (see coreupdate.py)
    from .coreupdate import init_tables as init_coreupdate
    init_coreupdate(c)
    # live translation: letter tables and translated lines (see translate.py)
    from .translate import init_tables as init_translate
    init_translate(c)


def conn() -> sqlite3.Connection:
    """One connection per thread (WAL lets readers run alongside the writer)."""
    global _initialized
    c = getattr(_local, "c", None)
    if c is None:
        c = sqlite3.connect(DB_PATH, check_same_thread=False, isolation_level=None, timeout=30)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA busy_timeout=30000")
        with _init_lock:
            if not _initialized:
                c.executescript(SCHEMA)
                _migrate(c)
                _initialized = True
        _local.c = c
    return c


_write_lock = threading.RLock()


@contextmanager
def tx() -> Iterator[sqlite3.Connection]:
    """Serialized write transaction."""
    c = conn()
    with _write_lock:
        c.execute("BEGIN")
        try:
            yield c
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise


def q(sql: str, args: tuple | dict = ()) -> list[dict]:
    return [dict(r) for r in conn().execute(sql, args).fetchall()]


def q1(sql: str, args: tuple | dict = ()) -> dict | None:
    r = conn().execute(sql, args).fetchone()
    return dict(r) if r else None


def run(sql: str, args: tuple | dict = ()) -> sqlite3.Cursor:
    with _write_lock:
        return conn().execute(sql, args)


def get_setting(key: str, default: Any = None) -> Any:
    r = q1("SELECT value FROM settings WHERE key=?", (key,))
    return json.loads(r["value"]) if r else default


def set_setting(key: str, value: Any) -> None:
    run("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, json.dumps(value)))
