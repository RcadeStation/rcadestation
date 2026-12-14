"""Run with: python -m pytest tools/boottest (needs playwright, no browser)."""
import runner


def screen(ink, bg="0"):
    cells = [bg] * 1200
    for i, v in ink.items():
        cells[i] = v
    return "".join(cells)


READY = screen({i: "c" for i in range(100, 140)})


def test_same_screen():
    assert runner.looks_like(READY, [READY])
    assert runner.looks_like(READY[:139] + "0" + READY[140:], [READY])         # a blinking cursor


def test_other_screens():
    assert not runner.looks_like(screen({}), [READY])                          # mostly background, but not the same
    assert not runner.looks_like(screen({i: "c" for i in range(100, 180)}), [READY])
    assert not runner.looks_like(READY, [])


def test_slower():
    assert runner.slower({"ms_frame": 8}, {"ms_frame": 5})
    assert not runner.slower({"ms_frame": 1.6}, {"ms_frame": 1})               # under a millisecond: noise
    assert runner.slower({"ms_frame": 5, "fps": 50}, {"ms_frame": 5, "fps": 60})
    assert not runner.slower({}, {"ms_frame": 5})
