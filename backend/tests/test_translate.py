"""The translator's text: what it sends, what it caches.
Run with: cd backend && python -m pytest tests"""
import os
import tempfile

os.environ.setdefault("RCADE_DATA", tempfile.mkdtemp(prefix="rcade-test-"))

from app import db, translate  # noqa: E402


def test_voicing_marks_read_apart_are_put_back():
    """OCR and tile readers name a ゛ drawn in a cell of its own as ` ' or ": the translator
    gets the letter it belongs to (Bodycon Quest's け`ーむて`, ゲームで), never the mark."""
    m = translate.marks
    assert m("け`ーむて`、すく2のAメンをセットしてね") == "げーむで、すく2のAメンをセットしてね"
    assert m("セットシテクタ\"サイ") == "セットシテクダサイ"
    assert m("は°ーてぃー") == "ぱーてぃー"
    assert m("ウ゛ァ") == "ヴァ"
    # a letter with its mark already: the extra one goes (The Black Onyx's ど"の, えらび")
    assert m("ど\"の PLAYERも えらび\" ますか?") == "どの PLAYERも えらび ますか?"
    # a letter that takes no mark: a " after it may be a quote, and stays
    assert m("の\"") == "の\""
    assert m("ふつうの テキスト") == "ふつうの テキスト"
    # curly quotes too (Nekkyuu Koushien's ほっかいと”う)
    assert m("ほっかいと”う みなみ") == "ほっかいどう みなみ"
    assert m("ほんこ“ENGLISH") == "ほんごENGLISH"


def test_a_long_vowel_mark_read_as_one_is_put_back():
    """一 after a kana is ー (外部めもり一: "external memory", not "memory one"), unless a kanji
    or つ follows, where it counts (もう一度, あと一つ)."""
    m = translate.marks
    assert m("外部めもり一") == "外部めもりー"
    assert m("ス一パ一マリオ") == "スーパーマリオ"
    assert m("そ一だね！") == "そーだね！"
    assert m("もう一度") == "もう一度"
    assert m("あと一つ") == "あと一つ"
    assert m("一人で行く") == "一人で行く"         # (no kana before it)
    assert m("第一章") == "第一章"


def test_the_translator_gets_the_marks_put_back_but_the_cache_keeps_what_was_read(monkeypatch):
    sent = []
    monkeypatch.setattr(translate, "_openai", lambda text, context, cfg: sent.append((text, context)) or "Set disk 2, side A")
    monkeypatch.setattr(translate, "config", lambda: {"provider": "openai", "openai_url": "http://x/v1", "openai_model": "m", "openai_key": ""})
    game = {"id": 4242, "title": "Bodycon Quest (Japan)", "system_id": "fds"}
    r = translate.translate(game, "け`ーむて`、すく2のAメンをセットしてね", 1, ocr=True,
                            menu=True, options=["タ\"ーク", "は°ーてぃー"])
    assert r["text"] == "Set disk 2, side A"
    assert sent[0][0] == "げーむで、すく2のAメンをセットしてね"
    assert "ダーク / ぱーてぃー" in sent[0][1]
    # asked again as read: from the cache, nothing sent
    assert translate.translate(game, "け`ーむて`、すく2のAメンをセットしてね", 1)["cached"]
    assert len(sent) == 1


def test_a_katakana_that_looks_like_its_hiragana_between_hiragana_is_the_hiragana():
    from app.translate import marks as m
    assert m("ひだリうでパーツ") == "ひだりうでパーツ"
    assert m("データーをっくリます。") == "データーをっくります。"
    assert m("うしろへべつのみち") == "うしろへべつのみち"
    # in katakana, or next to it, it stays
    assert m("リザレクトラ") == "リザレクトラ" and m("ヘルメットをかぶる") == "ヘルメットをかぶる"
    assert m("ぼくはリナ") == "ぼくはリナ"


def test_a_line_read_again_with_a_space_or_dots_more_or_less_comes_from_the_cache(monkeypatch):
    sent = []
    monkeypatch.setattr(translate, "_openai", lambda text, context, cfg: sent.append(text) or "Shall we get going?")
    monkeypatch.setattr(translate, "config", lambda: {"provider": "openai", "openai_url": "http://x/v1", "openai_model": "m", "openai_key": ""})
    game = {"id": 4243, "title": "Dragon Quest VI (Japan)", "system_id": "sfc"}
    assert not translate.translate(game, "「さてそろそろいかないか？", 1)["cached"]
    for again in ("「さて そろそろ いかないか？", "「さて　そろそろ…いかないか？"):
        r = translate.translate(game, again, 1)
        assert r["cached"] and r["text"] == "Shall we get going?"
    assert sent == ["「さてそろそろいかないか？"]
    # different words are still translated, and a line of dots alone matches nothing
    translate.translate(game, "「さてそろそろいくか？", 1)
    translate.translate(game, "……", 1)
    assert len(sent) == 3

