"""Every system listed on a new server, and uploads to systems with no folder yet.
Run with: cd backend && python -m pytest tests"""
import os
import tempfile
from pathlib import Path

os.environ.setdefault("RCADE_DATA", tempfile.mkdtemp(prefix="rcade-test-"))

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import api_library, auth, db  # noqa: E402
from app.libfolders import folder_name, library_folder  # noqa: E402
from app.systems import BY_ID, SYSTEMS  # noqa: E402

app = FastAPI()
app.include_router(api_library.router)
app.dependency_overrides[auth.require_user] = lambda: {"id": 1, "username": "ann", "is_admin": 1}
client = TestClient(app)
PLAYABLE = {s.id for s in SYSTEMS if s.available}


@pytest.fixture(autouse=True)
def fresh(tmp_path):
    c = db.conn()
    c.execute("PRAGMA foreign_keys=OFF")
    for t in ("games", "folders", "sources", "settings"):
        db.run(f"DELETE FROM {t}")
    yield tmp_path


def listed():
    return {s["id"]: s for s in client.get("/api/systems").json()}


def test_new_server_lists_every_playable_system_empty():
    got = listed()
    playable = {k for k, v in got.items() if not v.get("shelved")}
    assert playable == PLAYABLE
    assert all(v["games"] == 0 for v in got.values() if not v.get("shelved"))


def test_switch_off_lists_only_systems_with_games():
    db.set_setting("show_all_systems", False)
    assert {k for k, v in listed().items() if not v.get("shelved")} == set()


def test_admin_disabled_system_stays_hidden(tmp_path):
    src = db.run("INSERT INTO sources(kind, name, path) VALUES('local', 'roms', ?)", (str(tmp_path),)).lastrowid
    db.run("INSERT INTO folders(source_id, path, system_id) VALUES(?, 'nes', 'nes')", (src,))
    db.set_setting("enabled_systems", [])          # has a folder, but switched off
    got = listed()
    assert "nes" not in got and "snes" in got


def test_counts_only_enabled_systems(tmp_path):
    src = db.run("INSERT INTO sources(kind, name, path) VALUES('local', 'roms', ?)", (str(tmp_path),)).lastrowid
    fid = db.run("INSERT INTO folders(source_id, path, system_id) VALUES(?, 'NES', 'nes')", (src,)).lastrowid
    db.run("INSERT INTO games(folder_id, system_id, rel_path, file_name, title, sort_title) VALUES(?,'nes','a.nes','a.nes','A','a')", (fid,))
    db.set_setting("enabled_systems", ["nes"])
    got = listed()
    assert got["nes"]["games"] == 1 and got["snes"]["games"] == 0


def test_new_folder_goes_beside_the_others(tmp_path):
    (tmp_path / "roms" / "NES").mkdir(parents=True)
    (tmp_path / "roms" / "SNES").mkdir(parents=True)
    src = db.run("INSERT INTO sources(kind, name, path) VALUES('local', 'share', ?)", (str(tmp_path),)).lastrowid
    db.run("INSERT INTO folders(source_id, path, system_id) VALUES(?, 'roms/NES', 'nes')", (src,))
    db.run("INSERT INTO folders(source_id, path, system_id) VALUES(?, 'roms/SNES', 'snes')", (src,))
    f = library_folder(BY_ID["gb"])
    assert f["source_id"] == src and f["path"] == "roms/" + folder_name(BY_ID["gb"])
    assert (tmp_path / f["path"]).is_dir()
    assert "gb" in db.get_setting("enabled_systems", [])
    assert library_folder(BY_ID["gb"])["id"] == f["id"]          # reused, not made twice


def test_read_only_library_falls_back_to_uploads(tmp_path):
    ro = tmp_path / "ro"
    (ro / "NES").mkdir(parents=True)
    src = db.run("INSERT INTO sources(kind, name, path) VALUES('local', 'ro', ?)", (str(ro),)).lastrowid
    db.run("INSERT INTO folders(source_id, path, system_id) VALUES(?, 'NES', 'nes')", (src,))
    os.chmod(ro, 0o555)
    try:
        if os.access(ro, os.W_OK):
            pytest.skip("running as root: can't make a read-only folder")
        f = library_folder(BY_ID["gba"])
        up = db.q1("SELECT * FROM sources WHERE id=?", (f["source_id"],))
        assert up["name"] == "Uploads" and Path(up["path"], f["path"]).is_dir()
    finally:
        os.chmod(ro, 0o755)


def test_folder_names_are_safe():
    for s in SYSTEMS:
        n = folder_name(s)
        assert n and not any(ch in n for ch in '/\\:*?"<>|'), n


