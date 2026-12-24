"""Screen OCR's picture rules (no recognizer needed): lines drawn with no row between them,
marks drawn in a space of their own, a menu's cursor, a thin window edge across a line."""
import os
import tempfile

import numpy as np

os.environ.setdefault("RCADE_DATA", tempfile.mkdtemp(prefix="rcade-test-"))

from app import screenocr  # noqa: E402


def bits(rows):
    return np.array([[c == "#" for c in r] for r in rows], dtype=np.uint8)


def test_a_mark_in_its_own_space_goes_up_to_its_letter():
    # テ (7 wide, 7 high), a space, ゛ in the top rows, then ー: the space between テ and ゛ goes
    line = bits([
        ".#####..#.#........",
        ".........#.#.......",
        "#######............",
        "...#.........#####.",
        "...#...............",
        "..#................",
        ".#.................",
    ])
    moved = screenocr._marks(line)
    assert moved is not None and moved.shape == (7, 18)
    assert "".join("#" if v else "." for v in moved[0]) == ".#####.#.#........"


def test_no_marks_no_change():
    line = bits([
        "#######..#######",
        "...#.......#....",
        "...#.......#....",
        "...#.......#....",
        "...#.......#....",
        "...#.......#....",
        "...#.......#....",
    ])
    assert screenocr._marks(line) is None


def test_voiced_letters_counted():
    assert screenocr._voiced("テーター") == 0
    assert screenocr._voiced("データー") == 1
    assert screenocr._voiced("バックアップ") == 2


def test_a_cursor_before_the_text_is_left_out():
    line = bits([
        "#......#######",
        ".#.....#.....#",
        "..#....#.....#",
        "...#...#.....#",
        "..#....#.....#",
        ".#.....#.....#",
        "#......#######",
    ])
    assert screenocr._cursor(line) == 7
    # a letter first (not a cursor's shape): nothing left out
    assert screenocr._cursor(bits([
        "####...####",
        "#..#...#..#",
        "####...####",
        "#..#...#..#",
        "####...####",
    ])) is None


def test_lines_one_under_another_part_at_the_emptiest_row():
    lum = np.zeros((40, 60))
    lum[10:17, 5:55:2] = 255          # upper line's letters (strokes, paper between them)
    lum[17, 50:53] = 255              # a mark of the lower line, in the one row between
    lum[18:25, 5:55:2] = 255          # lower line
    lim = screenocr._bounds(lum, [[5, 9, 55, 19], [5, 15, 55, 26]])
    assert lim[0][1] == 16 and lim[1][0] == 17


def test_lines_apart_keep_their_rows():
    lum = np.zeros((60, 60))
    lim = screenocr._bounds(lum, [[5, 9, 55, 17], [5, 30, 55, 38]])
    assert lim == [[0, 59], [0, 59]]


def test_a_thin_window_edge_splits_a_line():
    lum = np.zeros((40, 80))
    lum[:, 20:22] = 200               # a window's edge, top to bottom
    lum[15:20, 8:12] = 255            # another window's #
    lum[15:20, 30:70] = 255           # the text
    parts = screenocr._split_cols(lum, [6, 13, 72, 22])
    assert len(parts) == 2 and parts[0][2] < 20 and parts[1][0] >= 22


def test_a_menus_second_column_stays_a_line_of_its_own():
    # three rows of two items, the right ones all starting at x=176 (Sorcerian's menu)
    rects = []
    for y in (70, 86, 102):
        rects += [[30, y, 150, y + 18], [176, y, 284, y + 18]]
    lines = screenocr._merge(rects, np.zeros((240, 320)))
    assert len(lines) == 6 and all(l[2] - l[0] < 130 for l in lines)


def test_a_line_in_pieces_still_joins():
    lines = screenocr._merge([[30, 70, 100, 88], [112, 70, 180, 88]], np.zeros((240, 320)))
    assert lines == [[30, 70, 180, 88]]


def _window_menu():
    """A light window with a dark frame on a dark screen, three menu lines of letter-like ink,
    16 rows apart (Langrisser Millennium's スタート / ロード / オプション)."""
    lum = np.full((144, 224), 57.0)
    lum[60:130, 50:170] = 57.0          # frame
    lum[62:128, 52:168] = 156.0         # paper
    for y in (72, 88, 104):
        for x in range(70, 130, 12):
            lum[y:y + 12, x:x + 2] = 57.0
            lum[y + 5:y + 7, x:x + 9] = 57.0
    return lum


def test_lines_of_a_window_the_detector_missed_are_found():
    lum = _window_menu()
    found = screenocr._siblings(lum, [[70, 104, 129, 115]])          # only the bottom one was seen
    assert sorted(q[1] for q in found) == [72, 88]
    assert all(q[0] == 70 and 126 <= q[2] <= 130 and q[3] - q[1] == 11 for q in found)


