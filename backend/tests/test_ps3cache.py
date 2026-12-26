"""Shared PS3 caches: what's kept, for whom."""
import asyncio
import io
import os
import tempfile
import zipfile

os.environ.setdefault("RCADE_DATA", tempfile.mkdtemp(prefix="rcade-test-"))

import pytest  # noqa: E402
from fastapi import HTTPException, UploadFile  # noqa: E402

from app import db, ps3cache  # noqa: E402

GAME = "BLES02247/ppu-en88W9xWdQqMQThmHAhh7mZJYVLZ-EBOOT.BIN"
FILES = {
    f"{GAME}/v9-kusa-NvZ3zdEMpdhaA6k0YqXfx9-0004YN-znver3.obj.gz": b"game code",
    f"{GAME}/shaders_cache/raw/FB1DD376B1CCEF37.fp": b"fragment program",
    f"{GAME}/shaders_cache/pipelines/vulkan/x.dat": b"this GPU's driver only",
    "ppu-5aQk4QzAL3FVdPEHb3ycW7f7qaXs-libfreetype.sprx/v9-kusa-AdfFkwpv688RAZ5NkstSem-0004YN-znver3.obj.gz": b"firmware code",
    f"{GAME}/v9-kusa-Other-0004YN-alderlake.obj.gz": b"another CPU's",
    "../../etc/passwd": b"no",
}


@pytest.fixture(autouse=True)
def fresh():
    db.conn().execute("PRAGMA foreign_keys=OFF")
    db.run("DELETE FROM ps3cache_files")
    db.run("DELETE FROM games WHERE id IN (900, 901)")
    db.run("INSERT INTO games (id, folder_id, system_id, rel_path, file_name, title, sort_title) VALUES (900, 1, 'ps3', 'a.iso', 'a.iso', 'A PS3 game', 'A PS3 game')")
    db.run("INSERT INTO games (id, folder_id, system_id, rel_path, file_name, title, sort_title) VALUES (901, 1, 'ps3', 'b.iso', 'b.iso', 'Another', 'Another')")
    yield


def upload(user, cpu="znver3", gid=900):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for k, v in FILES.items():
            z.writestr(k, v)
    buf.seek(0)
    return asyncio.run(ps3cache.share(gid, cpu, UploadFile(buf, filename="c.zip"), user=user))


def test_only_trusted_players_share():
    with pytest.raises(HTTPException) as e:
        upload({"id": 2, "username": "player"})
    assert e.value.status_code == 403
    assert upload({"id": 1, "username": "admin", "is_admin": 1})["added"] == 3


def test_what_is_kept_and_who_gets_it():
    upload({"id": 1, "username": "curator", "rank": "curator"})
    m = ps3cache.manifest(900, cpu="znver3", user={"id": 2})
    got = {f["path"]: f["cpu"] for f in m["files"]}
    assert not m["can_share"]
    assert got == {
        f"{GAME}/v9-kusa-NvZ3zdEMpdhaA6k0YqXfx9-0004YN-znver3.obj.gz": "znver3",
        f"{GAME}/shaders_cache/raw/FB1DD376B1CCEF37.fp": "any",
        "ppu-5aQk4QzAL3FVdPEHb3ycW7f7qaXs-libfreetype.sprx/v9-kusa-AdfFkwpv688RAZ5NkstSem-0004YN-znver3.obj.gz": "znver3",
    }
    # another CPU gets the shaders only; another game gets the firmware's code
    assert [f["cpu"] for f in ps3cache.manifest(900, cpu="alderlake", user={"id": 2})["files"]] == ["any"]
    other = {f["path"] for f in ps3cache.manifest(901, cpu="znver3", user={"id": 2})["files"]}
    assert other == {"ppu-5aQk4QzAL3FVdPEHb3ycW7f7qaXs-libfreetype.sprx/v9-kusa-AdfFkwpv688RAZ5NkstSem-0004YN-znver3.obj.gz"}
    # the files come back as they went in
    r = ps3cache.fetch(900, ps3cache.Fetch(cpu="znver3", paths=list(got)), user={"id": 2})
    z = zipfile.ZipFile(io.BytesIO(r.body))
    assert {n: z.read(n) for n in z.namelist()} == {p: FILES[p] for p in got}
    # sending them again adds nothing
    assert upload({"id": 1, "username": "admin", "is_admin": 1})["added"] == 0
