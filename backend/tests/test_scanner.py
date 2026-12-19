"""Run with: cd backend && python -m pytest tests"""
from app.scanner import group_files
from app.storage import Entry


class FakeSrc:
    files = {
        "FF7 (USA) (Disc 1).cue": 'FILE "FF7 (USA) (Disc 1).bin" BINARY\n',
        "FF7 (USA) (Disc 2).cue": 'FILE "FF7 (USA) (Disc 2).bin" BINARY\n',
        "Set.m3u": "Set (Disc 1).chd\nSet (Disc 2).chd\n",
    }

    def read_text(self, p, limit=0):
        return self.files[p]


def run(names):
    es = [Entry(n, n, False, 100, 0) for n in names]
    return {g["main"].path: g for g in group_files(FakeSrc(), es, {"cue", "chd", "m3u", "pbp", "iso"}, True, "psx")}


def test_disc_grouping():
    games = run(["R (Japan) (Disc 1).chd", "R (Japan) (Disc 2) (Photo Album).chd", "Crash (USA).chd",
                 "FF7 (USA) (Disc 1).cue", "FF7 (USA) (Disc 1).bin", "FF7 (USA) (Disc 2).cue", "FF7 (USA) (Disc 2).bin",
                 "Set.m3u", "Set (Disc 1).chd", "Set (Disc 2).chd", "Lone (Disc 2).chd"])
    assert set(games) == {"Set.m3u", "Crash (USA).chd", "FF7 (USA) (Disc 1).cue", "R (Japan) (Disc 1).chd", "Lone (Disc 2).chd"}
    assert games["FF7 (USA) (Disc 1).cue"]["multi"] == ["FF7 (USA) (Disc 1).cue", "FF7 (USA) (Disc 2).cue"]
    assert "FF7 (USA) (Disc 2).bin" in games["FF7 (USA) (Disc 1).cue"]["extra"]
    assert games["Lone (Disc 2).chd"].get("multi") is None
    assert games["Set.m3u"]["extra"] == ["Set (Disc 1).chd", "Set (Disc 2).chd"]


def test_lettered_and_roman_discs():
    """PC-FX sets name discs "(Disc A)" / "(Disc II)": they group like numbers."""
    from app.scanner import DISC_RE, _disc_no
    for name, n in [("Voice Paradise (Japan) (Disc A)", 1), ("Voice Paradise (Japan) (Disc B)", 2),
                    ("Zoku Hatsukoi Monogatari (Japan) (Disc II)", 2), ("Game (CD 1 of 3)", 1),
                    ("Game - Disc 3 (USA)", 3), ("Game (Disc IV)", 4)]:
        assert _disc_no(DISC_RE.search(name)) == n, name
    assert DISC_RE.search("Doom (Japan) (Disc Ichi)") is None