def test_no_lines_made_up_from_a_picture_or_past_the_frame():
    lum = _window_menu()
    lum[66:100, 60:160] = np.indices((34, 100)).sum(0) % 7 * 30       # a picture over the upper lines
    assert screenocr._siblings(lum, [[70, 104, 129, 115]]) == []
    # a line on the screen itself (no window round it): nothing looked for
    assert screenocr._siblings(np.zeros((144, 224)), [[70, 104, 129, 115]]) == []


def test_columns_crossing_each_other_are_rows_cut_across():
    # Might and Magic III's stats at the game's size: three "columns", a letter of each row wide, overlapping
    assert screenocr._crossed([[228, 91, 248, 205], [241, 104, 267, 207], [267, 100, 302, 195]])
    # real columns of text stand side by side
    assert not screenocr._crossed([[116, 26, 135, 119], [98, 25, 123 - 8, 131], [71, 24, 90, 130]])
    assert not screenocr._crossed([[10, 10, 30, 200]])


def _outlined():
    """White strokes a pixel wide in a dark edge, on black: two letters, each mostly edge."""
    rgb = np.zeros((30, 60, 3), np.uint8)
    for x0 in (10, 30):
        rgb[8:22, x0:x0 + 14] = (107, 0, 107)            # the edge fills the letter's box
        for y in range(9, 21, 2):
            rgb[y, x0 + 1:x0 + 13] = 255                 # strokes, one row apart
    return rgb, rgb.mean(-1)


def test_outlined_letters_offer_their_strokes_alone():
    rgb, lum = _outlined()
    cut = screenocr._cut(lum, rgb, [9, 7, 45, 23])
    assert cut and "core" in cut[7]
    ink = np.frombuffer(cut[6], np.uint8).reshape(cut[5], cut[4])
    core = np.frombuffer(cut[7]["core"], np.uint8).reshape(cut[5], cut[4])
    assert 0 < core.sum() < ink.sum()


def test_the_paper_round_dense_letters_says_which_side_they_are():
    rgb, lum = _outlined()             # more letter than paper in the box: still light letters
    cut = screenocr._cut(lum, rgb, [9, 7, 45, 23])
    assert cut[7]["bg"] == [0, 0, 0] and cut[7]["fg"][0] > 100


def test_an_unsure_line_in_a_block_of_sure_ones_is_translated_a_lone_one_isnt():
    """黒渦高校に read 黑禍高校に at 0.61 between three columns read surely: part of the story.
    The same reading on its own, or of another size or way round, is left out."""
    col = lambda x, t, s, **k: {"x0": x, "y0": 25, "x1": x + 20, "y1": 125, "text": t, "score": s, "agreed": False, "vertical": True, **k}
    story = [col(116, "町を見おろす", 0.98), col(98, "山の中腹に建っ", 0.76), col(84, "黑禍高校に", 0.61), col(71, "通っています", 0.78)]
    screenocr._beside(story)
    assert story[2].get("beside") and not any(l.get("beside") for l in story[:2] + story[3:])
    alone = [col(84, "黑禍高校に", 0.61)]
    screenocr._beside(alone)
    assert not alone[0].get("beside")
    row = lambda y, t, s, h=12, x=40: {"x0": x, "y0": y, "x1": x + 150, "y1": y + h, "text": t, "score": s, "agreed": False}
    mixed = [col(116, "町を見おろす", 0.98), row(30, "黑禍高校に", 0.61)]     # a row beside a column
    far = [row(30, "セーブしますか", 0.9), row(80, "黑禍高校に", 0.61)]         # three lines away
    small = [row(30, "セーブしますか", 0.9), row(44, "黑禍高校に", 0.61, h=30)]  # another size
    noise = [row(30, "セーブしますか", 0.9), row(44, "萬算算算", 0.25)]          # a picture read as letters
    for case in (mixed, far, small, noise):
        screenocr._beside(case)
        assert not case[1].get("beside")
    under = [row(30, "メモリーカード1に", 0.9), row(44, "セチブデッスタがありませんね", 0.74)]
    screenocr._beside(under)
    assert under[1].get("beside")


def _glyph(rows):
    return np.array([[1 if c == "#" else 0 for c in r] for r in rows], np.uint8)


