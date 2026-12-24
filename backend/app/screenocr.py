"""Reading the text on a whole game screen (any system), for live translation.

The Famicom reader (player/nestext.js) knows each letter from the console's own tiles. Other
systems draw text in ways a player can't follow tile by tile, so for them the player sends a
screenshot (the core's own picture, at its own size) when the screen holds still, and this
finds the text on it and reads it:

1. The picture is put back in proportion (PC-FX draws 4x wide, some cores 2x), a small one
   (a handheld's) made twice as big, and the text detector (PP-OCRv6 det, small) finds the
   lines of text in it. Kept near the game's own size (at most 640 wide): enlarged more, the
   detector was slower and missed or split more lines.
2. A detected box often stops short of a line's ends (a … or !? at the start, a thin last
   letter): each line is widened to wherever its ink goes on, on the line's own background.
3. Each line is cut from the picture at the game's size and made two-color (its letters
   against its background), then read (ocr.read_bits, PP-OCRv6 rec, medium). A column of
   text (written top to bottom) is read turned on its side.

Nothing is stored but a cache of recent screens; nothing leaves the server.
"""
from __future__ import annotations

import base64
import hashlib
import io
import logging
import math
import re
import threading
import time
from collections import OrderedDict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from . import ocr
from .auth import require_user

log = logging.getLogger("rcade.screenocr")
router = APIRouter(prefix="/api")

MAX_BYTES = 600_000
MAX_W, MAX_H = 1280, 640
SCREENS_PER_MIN = 40
_det = None
_det_lock = threading.Lock()
_cache: OrderedDict[str, dict] = OrderedDict()
_recent: dict[int, list[float]] = {}


def _detector():
    global _det
    if _det is None:
        from rapidocr import RapidOCR
        ocr.no_spin()
        params = {"Global.log_level": "error", "Det.limit_side_len": 640, "Det.limit_type": "max"}
        clean = ocr.CLEAN_MODELS / "PP-OCRv6_det_small.onnx"
        if clean.is_file():
            params["Det.model_path"] = str(clean)
        _det = RapidOCR(params=params)
    return _det


def _proportion(im):
    """The picture as a player sees it: a frame drawn 2x or 4x wide is narrowed to 4:3."""
    w, h = im.size
    if w / h > 2.2:
        from PIL import Image
        im = im.resize((round(h * 4 / 3), h), Image.LANCZOS)
    return im


def _split_cols(lum, r):
    """A detected line running across two windows (Might and Magic III's 種族：人間 | 性別：男性,
    each field in a panel of its own): cut where a band of columns isn't the line's background
    at all, a frame or the picture between the panels. Letters never fill a column top to
    bottom four columns running; a window's border or the stone between panels does."""
    import numpy as np
    x0, y0, x1, y1 = (max(0, int(round(v))) for v in r)
    box = lum[y0:y1 + 1, x0:x1 + 1]
    if box.shape[0] < 6 or box.shape[1] < 16:
        return [r]
    bg = _paper(box)
    if bg is None:              # text over a picture (a story's opening, a logo): left whole
        return [r]
    far = np.abs(box - bg)
    # (outlined letters, Sorcerian's, fill their columns top to bottom too: a column holding the
    # letters' own color, as far from the paper as anything in the line, is theirs)
    lettered = (far >= far.max() - 30).any(0)
    foreign = ((far > 25).mean(0) > 0.8) & ~lettered
    runs, start = [], None
    for i, v in enumerate(list(foreign) + [False]):
        if v and start is None:
            start = i
        elif not v and start is not None:
            if i - start >= 4 and start > 0 and i < len(foreign):   # (inside the line, not its ends)
                runs.append((start, i - 1))
            start = None
    if not runs:
        rule = _rule(lum, x0, y0, box, bg)
        if rule is None:
            return [r]
        a, b = rule              # (a thin edge: what's left of it is another window's, however small)
        rest = np.nonzero(np.abs(box[:, b + 1:] - bg).max(0) > 25)[0]
        if not len(rest):
            return [r]
        right = [x0 + b + 1 + int(rest[0]), r[1], r[2], r[3]]
        return [[r[0], r[1], x0 + a - 1, r[3]]] + _split_cols(lum, right)
    a, b = runs[0]
    # past the band: where the next window's paper starts again
    rest = np.nonzero(~((np.abs(box[:, b + 1:] - bg) > 25).mean(0) > 0.5))[0]
    h = box.shape[0]
    if a < h or not len(rest) or box.shape[1] - (b + 1 + rest[0]) < h:
        return [r]                     # (a piece shorter than a letter: no window of its own)
    right = [x0 + b + 1 + int(rest[0]), r[1], r[2], r[3]]
    return [[r[0], r[1], x0 + a - 1, r[3]]] + _split_cols(lum, right)