def test_systems_list_carries_menu_flags():
    """The menus hide experimental systems and warn about threads/SIMD. These fields once ended up
    inside a comment (2026-12-09 to 12-15) and went missing without any error."""
    got = listed()
    for sid, v in got.items():
        for k in ("threads", "simd", "experimental", "disc"):
            assert k in v, (sid, k)
    assert got["psp"]["threads"] and got["psp"]["simd"]
    assert got["saturn"]["simd"] and got["n64"]["simd"] and not got["psx"]["simd"]
    assert got["psx"]["disc"] and not got["nes"]["disc"]


def test_japanese_machines_listed_after_their_western_ones():
    """The Super Famicom, Famicom, Mark III, Mega Drive and Mega-CD are systems of their own,
    each listed right after its western system and saying which one it is."""
    order = [s["id"] for s in client.get("/api/systems").json()]
    for sid, west in {"mark3": "sms", "megadrive": "md", "megacd": "segacd", "famicom": "nes", "sfc": "snes"}.items():
        assert order.index(sid) == order.index(west) + 1, sid
    got = listed()
    assert got["sfc"]["variant_of"] == "snes" and got["snes"]["variant_of"] == ""
    assert got["md"]["name"] == "Genesis" and got["segacd"]["name"] == "Sega CD"


def test_japanese_machines_use_their_western_systems_tables():
    from app import completeness, cores, ra, romregion, translate
    assert ra.console_id("sfc") == ra.console_id("snes") == 3 and ra.console_id("mark3") == 11
    assert ra.cart_hash("famicom") and ra.cart_hash("megadrive") and not ra.cart_hash("megacd")
    rom = b"NES\x1a" + b"\0" * 12 + b"game"
    assert ra.rom_hash("famicom", rom, "x.nes") == ra.rom_hash("nes", rom, "x.nes") != ra.rom_hash("gb", rom, "x.gb")
    assert romregion.reads("sfc") and romregion.reads("megadrive") and not romregion.reads("mark3")
    assert cores.link_family("mark3") is None
    assert translate.system_name("sfc") == "Super Famicom" and translate.system_name("mark3") == "Sega Mark III"
    # release lists: Japan's own releases for Japan's machine, North America's for the western one
    jp, west = completeness._in_region, completeness._in_region
    assert jp("sfc", "Hoshi no Kirby 3 (Japan)") and not jp("sfc", "Kirby's Dream Land 3 (USA)")
    assert not jp("sfc", "Tetris Attack (World)") and not jp("sfc", "Street Fighter II (Japan, USA)")
    assert west("snes", "Kirby's Dream Land 3 (USA)") and west("snes", "Tetris Attack (World)")
    assert not west("snes", "Hoshi no Kirby 3 (Japan)")
    assert completeness._home("mark3") == "Japan" and completeness._home("sms") == "USA"


def test_search_finds_a_game_by_the_name_it_had_elsewhere(tmp_path, monkeypatch):
    """Wonder Boy III was Dragon's Curse on the TurboGrafx-16 and Adventure Island on the PC
    Engine (Wikidata's other names, games.aka): searching Wonder Boy finds them."""
    from app import wikidata
    src = db.run("INSERT INTO sources(kind, name, path) VALUES('local', 'roms', ?)", (str(tmp_path),)).lastrowid
    fid = db.run("INSERT INTO folders(source_id, path, system_id) VALUES(?, 'TG16', 'tg16')", (src,)).lastrowid
    add = lambda t: db.run("INSERT INTO games(folder_id, system_id, rel_path, file_name, title, sort_title, extra_files)"
                           " VALUES(?,'tg16',?,?,?,?,'{}')", (fid, t + ".pce", t + ".pce", t, t.lower())).lastrowid
    curse, bonk = add("Dragon's Curse"), add("Bonk's Adventure")
    db.set_setting("enabled_systems", ["tg16"])
    items = [[["Adventure Island", "Dragon's Curse", "Wonder Boy III: The Dragon's Trap"], ["platform game"]],
             [["Bonk's Adventure", "PC Genjin"], []]]
    monkeypatch.setattr(wikidata, "_items", lambda sid: items if sid == "tg16" else [])
    assert wikidata.fill_other_names() == 2
    assert wikidata.fill_other_names() == 0          # unchanged the second time
    assert db.q1("SELECT aka FROM games WHERE id=?", (curse,))["aka"] == "Adventure Island\nWonder Boy III: The Dragon's Trap"
    found = client.get("/api/games", params={"q": "wonder boy"}).json()
    assert [g["id"] for g in found] == [curse]
    assert [g["id"] for g in client.get("/api/games", params={"q": "genjin"}).json()] == [bonk]
    assert [g["id"] for g in client.get("/api/games", params={"q": "dragon"}).json()] == [curse]   # its own title still
    assert client.get(f"/api/games/{curse}").json()["aka"] == ["Adventure Island", "Wonder Boy III: The Dragon's Trap"]
