from app.names import display_title, norm, pick_best
from app.systems import suggest_system


def test_titles():
    assert display_title("Legend of Zelda, The (USA)") == "The Legend of Zelda"
    assert norm("Caesar's Palace") == norm("Caesars Palace (USA)")
    assert norm("Batman & Robin (USA)") == norm("Batman _ Robin (USA)") == norm("Batman and Robin")
    assert norm("Final Fantasy VII") == norm("Final Fantasy 7")


def test_pick_best_prefers_clean_usa():
    c = ["Base Wars (1991)(Ultra)(US)[b]", "Base Wars (Japan)", "Base Wars (USA)"]
    assert pick_best(c, "Base Wars") == "Base Wars (USA)"


def test_folder_suggestions():
    assert suggest_system("Nintendo - Super Nintendo Entertainment System") == "snes"
    assert suggest_system("Nintendo - Nintendo Entertainment System") == "nes"
    assert suggest_system("Sony - Playstation 3") == "ps3"
    assert suggest_system("Nintendo - Switch") == "switch"
    assert suggest_system("SNK - Neo Geo Pocket Color") == "ngpc"
    assert suggest_system("Commodore - 64 (Tapes)") == "c64"


def test_folder_suggestions_japanese_machines():
    """A folder named for both machines (libretro's) is the western system; one named
    for Japan's machine alone is that machine."""
    both = {"Sega - Master System - Mark III": "sms", "Sega - Mega Drive - Genesis": "md",
            "Sega - Mega-CD - Sega CD": "segacd", "Nintendo - Nintendo Entertainment System": "nes",
            "Nintendo - Super Nintendo Entertainment System": "snes",
            # the names RcadeStation gave new folders before
            "Genesis - Mega Drive": "md", "Sega CD - Mega-CD": "segacd"}
    japan = {"Sega - Mark III": "mark3", "Sega - Mega Drive": "megadrive", "Mega-CD": "megacd",
             "Nintendo - Famicom": "famicom", "Nintendo - Super Famicom": "sfc"}
    disk = {"Nintendo - Famicom Disk System": "fds", "Nintendo - Family Computer Disk System": "fds"}
    for name, sid in {**both, **japan, **disk}.items():
        assert suggest_system(name) == sid, name


def test_japanese_machines_share_their_western_systems_parts():
    from app.systems import BY_ID, base_id, by_system, family
    for sid, west in {"mark3": "sms", "megadrive": "md", "megacd": "segacd", "famicom": "nes", "sfc": "snes"}.items():
        s, w = BY_ID[sid], BY_ID[west]
        assert base_id(sid) == west and base_id(west) == west
        assert (s.core, s.exts, s.thumbs, s.disc) == (w.core, w.exts, w.thumbs, w.disc)
        assert family(sid) == family(west) == {sid, west}
    assert [b.name for b in BY_ID["megacd"].bios if b.required] == ["bios_CD_J.bin"]
    assert [b.name for b in BY_ID["mark3"].bios] == ["bios_J.sms"]
    assert by_system({"sms": 11}, "mark3") == 11 and by_system({"sms": 11, "mark3": 3}, "mark3") == 3
    assert base_id("fds") == "fds" and family("fds") == {"fds"}


def test_missing_list_keys():
    """The missing-games list finds a game under the names libraries give it."""
    from app.completeness import _keys, _owned
    _lib = _keys
    same = [("Princess Tomato in the Salad Kingdom", "Princess Tomato in Salad Kingdom"),
            ("Empereur, L'", "L'Empereur"),
            ("Snow Brothers", "Snow Bros."),
            ("Adventure Island II", "Hudson's Adventure Island 2"),
            ("Garry Kitchen's Battletank", "Battletank"),
            ("Chris Evert & Ivan Lendl in Top Players' Tennis", "Chris Evert & Ivan Lendl - Top Players' Tennis"),
            ("Digger T. Rock - The Legend of the Lost City", "Digger - The Legend of the Lost City"),
            ("Addams Family, The - Pugsley's Scavenger Hunt", "The Addams Family - Pugsley's Scavenger Hunt"),
            ("Abadox", "Abadox - The Deadly Inner War"),
            ("Fisher-Price - Perfect Fit", "Perfect Fit")]
    for a, b in same:
        assert _owned(a, _lib(b)), (a, b)
    apart = [("Wheel of Fortune Featuring Vanna White", "Wheel of Fortune"),
             ("Adventure Island II", "Adventure Island 3"),
             ("Mickey's Safari in Letterland", "Mickey's Adventure in Numberland"),
             ("Saban's Power Rangers - Time Force", "Power Rangers - Lightspeed Rescue"),
             ("Sesame Street - Elmo's ABCs", "Sesame Street - The Adventures of Elmo in Grouchland"),
             ("Nazoler Land - Daisangou", "Nazoler Land - Dainigou")]
    for a, b in apart:
        assert not _owned(a, _lib(b)), (a, b)