def _rule(lum, x0, y0, box, bg):
    """A window's thin edge across a line (Shin Megami Tensei's: a panel's # beside the text
    window, a 2-pixel line between them): 1-3 columns not the background all the way down the
    line that go on, the same shade, above and below it. A letter's stroke stops with the line.
    (first, last) column in the box, or None."""
    import numpy as np
    H = lum.shape[0]
    h, w = box.shape
    k = max(3, h // 2)
    if y0 - k < 0 or y0 + h + k > H:
        return None
    solid = (np.abs(box - bg) > 25).mean(0) >= 0.95
    for x in range(2, w - 2):
        if not solid[x] or solid[x - 1] and x > 2:
            continue
        e = x
        while e + 1 < w and solid[e + 1]:
            e += 1
        if e - x > 2:
            continue
        ok = True
        for c in range(x, e + 1):
            m = float(np.median(box[:, c]))
            col = lum[y0 - k:y0, x0 + c].tolist() + lum[y0 + h:y0 + h + k, x0 + c].tolist()
            if (np.abs(np.array(col) - m) <= 25).mean() < 0.9:
                ok = False
                break
        if ok:
            return x, e
    return None


def _paper(box):
    """A line's background when it's a window's (one flat shade round the letters), else None."""
    import numpy as np
    vals, counts = np.unique((box // 8).astype(int), return_counts=True)
    bg = float(vals[counts.argmax()] * 8 + 4)
    return bg if (np.abs(box - bg) <= 12).mean() >= 0.55 else None


def _open(lum, a, b) -> bool:
    """Is there nothing but the text's own background between rects a and b ([x0, y0, x1, y1],
    side by side or one over the other)? A window's frame or the picture between them (Might and
    Magic III's fields, each in a panel of its own, on stone) means they're separate texts."""
    import numpy as np
    if lum is None:
        return True
    H, W = lum.shape
    if b[0] >= a[2] or a[0] >= b[2]:                       # side by side: the columns between
        l, r = (a, b) if a[0] < b[0] else (b, a)
        x0, x1 = int(round(l[2])) + 1, int(round(r[0])) - 1
        y0, y1 = int(round(max(a[1], b[1]))), int(round(min(a[3], b[3])))
    else:                                                  # one over the other: the rows between
        t, u = (a, b) if a[1] < b[1] else (b, a)
        y0, y1 = int(round(t[3])) + 1, int(round(u[1])) - 1
        x0, x1 = int(round(max(a[0], b[0]))), int(round(min(a[2], b[2])))
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W - 1, x1), min(H - 1, y1)
    if x1 < x0 or y1 < y0:
        return True                                        # touching
    gap = lum[y0:y1 + 1, x0:x1 + 1]
    # the text's background: the flat shade round the letters
    edges = []
    for r in (a, b):
        rx0, ry0, rx1, ry1 = (max(0, int(round(v))) for v in r)
        box = lum[ry0:min(H, ry1 + 1), rx0:min(W, rx1 + 1)]
        if box.size:
            edges.append(box.ravel())      # (all of it: a detected box's edge rows are often the frame's)
    if not edges:
        return True
    bg = _paper(np.concatenate(edges)[None, :])
    if bg is None:              # text over a picture: no window to tell apart
        return True
    return float((np.abs(gap - bg) > 25).mean()) <= 0.35


def _panels(lum, rects) -> list:
    """Which lines (rects, top to bottom) share a window: lines one over another with only their
    background between them. A number per line, the same for one window's."""
    import numpy as np
    n = len(rects)
    p = list(range(n))
    H, W = lum.shape
    paper = []
    for r in rects:
        x0, y0, x1, y1 = (max(0, int(round(v))) for v in r)
        box = lum[y0:min(H, y1 + 1), x0:min(W, x1 + 1)]
        paper.append(_paper(box) if box.size else None)

    def root(i):
        while p[i] != i:
            p[i] = p[p[i]]
            i = p[i]
        return i
    for i in range(n):
        for j in range(i + 1, n):
            a, b = rects[i], rects[j]
            h = max(a[3] - a[1], b[3] - b[1])
            if paper[i] is None or paper[j] is None or abs(paper[i] - paper[j]) > 16:
                continue
            if min(a[2], b[2]) > max(a[0], b[0]) and max(b[1] - a[3], a[1] - b[3]) <= 3.5 * h and _open(lum, a, b):
                p[root(i)] = root(j)
    # (text over a picture, not in a window: no panel, it goes with whatever is near)
    return [root(i) if paper[i] is not None else None for i in range(n)]


def _siblings(lum, rects) -> list:
    """Lines of a window the detector missed (Langrisser Millennium's menu: スタート and ロード
    over the オプション it found): bands of ink about as tall as a line it found, in the same
    window (its paper beside them and between), where nothing was found."""
    import numpy as np
    H, W = lum.shape
    have = [list(r) for r in rects]
    found = []
    for r in rects:
        x0, y0, x1, y1 = max(0, int(round(r[0]))), max(0, int(round(r[1]))), min(W - 1, int(round(r[2]))), min(H - 1, int(round(r[3])))
        h = y1 - y0 + 1
        if h < 7 or x1 - x0 < h:
            continue
        bg = _paper(lum[y0:y1 + 1, x0:x1 + 1])
        if bg is None:
            continue
        paper = np.abs(lum - bg) <= 12
        L, R = x0, x1                     # the window's inside at this line: paper out to its frame
        while L > 0 and paper[y0:y1 + 1, L - 1].mean() >= 0.9:
            L -= 1
        while R < W - 1 and paper[y0:y1 + 1, R + 1].mean() >= 0.9:
            R += 1
        if R - L < 2 * h:
            continue
        for step in (-1, 1):
            y = y0 - 1 if step < 0 else y1 + 1
            band = None
            while 0 <= y < H and abs(y - (y0 if step < 0 else y1)) <= 6 * h:
                row = paper[y, L:R + 1].mean()
                if row < 0.3:             # the window's edge
                    break
                if row < 0.995:           # ink in it
                    band = [y, y] if band is None else [min(band[0], y), max(band[1], y)]
                elif band is not None:    # a band ended: as tall as a line, and nothing found there?
                    a, b = band
                    band = None
                    if b - a + 1 > 1.5 * h:
                        break             # (a picture in the window: nothing past it is sure)
                    if b - a + 1 < 0.6 * h:
                        y += step
                        continue          # (a divider, a mark)
                    cols = np.nonzero((~paper[a:b + 1, L:R + 1]).any(0))[0]
                    q = [L + int(cols[0]), a, L + int(cols[-1]), b]
                    if q[2] - q[0] >= b - a and not any(_overlap(q, o) for o in have):
                        have.append(q)
                        found.append(q)
                y += step
    return found


def _crossed(rects) -> bool:
    """Columns overlapping their neighbors: rows of horizontal text the detector cut across
    (real columns stand side by side)."""
    xs = sorted(rects, key=lambda c: c[0])
    return any(min(a[2], b[2]) - max(a[0], b[0]) > 0.25 * min(a[2] - a[0], b[2] - b[0])
               for a, b in zip(xs, xs[1:]) if min(a[3], b[3]) > max(a[1], b[1]))


def _column(rects, x, row):
    """A menu's second column (Sorcerian's 時間を進める | キャラクターを見る | …): two pieces or more
    on other rows start where x does."""
    return sum(1 for q in rects if abs(q[0] - x) <= 3
               and min(q[3], row[3]) - max(q[1], row[1]) < 0.5 * min(q[3] - q[1], row[3] - row[1])) >= 2


def _merge(rects, lum=None):
    """Rects [x0, y0, x1, y1] on the same line (mostly the same rows, not far apart) as one; with
    the picture (lum), only when nothing but background lies between them, and not across the
    gap before a menu's column (pieces of other rows start at the same x)."""
    rects = sorted(rects, key=lambda r: (r[1] + r[3]) / 2)
    lines = []
    for r in rects:
        h = r[3] - r[1]
        for l in lines:
            lh = l[3] - l[1]
            over = min(r[3], l[3]) - max(r[1], l[1])
            gap = max(r[0] - l[2], l[0] - r[2])
            if (lum is not None and gap >= 0.5 * min(h, lh)
                    and _column(rects, r[0] if r[0] > l[0] else l[0], r)):
                continue
            if over > 0.5 * min(h, lh) and gap < 3 * max(h, lh) and _open(lum, l, r):
                l[0], l[1], l[2], l[3] = min(l[0], r[0]), min(l[1], r[1]), max(l[2], r[2]), max(l[3], r[3])
                break
        else:
            lines.append(list(r))
    return lines


def _lines(boxes, scale, lum=None):
    """Detected boxes (in the enlarged picture) as lines of text in the picture: ([x0, y0, x1, y1],
    vertical). A box much taller than wide is a column of text written top to bottom (tategaki)."""
    rows, cols = [], []
    for b in boxes:
        xs, ys = [p[0] / scale for p in b], [p[1] / scale for p in b]
        r = [min(xs), min(ys), max(xs), max(ys)]
        (cols if r[3] - r[1] >= 2 * (r[2] - r[0]) else rows).append(r)
    # a column is a line on its side: merged the same way, x and y swapped
    cols = [[c[1], c[0], c[3], c[2]] for c in _merge([[r[1], r[0], r[3], r[2]] for r in cols])]
    return [(r, False) for r in _merge(rows, lum)] + [(c, True) for c in cols]


def _split_rows(lum, r):
    """A detected box holding two lines or more (the detector draws one box around close lines,
    Death Bringer's and Dragon Knight's): cut apart at the rows with no ink between them. Ink is
    what differs from the box's edge (its background); a run of rows shorter than a third of the
    tallest is a mark (a dakuten line, an underline), kept with its neighbor."""
    import numpy as np
    x0, y0, x1, y1 = (max(0, int(round(v))) for v in r)
    box = lum[y0:y1 + 1, x0:x1 + 1]
    if box.shape[0] < 14 or box.shape[1] < 8:
        return [r]
    edge = np.concatenate([box[0], box[-1], box[:, 0], box[:, -1]])
    bg = float(np.median(edge))
    count = (np.abs(box - bg) > 48).sum(1)
    count[count > 0.85 * box.shape[1]] = 0       # a frame's edge drawn across the box: background
    # (lines drawn with no row between them, Death Bringer's: a row with a few dots of ink, the
    # bottom of a ゛ or a descender, parts them)
    inky = count > max(1, 0.12 * count.max())
    runs, start = [], None
    for i, v in enumerate(list(inky) + [False]):
        if v and start is None:
            start = i
        elif not v and start is not None:
            runs.append([start, i - 1])
            start = None
    if len(runs) < 2:
        return [r]
    tall = max(b - a + 1 for a, b in runs)
    if tall < 6:
        return [r]
    merged = []
    for a, b in runs:                     # marks join the run below them (a dakuten row over its line)
        if merged and (merged[-1][1] - merged[-1][0] + 1 < tall / 3):
            merged[-1][1] = b
        elif merged and b - a + 1 < tall / 3 and a - merged[-1][1] <= 2:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    lines = [m for m in merged if m[1] - m[0] + 1 >= tall / 2]
    if len(lines) < 2:
        return [r]
    return [[r[0], y0 + a - 1, r[2], y0 + b + 1] for a, b in lines]


def _bounds(lum, rects):
    """Rows each line's cut may take (top, bottom), for lines drawn one right under another
    (Death Bringer's: one row apart, a ゛ in it): widened to its ink, a line would take in the
    top of the next and be read as neither. Between two such lines, the row with the least ink
    in their shared columns is the border (it goes with the lower line: a mark over its letter)."""
    import numpy as np
    H = lum.shape[0]
    lim = [[0, H - 1] for _ in rects]
    order = sorted(range(len(rects)), key=lambda i: (rects[i][1] + rects[i][3]) / 2)
    for n, i in enumerate(order):
        a = rects[i]
        for j in order[n + 1:]:
            b = rects[j]
            if b[1] > a[3] + 2:          # (rows apart: a cut's margin can't reach the other)
                continue
            xa, xb = max(a[0], b[0]), min(a[2], b[2])
            if xb - xa < 0.3 * min(a[2] - a[0], b[2] - b[0]):
                continue
            ca, cb = int(round((a[1] + a[3]) / 2)), int(round((b[1] + b[3]) / 2))
            # the border is looked for only where the two boxes meet (between their middles):
            # nearer either line's middle, a row with little ink is one inside its letters
            lo, hi = max(ca + 1, int(b[1]) - 1), min(cb - 1, int(round(a[3])) + 1)
            if hi < lo:
                continue
            band = lum[lo:hi + 1, int(xa):int(xb) + 1]
            # the background: the commonest brightness where they are (a row just past them can
            # be inside the next line, Sorcerian's menu lines 16 rows apart)
            vals, counts = np.unique(lum[max(0, int(a[1])):int(b[3]) + 1, int(xa):int(xb) + 1].round(), return_counts=True)
            bg = float(vals[counts.argmax()])
            ink = (np.abs(band - bg) > 48).sum(1)
            low = ink.min()
            rows = np.nonzero(ink == low)[0]
            row = lo + int(rows[len(rows) // 2])
            lim[i][1] = min(lim[i][1], row - 1)
            lim[j][0] = max(lim[j][0], row)
    return lim


def _marks(ink):
    """A line whose ゛ and ゜ are drawn in a space of their own after the letter (Death Bringer's
    テ ゛, an 8-pixel font's way): the line with each mark moved up to its letter, as the
    recognizer knows them (デ), or None when it has none. A mark: a small shape in the top half
    of the line, just after a whole letter."""
    import numpy as np
    h, w = ink.shape
    if h < 6:
        return None
    inky = ink.any(0)
    runs, s = [], None
    for x, v in enumerate(list(inky) + [False]):
        if v and s is None:
            s = x
        elif not v and s is not None:
            runs.append((s, x - 1))
            s = None
    found = []
    for i in range(1, len(runs)):
        a, b = runs[i]
        pa, pb = runs[i - 1]
        rows = np.nonzero(ink[:, a:b + 1].any(1))[0]
        prow = np.nonzero(ink[:, pa:pb + 1].any(1))[0]
        # (the letter before: tall, or wide; ハ's right half is only tall)
        if (b - a + 1 <= 0.6 * h and rows[-1] < 0.5 * h and rows[-1] - rows[0] + 1 <= 0.5 * h
                and (pb - pa + 1 >= 0.6 * h or prow[-1] - prow[0] + 1 >= 0.6 * h) and a - pb - 1 <= 0.45 * h):
            found.append((pb, a))
    if not found:
        return None
    keep = np.ones(w, bool)
    for pb, a in found:
        keep[pb + 1:a] = False            # the space between letter and mark
    return ink[:, keep]


_DAKU, _HANDAKU = "ばびぶべぼバビブベボ", "ぱぴぷぺぽパピプペポ"

# The recognizer reads Chinese as well as Japanese, and now and then gives a letter's Chinese
# form (黑 for 黒, 设 for 設, 别 for 別): pairs of each such form and the Japanese letter. Only
# letters Japanese text never has (outside Shift-JIS, which the games' own fonts are drawn from)
# are in it, so Japanese is never changed.
_CN_JA = str.maketrans(dict(zip(*(lambda s: (s[0::2], s[1::2]))(
    "东東为為乐楽书書买買亚亜产産亲親仅僅仓倉们們优優传伝伤傷伪偽侦偵侧側俭倹债債值値储儲兰蘭关関兴興兽獣军軍农農冻凍净浄减減凤鳳击撃划劃刘劉则則刚剛创創别別剂剤剑剣剧劇劝勧办弁务務动動劳労势勢勋勲"
    "壳売华華协協单単卖売卢盧卫衛厅庁历歴压圧厌厭县県叁参发発变変叠畳叹嘆启啓员員呜嗚响響哑唖唤喚啸嘯喷噴团団园園围囲图図圆円圣聖场場块塊坚堅坛壇垒塁垦墾埚堝墙壁处処备備复復头頭夹挟夺奪奋奮奖奨妆粧妇婦"
    "娱娯孙孫宁寧实実审審宪憲宫宮宽寛宾賓对対寻尋导導尔爾尘塵尝嘗层層岁歳岛島帅帥师師帐帳带帯帮幇庆慶库庫应応庙廟废廃开開异異张張弹弾强強归帰录録彻徹忆憶忧憂怀懐态態总総恳懇恶悪惊驚惩懲愤憤戏戯战戦"
    "户戸扑撲执執扩拡扫掃扬揚扰擾抚撫抢搶护護报報拟擬拥擁择択挥揮损損换換摄摂摆擺敌敵敛斂斋斎时時显顕晓暁暂暫术術杀殺杂雑权権杨楊极極构構枣棗枪槍柜櫃标標栈桟栏欄树樹样様桥橋检検欢歓毁毀毕畢汇彙汉漢"
    "汤湯沟溝沪滬泼溌泽沢洁潔浊濁测測济済浏瀏浑渾浓濃涂塗润潤涨漲渐漸滚滾满満滥濫滨浜滩灘灭滅灵霊灾災炼錬烂爛烛燭热熱焕煥爱愛爷爺牍牘牵牽狮獅猎猟玛瑪环環现現琐瑣电電畅暢疗療疮瘡疯瘋癫癲盏盞盐塩监監"
    "盘盤矫矯码碼础礎硕碩确確祸禍离離秃禿种種积積秽穢稳穏穷窮窍竅窑窯竞競笔筆笼籠筛篩签簽简簡类類紧緊纠糾红紅约約级級纪紀纯純纱紗纲綱纳納纵縦纷紛纸紙纹紋纺紡线線练練组組细細织織终終绍紹经経绒絨结結"
    "绕繞绘絵给給络絡绝絶统統绢絹绣繍继継绩績绪緒续続绳縄维維绵綿综綜绿緑缓緩编編缘縁缩縮罗羅罚罰罢罷职職联聯聪聡肃粛肠腸肤膚肿腫胀脹胜勝胶膠脏臓脑脳脸臉腾騰艺芸节節苏蘇荡蕩荣栄药薬获獲萝蘿营営萧蕭"
    "蓝藍虑慮虾蝦蚀蝕蜡蝋补補衬襯袜襪见見观観规規视視览覧觉覚计計订訂认認讨討让譲训訓议議讯訊记記讲講许許论論设設访訪证証评評识識诉訴词詞译訳试試诗詩诚誠话話诞誕询詢该該详詳语語误誤说説请請诸諸读読"
    "课課谁誰调調谈談谋謀谓謂谜謎谢謝谱譜贝貝贞貞负負贡貢财財责責败敗货貨质質贩販贪貪贫貧购購贯貫贱賤贴貼贵貴贷貸贸貿费費贺賀资資赋賦赌賭赏賞赔賠赖頼赚賺赞賛赠贈赵趙趋趨跃躍车車轨軌转転轮輪软軟轻軽"
    "载載较較辅輔辆輛辈輩辉輝输輸边辺达達迁遷过過迈邁运運还還这這进進远遠违違连連迟遅适適选選逊遜递逓逻邏遗遺邮郵邻隣郑鄭酱醤酿醸释釈鉴鑑针針钓釣钟鐘钢鋼钥鍵钦欽钱銭钻鑽铁鉄铃鈴铜銅铠鎧铭銘银銀铸鋳"
    "链鎖销銷锁鎖锅鍋锋鋒锐鋭错錯锡錫锦錦键鍵锻鍛镇鎮镜鏡长長门門闪閃闭閉问問闲閑间間闷悶闹鬧闻聞阁閣阅閲阔闊队隊阳陽阴陰阵陣阶階际際陆陸陈陳险険隐隠难難雏雛雾霧韩韓页頁顶頂项項顺順须須顽頑顾顧顿頓"
    "预預领領频頻题題颜顔额額风風飘飄飞飛饥飢饭飯饮飲饰飾饱飽饲飼馆館馒饅马馬驭馭驰馳驱駆驶駛驻駐驾駕骂罵验験骑騎骗騙骚騒鱼魚鲁魯鲜鮮鸟鳥鸡鶏鸣鳴鸭鴨鹤鶴鹰鷹黑黒齐斉齿歯龄齢龙竜龟亀"
))))


def _japanese(text: str) -> str:
    """text with any Chinese form of a letter in its Japanese form."""
    return text.translate(_CN_JA)


def _ring(ink, x: float) -> bool:
    """A ゜ over the letter read at x: a small hole closed all round by ink, up and to the right of
    the letter's middle (゛ is two strokes, open). The recognizer reads ゜ as ゛ more often than
    not (4 of the 7 on the 80-screen set; the other way never)."""
    h, w = ink.shape
    # (where the recognizer read a letter is known to a quarter of a letter or so: its mark sits
    # about a third of a letter right of its middle, the letter before's two thirds back)
    x0, x1, y1 = max(0, int(x - 0.45 * h)), min(w, int(x + 0.95 * h) + 1), max(3, int(0.55 * h) + 1)
    sub = ink[:y1, x0:x1] != 0
    hh, ww = sub.shape
    seen = sub.copy()
    for yy in range(hh):
        for xx in range(ww):
            if seen[yy, xx]:
                continue
            todo, cells, edge = [(yy, xx)], [], False       # a patch of background, and whether it reaches out
            seen[yy, xx] = True
            while todo:
                a, b = todo.pop()
                cells.append((a, b))
                if a in (0, hh - 1) or b in (0, ww - 1):
                    edge = True
                for c, d in ((a + 1, b), (a - 1, b), (a, b + 1), (a, b - 1)):
                    if 0 <= c < hh and 0 <= d < ww and not seen[c, d]:
                        seen[c, d] = True
                        todo.append((c, d))
            if edge:
                continue
            ys = [a for a, _ in cells]; xs = [b + x0 for _, b in cells]
            # (a small hole high up, over the letter's right half: not the box of a kanji beside it)
            if not (max(ys) - min(ys) + 1 <= 0.25 * h and max(xs) - min(xs) + 1 <= 0.25 * h
                    and (min(ys) + max(ys)) / 2 <= 0.35 * h and x - 0.3 * h <= (min(xs) + max(xs)) / 2 <= x + 0.7 * h):
                continue
            # (and closed by a mark of its own, not by strokes of the letter crossing: ば's own
            # strokes leave such a gap in some fonts, where ゜ is a ring apart)
            if _blob(sub, cells) <= 0.4 * h:
                return True
    return False


def _blob(ink, hole) -> int:
    """The larger side of the ink touching a hole, all it joins (corners too)."""
    hh, ww = ink.shape
    todo = [(c, d) for a, b in hole for c in (a - 1, a, a + 1) for d in (b - 1, b, b + 1)
            if 0 <= c < hh and 0 <= d < ww and ink[c, d]]
    seen = set(todo)
    while todo:
        a, b = todo.pop()
        for c in (a - 1, a, a + 1):
            for d in (b - 1, b, b + 1):
                if 0 <= c < hh and 0 <= d < ww and ink[c, d] and (c, d) not in seen:
                    seen.add((c, d)); todo.append((c, d))
    if not seen:
        return 0
    ys = [a for a, _ in seen]; xs = [b for _, b in seen]
    return max(max(ys) - min(ys), max(xs) - min(xs)) + 1


def _handaku(best: dict, ink) -> dict:
    """best with each ば-row letter that has a ring over it read as ぱ-row instead."""
    t, chars, at = best["text"], best.get("chars"), best.get("at")
    if not chars or not any(c in _DAKU for c in t):
        return best
    out, j = list(t), 0
    for i, c in enumerate(t):
        if c.isspace():
            continue
        if j >= len(chars) or chars[j] != c:
            return best                    # (letters and text don't line up: leave it)
        if c in _DAKU and _ring(ink, at[j]):
            out[i] = _HANDAKU[_DAKU.index(c)]
        j += 1
    return {**best, "text": "".join(out)}


def _voiced(text: str) -> int:
    """Letters with a ゛ or ゜ in a text."""
    import unicodedata
    return sum(1 for c in unicodedata.normalize("NFD", text) if c in "\u3099\u309a")


def _cursor(ink):
    """A menu's cursor before the text (Shin Megami Tensei's >, a ▶): the columns after it, or
    None. Its shape: its rows' ink moves right to a point at the middle and back, or (filled)
    grows to the middle and shrinks again from a straight left side; set apart from the text."""
    import numpy as np
    h, w = ink.shape
    cols = np.nonzero(ink.any(0))[0]
    if h < 5 or len(cols) < 2:
        return None
    a = cols[0]
    b = a
    while b + 1 < w and ink[:, b + 1].any():
        b += 1
    if b - a + 1 > 0.8 * h or b + 1 >= w or not ink[:, b + 1:].any():
        return None
    nxt = b + 1 + int(np.nonzero(ink[:, b + 1:].any(0))[0][0])
    if nxt - b - 1 < 1:
        return None
    g = ink[:, a:b + 1]
    rows = np.nonzero(g.any(1))[0]
    if rows[-1] - rows[0] + 1 < 0.45 * h or rows[-1] - rows[0] + 1 < 4:
        return None
    right = [int(np.nonzero(g[y])[0][-1]) if g[y].any() else -1 for y in range(rows[0], rows[-1] + 1)]
    left = [int(np.nonzero(g[y])[0][0]) if g[y].any() else -1 for y in range(rows[0], rows[-1] + 1)]
    if -1 in right:
        return None
    m = right.index(max(right))
    n = len(right)
    if not (0 < m < n - 1 and abs(m - (n - 1) / 2) <= 1):
        return None
    up = all(right[k] <= right[k + 1] for k in range(m)) and all(right[k] >= right[k + 1] for k in range(m, n - 1))
    if not up or max(right) - min(right[0], right[-1]) < 2:
        return None
    chevron = all(right[k] - left[k] <= 2 for k in range(n))                # an outline: >
    filled = max(left) - min(left) <= 1                                       # a straight left side: ▶
    return nxt if chevron or filled else None


def _overlap(a, b):
    """Two rects share at least a third of the smaller one."""
    ix = min(a[2], b[2]) - max(a[0], b[0])
    iy = min(a[3], b[3]) - max(a[1], b[1])
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return ix > 0 and iy > 0 and ix * iy > small / 3


def _otsu(v):
    """The brightness that best splits v in two (Otsu)."""
    import numpy as np
    hist = np.bincount(v.astype(np.uint8).ravel(), minlength=256).astype(float)
    p = hist / max(1, hist.sum())
    w = np.cumsum(p); m = np.cumsum(p * np.arange(256)); mt = m[-1]
    between = (mt * w - m) ** 2 / np.maximum(w * (1 - w), 1e-9)
    return int(between.argmax())


def _cut(lum, rgb, r, lim=None):
    """A line from the picture: widened to its ink, two-color. (x0, y0, x1, y1, w, h, ink) or None.
    Its letters are the fewer of the two sides of its brightness (white text on a patterned
    window: the pattern goes with the window). lim: the rows (top, bottom) it may take."""
    import numpy as np
    H, W = lum.shape
    x0, y0, x1, y1 = max(0, int(r[0]) - 1), max(0, int(r[1]) - 1), min(W, int(round(r[2])) + 2), min(H, int(round(r[3])) + 2)
    if lim:
        y0, y1 = max(y0, lim[0]), min(y1, lim[1] + 1)
    if y1 - y0 < 5 or x1 - x0 < 5:
        return None
    box = lum[y0:y1, x0:x1]
    t = _otsu(box)
    bright = box > t
    if bright.all() or not bright.any():
        bright = box.astype(np.uint8) > t           # (Otsu counts whole steps: 29.67 is in 29's side)
    if bright.all() or not bright.any():
        return None
    light = bright.sum() < bright.size / 2          # the letters are the lighter side
    # (the paper all round them says which side they are, where it's one side nearly all the way
    # round: Sorcerian's 職業 in their outline take up more of the box than the paper does)
    rim = np.concatenate([bright[0], bright[-1], bright[1:-1, 0], bright[1:-1, -1]])
    if rim.mean() <= 0.1 or rim.mean() >= 0.9:
        light = rim.mean() <= 0.1
    hi, lo = float(box[bright].mean()), float(box[~bright].mean())
    if hi - lo < 25:
        return None                                  # no contrast: not text
    mid = (hi + lo) / 2                              # (Otsu's own cut can sit on one side's value)
    vals, counts = np.unique(box.round(), return_counts=True)
    bg = vals[counts.argmax()]                       # the window's own color
    if light == (bright.sum() >= bright.size / 2):   # (the rim decided: the paper is its commonest)
        side = box[~bright] if light else box[bright]
        vals, counts = np.unique(side.round(), return_counts=True)
        bg = vals[counts.argmax()]
    # a window's frame the detector's box took in (a line close to it) is not ink: a frame row
    # is solid across the box (letters never are); a frame column goes on past it (a letter's
    # stroke doesn't)
    # (a line of one flat color, at the box's edge, not the window's)
    def flat_line(v):
        m = float(np.median(v))
        return abs(m - bg) > 4 and (np.abs(v - m) <= 4).mean() >= 0.9
    eh, ew = max(2, (y1 - y0) // 3), max(2, (y1 - y0) // 2)
    frame_rows = np.array([(y - y0 < eh or y1 - 1 - y < eh) and flat_line(lum[y, x0:x1]) for y in range(y0, y1)])
    if frame_rows.all():
        return None
    def frame_col(x):          # (down its rows that aren't frame: past a window's corner it turns)
        return (x - x0 < ew or x1 - 1 - x < ew) and flat_line(lum[y0:y1, x][~frame_rows])
    band = None
    def inky(x0_, x1_):
        v = lum[y0:y1, x0_:x1_]
        v = (np.abs(v - band) <= 20) if band is not None else v > mid if light else v < mid
        v[frame_rows] = False
        for i, x in enumerate(range(x0_, x1_)):
            if v[:, i].any() and frame_col(x):
                v[:, i] = False
        return v
    # widen: on each side, while ink goes on within a letter's width of the last ink
    h = y1 - y0
    for step in (-1, 1):
        x, quiet = (x0 - 1, 0) if step < 0 else (x1, 0)
        while 0 <= x < W and quiet <= h // 2:
            col = inky(x, x + 1)[:, 0]
            if (np.abs(lum[y0:y1, x] - bg) > 4).mean() > 0.7:   # not the window's color most of the way down: its border
                break
            if col.any():
                quiet = 0
                if step < 0: x0 = x
                else: x1 = x + 1
            else:
                quiet += 1
            x += step
    ink = inky(x0, x1)
    if ink.sum() < 6:
        # three colors, the letters in the middle: the brightness cut fell between something dark
        # at the box's edge (High School! Kimengumi's corridor beside 音楽室) and the letters, which
        # went with the paper. The letters are then the commonest color that isn't the paper
        vals, counts = np.unique(box.round(), return_counts=True)
        other = [(c, v) for v, c in zip(vals, counts) if abs(v - bg) > 4]
        if other:
            band = float(max(other)[1])
            light = band > bg
            ink = inky(x0, x1)
        if ink.sum() < 6:
            return None
    # specks of a window's textured edge, rows apart from the letters (Mario RPG's banner): not
    # the line's. Its rows in runs; the inkiest run, and the runs close to it, are the line
    rows = np.where(ink.any(1))[0]
    runs = np.split(rows, np.where(np.diff(rows) > 1)[0] + 1)
    if len(runs) > 1:
        main = max(range(len(runs)), key=lambda i: ink[runs[i]].sum())
        gap = max(3, round(0.35 * (runs[main][-1] - runs[main][0] + 1)))
        lo = hi = main
        while lo > 0 and runs[lo][0] - runs[lo - 1][-1] - 1 <= gap: lo -= 1
        while hi < len(runs) - 1 and runs[hi + 1][0] - runs[hi][-1] - 1 <= gap: hi += 1
        keep = np.zeros(len(ink), bool); keep[runs[lo][0]:runs[hi][-1] + 1] = True
        ink[~keep] = False
        if ink.sum() < 6:
            return None
    rows, cols = np.where(ink.any(1))[0], np.where(ink.any(0))[0]
    ink = ink[rows[0]:rows[-1] + 1]                  # (the recognizer reads it with its margins)
    y0, y1 = int(y0 + rows[0]), int(y0 + rows[-1] + 1)
    ix0, ix1 = int(x0 + cols[0]), int(x0 + cols[-1] + 1)     # where its letters are
    part = rgb[y0:y1, x0:x1].reshape(-1, 3)
    flat = ink.ravel()
    fg = part[flat].mean(0) if flat.any() else part.mean(0)
    paper = part[~flat]                               # the window behind the letters: its commonest color
    if len(paper):
        c, n = np.unique(paper, axis=0, return_counts=True)
        bgc = c[n.argmax()]
    else:
        bgc = 255 - fg
    colors = {"fg": [int(v) for v in fg], "bg": [int(v) for v in bgc]}
    # outlined letters (Sorcerian's: white strokes a pixel wide inside a dark magenta edge): the
    # ink is two flat colors, and with the edge the strokes run together into blots. The strokes
    # alone as well ("core"): read_screen keeps whichever reads surer
    sub = lum[y0:y1, x0:x1]
    vals = sub[ink]
    if len(vals) >= 20:
        t2 = _otsu(vals)              # (in whole steps, as Otsu counts them)
        lo_, hi_ = vals[vals.astype(np.uint8) <= t2], vals[vals.astype(np.uint8) > t2]
        inner, outer = (hi_, lo_) if light else (lo_, hi_)
        if (min(len(inner), len(outer)) >= 0.15 * len(vals) and abs(inner.mean() - outer.mean()) >= 60
                and inner.std() < 12 and outer.std() < 12):
            core = ink & ((sub.astype(np.uint8) > t2) if light else (sub.astype(np.uint8) <= t2))
            if core.sum() >= 6:
                colors["core"] = core.astype(np.uint8).tobytes()
    # the window's paper around it, up to a letter's height away: where English may be drawn
    # without touching the window's frame (or whatever else is next to the text)
    paper = np.abs(lum - bg) <= 4
    def clear(sl):
        return paper[sl].mean() >= 0.9
    lh, x0, x1 = int(y1 - y0), ix0, ix1
    px0 = x0
    while px0 > 0 and x0 - px0 < lh and clear((slice(y0, y1), px0 - 1)): px0 -= 1
    px1 = x1
    while px1 < W and px1 - x1 < lh and clear((slice(y0, y1), px1)): px1 += 1
    py0 = y0
    while py0 > 0 and y0 - py0 < lh and clear((py0 - 1, slice(x0, x1))): py0 -= 1
    py1 = y1
    while py1 < H and py1 - y1 < lh and clear((py1, slice(x0, x1))): py1 += 1
    colors["room"] = [int(px0), int(py0), int(px1), int(py1)]
    return x0, int(y0), x1, int(y1), ink.shape[1], ink.shape[0], ink.astype(np.uint8).tobytes(), colors


def warm() -> None:
    """Load the screen reader's models and read one made-up screen, so a player's first screen
    isn't the one that waits for them (about 1.3 s on a small server, then ~0.05 s a screen)."""
    import io
    from PIL import Image, ImageDraw
    try:
        im = Image.new("RGB", (256, 224), (0, 0, 80))
        ImageDraw.Draw(im).rectangle((24, 150, 232, 200), fill=(255, 255, 255))
        buf = io.BytesIO(); im.save(buf, "PNG")
        read_screen(buf.getvalue())
        _cache.clear()
    except Exception:   # (only ever a head start: a real reading loads them anyway)
        log.debug("screen reader warm-up failed", exc_info=True)


def _no_repeats(lines: list[dict]) -> list[dict]:
    """A line read twice, once inside a longer line that holds its words too (High School!
    Kimengumi's map: 売店 alone and in 教室 売店 図書室): the shorter goes, or the two join into
    one box and its words are translated twice."""
    def inside(a, b):
        return a["x0"] >= b["x0"] - 2 and a["x1"] <= b["x1"] + 2 and a["y0"] >= b["y0"] - 2 and a["y1"] <= b["y1"] + 2
    bare = lambda t: re.sub(r"\s+", "", t)
    drop = set()
    for i, a in enumerate(lines):
        for j, b in enumerate(lines):
            if i != j and j not in drop and bool(a.get("vertical")) == bool(b.get("vertical")) \
                    and len(bare(b["text"])) > len(bare(a["text"])) and inside(a, b) and bare(a["text"]) and bare(a["text"]) in bare(b["text"]):
                drop.add(i)
                break
    return [l for i, l in enumerate(lines) if i not in drop]


def read_screen(png: bytes) -> dict:
    """{w, h, lines: [{x0, y0, x1, y1, text, score, agreed, fg, bg, vertical?}]} in the picture's
    own pixels (as sent)."""
    import numpy as np
    from PIL import Image
    key = hashlib.sha1(png).hexdigest()
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    src = Image.open(io.BytesIO(png)).convert("RGB")
    sw, sh = src.size
    im = _proportion(src)
    w, h = im.size
    scale = 2 if min(w, h) <= 160 else 1          # a handheld's screen (either way up) twice as big
    big = im.resize((w * scale, h * scale), Image.NEAREST)
    with ocr._engine_lock:
        res = _detector()(np.array(big), use_det=True, use_cls=False, use_rec=False)
    boxes = res.boxes if res.boxes is not None else []
    if not len(boxes) and scale == 1 and h <= 320:
        # nothing found at the game's size: thin letters on a small screen (a PC Engine's) the
        # detector sees only twice as big
        scale = 2
        big = im.resize((w * 2, h * 2), Image.NEAREST)
        with ocr._engine_lock:
            res = _detector()(np.array(big), use_det=True, use_cls=False, use_rec=False)
        boxes = res.boxes if res.boxes is not None else []
    rgb = np.array(im)
    lum = rgb.mean(-1)
    lines = _lines(boxes, scale, lum)
    det = _rects(boxes, scale)
    if scale == 1 and h <= 320 and _crossed([r for r, v in lines if v]):
        # columns crossing each other: a table's rows cut a letter wide (Might and Magic III's
        # 腕力：17 / 知性：13 …); twice as big the detector sees them as rows
        scale = 2
        big = im.resize((w * 2, h * 2), Image.NEAREST)
        with ocr._engine_lock:
            res = _detector()(np.array(big), use_det=True, use_cls=False, use_rec=False)
        lines = _lines(res.boxes if res.boxes is not None else [], scale, lum)
        det = _rects(res.boxes if res.boxes is not None else [], scale)
    if any(v for _, v in lines):
        # columns: the detector finds them much better on the picture turned a quarter left
        # (where they're rows): the columns it finds there where the first look saw text, in
        # place of the first look's pieces of them
        with ocr._engine_lock:
            res = _detector()(np.rot90(np.array(big), 1).copy(), use_det=True, use_cls=False, use_rec=False)
        rows = _merge([[min(p[0] for p in b) / scale, min(p[1] for p in b) / scale,
                        max(p[0] for p in b) / scale, max(p[1] for p in b) / scale] for b in (res.boxes if res.boxes is not None else [])])
        cols = [[w - r[3], r[0], w - r[1], r[2]] for r in rows]
        cols = [c for c in cols if c[3] - c[1] >= 2 * (c[2] - c[0]) and any(_overlap(c, r) for r, v in lines)]
        # real columns stand side by side; ones that overlap their neighbors are rows of
        # horizontal text the turned look cut across (Clock Tower's short, tight lines)
        if _crossed(cols):
            cols = []
        if cols:     # (the first look's pieces of them go)
            lines = [(r, False) for r, v in lines if not v and not any(_overlap(r, c) for c in cols)] + [(c, True) for c in cols]
    # each line kept to its own rows first (a box around a line 16 rows from the next takes in
    # their letters, and they'd look like a band to split at)
    flat = [r for r, v in lines if not v]
    flat = [[r[0], max(r[1], a), r[2], min(r[3], b + 1)] for r, (a, b) in zip(flat, _bounds(lum, flat))]
    lines = [(q, False) for r in flat for c in _split_cols(lum, r) for q in _split_rows(lum, c)] + [(r, v) for r, v in lines if v]
    lines += [(q, False) for q in _siblings(lum, [r for r, v in lines if not v])]
    flat = [i for i, (r, v) in enumerate(lines) if not v]
    lims = dict(zip(flat, _bounds(lum, [lines[i][0] for i in flat])))
    turned = None
    out, at = [], []
    for n, (r, vertical) in enumerate(lines):
        if vertical:
            # read on its side, its top to the left (as the recognizer was taught columns): the
            # picture turned a quarter left, where (x, y) is at (y, w - x)
            if turned is None:
                turned = np.rot90(lum, 1).copy(), np.rot90(rgb, 1).copy()
            cut = _cut(*turned, [r[1], w - r[2], r[3], w - r[0]])
            if cut:
                rm = cut[7]["room"]          # turned back too
                cut[7]["room"] = [w - rm[3], rm[0], w - rm[1], rm[2]]
                cut = (w - cut[3], cut[0], w - cut[1], cut[2]) + cut[4:]
        else:
            cut = _cut(lum, rgb, r, lims.get(n))
        if not cut:
            continue
        x0, y0, x1, y1, cw, ch, ink, colors = cut
        core = colors.pop("core", None)
        if core is not None:                 # (outlined letters: their strokes read surer alone)
            a_, b_ = ocr.read_bits(cw, ch, ink)["best"], ocr.read_bits(cw, ch, core)["best"]
            if b_["score"] > a_["score"] and len(b_["text"].strip()) >= len(a_["text"].strip()):
                ink = core                   # (not by dropping a letter it was unsure of)
        if not vertical:
            bits = np.frombuffer(ink, np.uint8).reshape(ch, cw)
            at_ = _cursor(bits)
            if at_ is not None:              # (the cursor isn't read, nor covered: it's the game's)
                x0 += at_ - int(np.nonzero(bits.any(0))[0][0])
                bits = bits[:, at_:]
                ch, cw = bits.shape
                ink = bits.tobytes()
        best = ocr.read_bits(cw, ch, ink)["best"]
        if not vertical:
            best = _handaku(best, np.frombuffer(ink, np.uint8).reshape(ch, cw))
            moved = _marks(np.frombuffer(ink, np.uint8).reshape(ch, cw))
            if moved is not None:            # its ゛ moved onto their letters: whichever reads surer
                alt = _handaku(ocr.read_bits(moved.shape[1], moved.shape[0], np.ascontiguousarray(moved).tobytes())["best"], moved)
                # (the recognizer is as sure of テ as of デ: the marks it now sees decide)
                if alt["score"] > best["score"] or (alt["score"] >= best["score"] - 0.05 and _voiced(alt["text"]) > _voiced(best["text"])):
                    best = alt
        if not best["text"].strip():
            continue
        fx = sw / w                       # back to the picture as sent (PC-FX: 4x wide)
        rm = colors["room"]
        colors["room"] = [round(rm[0] * fx), rm[1], round(rm[2] * fx), rm[3]]
        at.append((x0, y0, x1, y1, vertical))
        out.append({"x0": round(x0 * fx), "y0": y0, "x1": round(x1 * fx), "y1": y1,
                    "text": _japanese(best["text"]), "score": best["score"], "agreed": best["agreed"], **colors,
                    **({"vertical": True} if vertical else {})})
    _alone(det, lum, rgb, out, at, sw / w)
    rows = [i for i, a in enumerate(at) if not a[4]]
    for i, k in zip(rows, _panels(lum, [at[i][:4] for i in rows])):
        if k is not None:
            out[i]["panel"] = k
    _beside(out)
    out = _no_repeats(out)
    result = {"w": sw, "h": sh, "lines": out}
    _cache[key] = result
    if len(_cache) > 300:
        _cache.popitem(last=False)
    return result


SURE = 0.75      # the player translates a line two readings agree on, or one read this surely
BESIDE = 0.6     # ... or one read less surely that sits in a block of such lines (see _beside)
_JP = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")


def _rects(boxes, scale) -> list:
    """The detector's boxes as rects [x0, y0, x1, y1] in the picture."""
    return [[min(p[0] for p in b) / scale, min(p[1] for p in b) / scale,
             max(p[0] for p in b) / scale, max(p[1] for p in b) / scale] for b in boxes]


def _alone(det, lum, rgb, out, at, fx) -> None:
    """A second look at what the detector found that no sure line covers: each of its boxes read
    on its own. Labels side by side on a map (High School! Kimengumi's 音楽室 A教室 B教室 C教室)
    are joined into one line that reads as nothing; one by one they read surely. A sure reading
    takes the place of the unsure lines it lies in."""
    import numpy as np
    added = []

    def labels(a):
        # a line made of the detector's pieces a letter or more apart: labels in a row on a map,
        # joined into one line that can still read "surely" as nonsense (Kimengumi's middle row,
        # 教室 壳店  書室 at 0.84): read on their own all the same
        xs = sorted((q[0], q[2]) for q in det if a[0] <= (q[0] + q[2]) / 2 <= a[2] and a[1] <= (q[1] + q[3]) / 2 <= a[3])
        return any(n[0] - p[1] >= 0.8 * (a[3] - a[1]) for p, n in zip(xs, xs[1:]))
    for b in det:
        if b[3] - b[1] >= 2 * (b[2] - b[0]) or b[2] - b[0] < 8 or b[3] - b[1] < 6:
            continue                     # (columns are looked at on their own; specks are nothing)
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        inside = [i for i, a in enumerate(at) if a[0] <= cx <= a[2] and a[1] <= cy <= a[3]]
        if any(_sure(out[i]) and not labels(at[i]) for i in inside) or any(a[0] <= cx <= a[2] and a[1] <= cy <= a[3] for a in added):
            continue
        if any(abs(at[i][0] - b[0]) + abs(at[i][2] - b[2]) + abs(at[i][1] - b[1]) + abs(at[i][3] - b[3]) < 6 for i in inside):
            continue                     # (that line is this box: it was read so already)
        cut = _cut(lum, rgb, [int(b[0]), int(b[1]), int(math.ceil(b[2])), int(math.ceil(b[3]))])
        if not cut:
            continue
        x0, y0, x1, y1, cw, ch, ink, colors = cut
        colors.pop("core", None)
        best = _handaku(ocr.read_bits(cw, ch, ink)["best"], np.frombuffer(ink, np.uint8).reshape(ch, cw))
        line = {"x0": round(x0 * fx), "y0": y0, "x1": round(x1 * fx), "y1": y1, "text": _japanese(best["text"]),
                "score": best["score"], "agreed": best["agreed"], **colors}
        if not line["text"].strip() or not _sure(line):
            continue
        rm = colors["room"]
        line["room"] = [round(rm[0] * fx), rm[1], round(rm[2] * fx), rm[3]]
        for i in sorted(inside, reverse=True):          # the unsure line(s) it was part of
            del out[i], at[i]
        out.append(line)
        at.append((x0, y0, x1, y1, False))
        added.append((x0, y0, x1, y1))


def _sure(l: dict) -> bool:
    return bool(_JP.search(l["text"])) and (l["agreed"] or l["score"] >= SURE)


def _next_to(a: dict, b: dict) -> bool:
    """Two lines of one block of text: the same way round, the same size, a line apart at
    most, and lined up (a window's rows overlap or start together; columns start together)."""
    if bool(a.get("vertical")) != bool(b.get("vertical")):
        return False
    if a.get("vertical"):
        sa, sb = a["x1"] - a["x0"], b["x1"] - b["x0"]
        gap = max(0, max(a["x0"], b["x0"]) - min(a["x1"], b["x1"]))
        lined = abs(a["y0"] - b["y0"]) <= 2 * max(sa, sb)
    else:
        sa, sb = a["y1"] - a["y0"], b["y1"] - b["y0"]
        gap = max(0, max(a["y0"], b["y0"]) - min(a["y1"], b["y1"]))
        lined = min(a["x1"], b["x1"]) > max(a["x0"], b["x0"]) or abs(a["x0"] - b["x0"]) <= 2 * max(sa, sb)
    return 0.7 <= sa / max(sb, 1) <= 1.43 and gap <= 1.2 * max(sa, sb) and lined


def _beside(lines: list[dict]) -> None:
    """A line read less surely (0.6 to 0.75) beside lines read surely is text too: a column of
    a vertical story whose kanji the recognizer half knows (黒渦高校に, read 黑禍高校に), a
    timer in another color (残り:00). Left out, the sentence reached the translator with a
    hole in it. It is marked "beside", so the player translates it; a lone unsure line (a
    picture's pattern read as letters) still isn't. On 80 real screens: 9.7% of letters
    misread or missing -> 8.0%, nothing added where there's no text."""
    sure = [l for l in lines if _sure(l)]
    for l in lines:
        if not _sure(l) and l["score"] >= BESIDE and _JP.search(l["text"]) and any(_next_to(l, m) for m in sure):
            l["beside"] = True


class ScreenIn(BaseModel):
    png: str                 # base64 of the core's screenshot


@router.post("/games/{gid}/ocr-screen")
def post_screen(gid: int, body: ScreenIn, user: dict = Depends(require_user)):
    try:
        png = base64.b64decode(body.png, validate=True)
    except ValueError:
        raise HTTPException(400, "Bad picture")
    if len(png) > MAX_BYTES or not png.startswith(b"\x89PNG"):
        raise HTTPException(400, "Not a screenshot")
    now = time.time()
    t = [x for x in _recent.get(user["id"], []) if now - x < 60]
    if len(t) >= SCREENS_PER_MIN:
        raise HTTPException(429, "Too many screens at once")
    t.append(now)
    _recent[user["id"]] = t
    if not ocr.available():
        raise HTTPException(409, "Reading text from pictures isn't installed on this server")
    try:
        from PIL import Image
        with Image.open(io.BytesIO(png)) as im:
            if im.width > MAX_W or im.height > MAX_H:
                raise HTTPException(400, "Picture too large")
        return read_screen(png)
    except HTTPException:
        raise
    except Exception:
        log.exception("screen OCR failed")
        raise HTTPException(500, "Couldn't read the screen")
