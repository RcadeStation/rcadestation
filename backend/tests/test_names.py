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
    assert suggest_system("Sony - Playstation 3") is None
    assert suggest_system("SNK - Neo Geo Pocket Color") == "ngpc"
    assert suggest_system("Commodore - 64 (Tapes)") == "c64"