def test_a_ring_over_a_letter_read_with_dakuten_makes_it_handakuten():
    # Sorcerian's パ (14 px): a ring of its own up at the right, read by the recognizer as バ
    pa = _glyph([
        "..............",
        "..........#...",
        ".........#.#..",
        "...#.......#..",
        "...##..#......",
        "...#...##.....",
        "..#.....#.....",
        "..#.....##....",
        "..#......#....",
        ".#.......##...",
        ".#........#...",
        "#.........##..",
        "#..........#..",
        "..............",
    ])
    pa[2:4, 10:12] = 0; pa[1, 10] = 1; pa[2, 9] = 1; pa[2, 11] = 1; pa[3, 10] = 1   # a diamond round one dot
    best = {"text": "バー", "score": 0.9, "agreed": False, "chars": ["バ", "ー"], "at": [7.0, 20.0]}
    wide = np.zeros((14, 28), np.uint8); wide[:, :14] = pa
    assert screenocr._handaku(best, wide)["text"] == "パー"
    # ゛: two strokes, open: stays
    ba = pa.copy(); ba[0:5, 8:14] = 0; ba[1:3, 9] = 1; ba[1:3, 11] = 1
    wide[:, :14] = ba
    assert screenocr._handaku(best, wide)["text"] == "バー"
    # a gap the letter's own strokes close (ば in some fonts): its ink is the whole letter, stays
    body = np.zeros((14, 28), np.uint8)
    body[3, 4:12] = 1; body[2:12, 4] = 1; body[2:12, 11] = 1; body[11, 4:12] = 1; body[5, 6] = 0
    gap = body.copy(); gap[3:6, 6:9] = 1; gap[4, 7] = 0          # a one-pixel hole inside the letter
    assert screenocr._handaku({**best, "text": "ばー", "chars": ["ば", "ー"]}, gap)["text"] == "ばー"
    # letters and text that don't line up: left alone
    assert screenocr._handaku({**best, "chars": ["バ"]}, wide)["text"] == "バー"


def test_a_chinese_form_of_a_letter_is_put_in_its_japanese_form():
    assert screenocr._japanese("性别：男性") == "性別：男性"
    assert screenocr._japanese("黑渦町 各柱设定") == "黒渦町 各柱設定"
    # letters Japanese has (in Shift-JIS), old forms too, are never changed
    text = "これは日本語です。戰士 風雲絵卷 ゲームを はじめる"
    assert screenocr._japanese(text) == text
    for a, b in screenocr._CN_JA.items():
        try:
            chr(a).encode("shift_jis")
            raise AssertionError(f"{chr(a)} is a Japanese letter")
        except UnicodeEncodeError:
            pass
        (b if isinstance(b, str) else chr(b)).encode("shift_jis")


def test_warm_up_reads_a_made_up_screen_and_leaves_no_cache(monkeypatch):
    seen = []
    monkeypatch.setattr(screenocr, "read_screen", lambda png: seen.append(png[:8]) or {"lines": []})
    screenocr._cache["x"] = {}
    screenocr.warm()
    assert seen == [b"\x89PNG\r\n\x1a\n"] and not screenocr._cache


def test_letters_between_paper_and_something_darker_are_still_cut():
    # High School! Kimengumi's 音楽室: yellow paper (.), magenta letters (m), a blue arrow (n) and
    # the green corridor (#) in the detector's box. The brightness cut fell between the dark
    # bits and the letters, which went with the paper: the label was never read
    rows = [
        "........................................................#.",
        "........................................................#.",
        "........................................................#.",
        "........................................................#.",
        "........................................................#.",
        "........................................................#.",
        "........................................................#.",
        "........................................................#.",
        "............mm............mm............mm..............#.",
        ".............mm............mm............mm.............#.",
        ".........mmmmmmmmmm...mm.mmmmmm.mm..mmmmmmmmmmmm........#.",
        "...........mm..mm......mmmm..mmmm...mm........mm........#.",
        "............m.mm........mmmmmmmm....mm.mmmmmm.mm........#.",
        "............mmm........mmmm..mmmm...mm...mm...mm........#.",
        "........mmmmmmmmmmmm..mm.mmmmmm.mm......mm..............#.",
        ".........................mm..mm........mm....m..........#.",
        "..........mmmmmmmm.........mm........mmmmmmmmmm.........#.",
        "..........mm....mm....mmmmmmmmmmmm.......mm...m.........#.",
        "..........mm....mm........mmmm...........mm.............#.",
        "..........mmmmmmmm.......mmmmmm......mmmmmmmmmm.........#.",
        "..........mm....mm......mm.mm.mm.........mm.............#.",
        "..........mm....mm.....mm..mm..mm........mm.............#.",
        "..........mmmmmmmm....mm...mm...mm.......mm.............#.",
        "..........mm....mm....m....mm....m..mmmmmmmmmmmm........#.",
        "........................................................#.",
        "........................................................#.",
        "........................................................#.",
        "........................................................#.",
        "........................................................#.",
        "........................................................#.",
        "........................................................#.",
        "........................................................#.",
        "...........nn..............................nn...........#.",
        "..........nnnn............................nnnn..........#.",
    ]
    color = {".": (255, 255, 82), "m": (173, 0, 173), "n": (0, 85, 255), "#": (0, 85, 0)}
    rgb = np.array([[color[c] for c in r] for r in rows], dtype=np.uint8)
    lum = rgb.mean(-1)
    cut = screenocr._cut(lum, rgb, [2, 1, 55, 31])
    assert cut is not None
    assert cut[:4] == (8, 8, 48, 24)                # the three letters, not the corridor
