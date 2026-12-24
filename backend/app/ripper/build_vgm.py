#!/usr/bin/env python3
"""RcadeStation ripper prototype: turn a MAME Lua chip-write log (rip_segaorun.lua) into a VGM.

Log lines: "<seconds> <kind> <addr hex> <data hex>", kind Y = YM2151 register, P = SegaPCM register,
C = the sound command sent (start of the song), E = end of capture. The PCM ROM is in <log>.pcm.

The song is cut where its first note starts, and the loop is found by looking for the point after
which the chip writes repeat exactly with a fixed period.
Usage: build_vgm.py LOG OUT.vgz "Title"
"""
import gzip, math, struct, sys

RATE = 44100


def load(path):
    ev, tC, tE = [], None, None
    for line in open(path):
        p = line.split()
        if len(p) != 4:
            continue
        try:
            t, k, a, d = float(p[0]), p[1], int(p[2], 16), int(p[3], 16)
        except ValueError:      # a torn line (the run was cut off mid-write)
            continue
        if k == "C": tC = t
        elif k == "E": tE = t
        else: ev.append((t, k, a, d))
    return ev, tC, tE


def is_note(k, a, d):
    return (k == "Y" and a == 0x08 and d & 0x78) or (k == "P" and (a & 0x87) == 0x86 and not d & 1)


def find_loop(seq, times, min_loop_s=4.0, note=None):
    note = note or is_note
    """seq: list of (k,a,d). Returns (i0, P) or None: seq[i] == seq[i+P] for every i >= i0."""
    n = len(seq)
    if n < 400: return None
    code = {}
    sym = [code.setdefault(x, len(code)) for x in seq]
    W = min(400, n // 6)
    tail = sym[n - W:]
    best = None
    # every earlier position where the last W writes also occur is a candidate period
    from array import array
    b = array("I", sym).tobytes(); tb = array("I", tail).tobytes()
    hi = (n - W) * 4 + len(tb) - 4
    cands = []
    while True:
        pos = b.rfind(tb, 0, hi)
        if pos < 0: break
        hi = pos + len(tb) - 1
        if pos % 4: continue
        cands.append(pos // 4)
    for s in cands:
        P = n - W - s
        if times[n - 1] - times[n - 1 - P] < min_loop_s: continue
        i = n - W - P
        while i > 0 and sym[i - 1] == sym[i - 1 + P]: i -= 1
        if n - i < 2 * P - 1: continue          # the repeat must be heard (almost) twice
        if times[i + P] - times[i] < min_loop_s * RATE: continue
        if sum(1 for x in seq[i:i + P] if note(*x)) < 4: continue   # a loop has notes in it, not just a fade
        if best is None or i < best[0] or (i == best[0] and P < best[1]): best = (i, P)
    return best


def vgm(ev, tC, tE, rom, title, game="", system="Arcade Machine", year=""):
    # chip state before the song: replayed at time 0 with every voice off
    pre = [e for e in ev if e[0] < tC]
    song = [e for e in ev if e[0] >= tC]
    ym, pcm = {}, {}
    for _, k, a, d in pre:
        (ym if k == "Y" else pcm)[a] = d
    first = next((i for i, e in enumerate(song) if is_note(*e[1:])), None)
    if first is None: return None, "no notes"
    t_start = song[first][0]
    body = song[first:]
    setup = song[:first]                       # instrument set-up written before the first note
    seq = [e[1:] for e in body]
    times = [round((e[0] - t_start) * RATE) for e in body]
    loop = find_loop(seq, times)
    if loop:
        i0, P = loop
        end_i, end_t = i0 + P, times[i0 + P]
    else:
        last = max(i for i, e in enumerate(body) if is_note(*e[1:]))
        end_i = len(body); end_t = min(round((tE - t_start) * RATE), times[last] + 3 * RATE)
        i0 = None
    out = bytearray()
    def w(k, a, d):
        if k == "Y": out.extend((0x54, a, d))
        else: out.extend((0xC0, a & 0xFF, a >> 8, d))
    out.extend((0x67, 0x66, 0x80)); out.extend(struct.pack("<III", len(rom) + 8, len(rom), 0)); out.extend(rom)
    for a in sorted(ym):
        if a != 0x08: w("Y", a, ym[a])
    for ch in range(8): w("Y", 0x08, ch)
    for a in sorted(pcm):
        d = pcm[a] | (1 if (a & 0x87) == 0x86 else 0)
        w("P", a, d)
    for _, k, a, d in setup: w(k, a, d)
    now = 0; loop_off = None
    def wait(n):
        while n > 0:
            k = min(n, 65535); out.extend((0x61, k & 255, k >> 8)); n -= k
    for i in range(end_i):
        wait(times[i] - now); now = times[i]
        if i == i0: loop_off = len(out)          # after the wait: the loop starts on this write, at times[i0]
        w(*body[i][1:])
    if i0 is not None and loop_off is None: loop_off = len(out)
    wait(end_t - now); now = end_t
    out.append(0x66)
    gd3s = [title, "", game, "", system, "", "", "", year, "RcadeStation ripper", ""]
    g = b"".join(s.encode("utf-16-le") + b"\0\0" for s in gd3s)
    gd3 = b"Gd3 " + struct.pack("<II", 0x100, len(g)) + g
    h = bytearray(0x80); h[0:4] = b"Vgm "
    data_off = 0x80
    struct.pack_into("<I", h, 0x08, 0x151)
    struct.pack_into("<I", h, 0x18, now)
    struct.pack_into("<I", h, 0x30, 4000000)
    struct.pack_into("<I", h, 0x34, data_off - 0x34)
    struct.pack_into("<I", h, 0x38, 4000000)
    struct.pack_into("<I", h, 0x3C, 0x0C)
    if loop_off is not None:
        struct.pack_into("<I", h, 0x1C, data_off + loop_off - 0x1C)
        struct.pack_into("<I", h, 0x20, now - times[i0])
    gd3_pos = data_off + len(out)
    struct.pack_into("<I", h, 0x14, gd3_pos - 0x14)
    f = bytes(h) + bytes(out) + gd3
    f = f[:4] + struct.pack("<I", len(f) - 4) + f[8:]
    info = {"length_s": now / RATE, "notes": sum(1 for e in body if is_note(*e[1:])), "loop_s": (now - times[i0]) / RATE if i0 is not None else None, "intro_s": times[i0] / RATE if i0 is not None else None}
    return f, info



# ---------------------------------------------------------------- YM2610 (SNK Neo-Geo)
# Log kinds: A = port 0 (FM 1-2, SSG, ADPCM-B, timers), B = port 1 (FM 3-4, ADPCM-A).

def is_note_2610(k, a, d):
    return ((k == "A" and a == 0x28 and d & 0xF0)                        # FM key on
            or (k == "B" and a == 0x00 and not d & 0x80 and d & 0x3F)    # ADPCM-A key on
            or (k == "A" and a == 0x10 and d & 0x80))                    # ADPCM-B start


def _drop_timers(ev):
    """Timer writes (0x24-0x27) only pace the driver: leave them out, but keep the FM3 mode bits of 0x27."""
    out, mode = [], 0
    for e in ev:
        if e[1] == "A" and 0x24 <= e[2] <= 0x27:
            if e[2] == 0x27 and (e[3] & 0xC0) != mode:
                mode = e[3] & 0xC0
                out.append((e[0], "A", 0x27, mode))
            continue
        out.append(e)
    return out


def _sample_ranges(writes):
    """Sample ROM ranges the song plays: [(start, end)] for ADPCM-A and ADPCM-B, from the registers at each key on."""
    regs = {"A": {}, "B": {}}
    ra, rb = [], []
    for k, a, d in writes:
        regs[k][a] = d
        if k == "B" and a == 0x00 and not d & 0x80:
            for ch in range(6):
                if d >> ch & 1:
                    r = regs["B"]
                    st = (r.get(0x18 + ch, 0) << 8 | r.get(0x10 + ch, 0)) << 8
                    en = (r.get(0x28 + ch, 0) << 8 | r.get(0x20 + ch, 0)) << 8 | 0xFF
                    if en >= st: ra.append((st, en))
        elif k == "A" and a == 0x10 and d & 0x80:
            r = regs["A"]
            st = (r.get(0x13, 0) << 8 | r.get(0x12, 0)) << 8
            en = (r.get(0x15, 0) << 8 | r.get(0x14, 0)) << 8 | 0xFF
            if en >= st: rb.append((st, en))
    def merge(rs):
        out = []
        for st, en in sorted(rs):
            if out and st <= out[-1][1] + 0x1000:      # close neighbours share a block
                out[-1][1] = max(out[-1][1], en)
            else:
                out.append([st, en])
        return out
    return merge(ra), merge(rb)


SLOW_2610 = [("A", 0x1B), ("A", 0x11), ("B", 0x01), ("A", 0x22), ("A", 0x07),
             ("A", 0xB5), ("A", 0xB6), ("B", 0xB5), ("B", 0xB6)]   # levels and pans set now and then, not per note


def _note_syms_2610(seq, init=None):
    """Each note as (index of its key-on write, what it plays, the slow settings then): what it plays is the
    FM channel plus pitch, or the sample address; and how loud. An ADPCM-A key-on of several channels
    counts as one note per channel."""
    st = {"A": dict((init or {}).get("A", {})), "B": dict((init or {}).get("B", {}))}   # the chip as the song starts
    out = []
    for idx, (k, a, d) in enumerate(seq):
        st[k][a] = d
        if not is_note_2610(k, a, d):
            continue
        slow = tuple(st[p].get(r) for p, r in SLOW_2610)
        n0 = len(out)
        if k == "A" and a == 0x28:
            ch = d & 7
            r = st["A"] if ch < 4 else st["B"]
            c = ch & 3
            hi, lo = r.get(0xA4 + c) or 0, r.get(0xA0 + c) or 0
            fnum, block = (hi & 7) << 8 | lo, hi >> 3 & 7
            # the nearest semitone, not the exact pitch: a vibrato runs free and catches the key-on
            # at a different point each pass
            semi = round(12 * math.log2(fnum)) + 12 * block if fnum else -1
            out.append((idx, ("F", d, semi, r.get(0xB0 + c))
                          + tuple(r.get(0x40 + c + 4 * op) for op in range(4))))   # operator levels: the volume
        elif k == "B":
            r = st["B"]
            # by sample, not channel: some drivers (Metal Slug's) hand ADPCM-A channels out in turn; and
            # not the hit's own pan and level, which some flip left/right on a count of their own
            out += [(idx, ("a", r.get(0x18 + c), r.get(0x10 + c), r.get(0x01))) for c in range(6) if d >> c & 1]
        else:
            r = st["A"]
            out.append((idx, ("b", r.get(0x12), r.get(0x13), r.get(0x19), r.get(0x1A), r.get(0x1B))))
        out[n0:] = [(i, sy, slow) for i, sy in out[n0:]]
    return out


def _activity_2610(seq, times):
    """Times of writes that are music without a key-on: SSG tones and volumes, ADPCM-B pitch and level moves."""
    return [(times[i], a) for i, (k, a, d) in enumerate(seq)
            if k == "A" and (a <= 0x05 or 0x08 <= a <= 0x0A or 0x19 <= a <= 0x1B)]


def _settled(act, T, t_from):
    """When the key-on-less parts start doing a loop later what they do now (5 s windows, by register:
    vibratos run free, so not by value). A song may begin with those parts missing or different."""
    import bisect
    from collections import Counter
    tt = [t for t, _ in act]
    def cnt(a, b):
        return Counter(r for _, r in act[bisect.bisect_left(tt, a):bisect.bisect_left(tt, b)])
    def diff(t):
        A, B = cnt(t, t + 5 * RATE), cnt(t + T, t + T + 5 * RATE)
        n = sum(A.values()) + sum(B.values())
        return sum(((A - B) + (B - A)).values()) / n if n else 0
    step, t = RATE // 2, t_from
    end = (tt[-1] if tt else 0) - T - 5 * RATE
    while t <= end:
        if all(diff(t + k * step) <= 0.05 for k in range(0, 21)):     # holds for the next 10 s
            return t
        t += step
    return t_from


def find_loop_notes(seq, times, syms, min_loop_s=4.0, act=None):
    """A loop that holds for the notes even when the driver jitters a little (Neo-Geo drivers are paced by
    the chip's timer: notes on one tick come in varying order, now and then one lands a tick late).
    Notes are grouped per tick; a group repeats when the same notes sound one period later.
    Returns (start, end) write indices or None."""
    import bisect
    from array import array
    groups = []                                  # (time, write index, notes)
    for idx, sy, _ in syms:
        t = times[idx]
        if groups and t - groups[-1][0] <= 132:  # within 3 ms: the same tick
            groups[-1][2].add(sy)
        else:
            groups.append((t, idx, {sy}))
    N = len(groups)
    if N < 64:
        return None
    gt = [g[0] for g in groups]
    code = {}
    sym = [code.setdefault(frozenset(g[2]), len(code)) for g in groups]
    # candidate periods: how far apart rare chords recur (common ones, a hi-hat, say, recur everywhere);
    # runs of three chords, as a very repetitive song may have no rare single chord
    where = {}
    for j in range(N - 2):
        where.setdefault((sym[j], sym[j + 1], sym[j + 2]), []).append(j)
    hist, raw = {}, {}
    lo, hi = min_loop_s * RATE, (gt[-1] - gt[0]) / 2 + RATE
    for js in where.values():
        if len(js) < 2:
            continue
        for x in range(len(js)):
            # every pair for rare runs; for frequent ones (a short loop) only the next few repeats
            for y in range(x + 1, len(js) if len(js) <= 40 else min(len(js), x + 6)):
                d = gt[js[y]] - gt[js[x]]
                if d > hi:
                    break
                if d >= lo:
                    k = round(d / 441)               # 10 ms bins
                    hist[k] = hist.get(k, 0) + 1
                    raw.setdefault(k, []).append(d)
    score = {k: hist.get(k - 1, 0) + hist[k] + hist.get(k + 1, 0) for k in hist}
    periods = []
    for k in sorted(score, key=lambda k: -score[k]):
        if score[k] < 8 or len(periods) >= 10:
            break
        # the gaps themselves, not the bin: a period between two bins (Golden Axe's C7, 18.75 s) would
        # be 30 ms off either way, past the tolerance once the driver's jitter adds to it
        ds = sorted(raw.get(k - 1, []) + raw[k] + raw.get(k + 1, []))
        x = ds[len(ds) // 2]
        if all(abs(x - y) > 3 * 441 for y in periods):
            periods.append(x)
    # in a long capture the song's multiples (twice, three times round) can crowd out the period itself
    for x in list(periods):
        for n in range(2, 7):
            if x / n >= lo and all(abs(x / n - y) > 3 * 441 for y in periods):
                periods.append(x / n)
    # does each note sound again one period later (give or take the driver's jitter)?
    nt = [times[i] for i, _, _ in syms]
    ncode = {}
    nsym = [ncode.setdefault(sy, len(ncode)) for _, sy, _ in syms]
    slow = [sl for _, _, sl in syms]
    gid, g = [], -1                              # each note's group, and whether it opens the group
    for n in range(len(syms)):
        if n == 0 or nt[n] - nt[n - 1] > 132:
            g += 1
        gid.append(g)
    M = len(syms)
    tol = 1764                                   # 40 ms
    best, found = None, []
    def matches(T):
        match = [None] * M
        last = -1
        for j in range(M):
            want = nt[j] + T
            if want > nt[-1]:
                break
            last = j
            k = bisect.bisect_left(nt, want - tol)
            cand = None
            while k < M and nt[k] <= want + tol:
                if nsym[k] == nsym[j] and (cand is None or abs(nt[k] - want) < abs(nt[cand] - want)):
                    cand = k
                k += 1
            match[j] = cand
        return match, last
    for T in sorted(periods):
        T = int(T)
        match, last = matches(T)
        if last < 0:
            continue
        # a driver whose loop is a whole number of its ticks can alternate round the true length
        # (Golden Axe's C7: 18.72 s, 18.78 s, ...: 18.75 s): the gaps measure either side of it, so
        # when a period half matches, centre it on the notes it did match and try again
        hit = [nt[match[j]] - nt[j] for j in range(last + 1) if match[j] is not None]
        if hit and len(hit) < 0.95 * (last + 1):
            T2 = sorted(hit)[len(hit) // 2]
            if abs(T2 - T) > 220:
                m2, l2 = matches(T2)
                if sum(x is not None for x in m2[:l2 + 1]) > len(hit):
                    T, match, last = T2, m2, l2
        B = max(16, M // 200)
        i0, good, tot = last + 1, 0, 0
        while i0 - B >= 0:
            blk = sum(1 for j in range(i0 - B, i0) if match[j] is not None)
            if blk < 0.8 * B or (good + blk) < 0.95 * (tot + B):
                break
            i0 -= B; good += blk; tot += B
        while i0 > 0 and match[i0 - 1] is not None:
            i0 -= 1
        while i0 <= last and match[i0] is None:
            i0 += 1
        if i0 > last or nt[-1] - nt[i0] < 2 * T - 2 * RATE:     # the repeat must be heard (almost) twice
            continue
        rate = sum(m is not None for m in match[i0:last + 1]) / (last + 1 - i0)
        found.append((nt[i0], T, i0, match, rate))
        if best is None or nt[i0] < best[0] - RATE or (abs(nt[i0] - best[0]) <= RATE and T < best[1]):
            best = (nt[i0], T, i0, match, rate)
    if not best:
        return None
    # Among the loop and its multiples (the song two, three, six times round) starting about together:
    # the single round (Final Fight's first stage is 34.6 s, not three times that), unless a longer one
    # repeats near perfectly where the single one misses five times as many notes: a fill every few
    # bars (Golden Axe's C5: a 4.29 s bar, a fill every sixth, 25.76 s). Otherwise the misses are the
    # driver's jitter, and a longer loop only matches a little better by chance.
    def related(f, g):
        lo, hi = sorted((f[1], g[1]))
        n = hi / lo
        return abs(n - round(n)) * lo < RATE / 10 and abs(f[0] - g[0]) < lo / 4 + RATE
    family = sorted((f for f in found if related(f, best)), key=lambda f: f[1])
    best = family[0]
    for f in family[1:]:
        if 1 - best[4] > 0.001 and 1 - f[4] <= 0.001 and 5 * (1 - f[4]) <= 1 - best[4]:
            best = f
            break
    _, T, i0, match, _ = best
    dts = sorted(nt[match[j]] - nt[j] for j in range(i0, M) if match[j] is not None)
    typical = dts[len(dts) // 2]
    # the loop can't start before the slow settings (levels, pans) are the same as a loop later: a song
    # may start quieter, or set a level only once it has begun
    i0 = next((j for j in range(i0, M) if match[j] is not None and slow[j] == slow[match[j]]), i0)
    if act:
        t = _settled(act, typical, nt[i0])
        i0 = next((j for j in range(i0, M) if nt[j] >= t and match[j] is not None), i0)
    # the loop seam: a chord that comes back whole, on the usual period, so the jump sounds like the song
    def opens(n): return n == 0 or gid[n - 1] != gid[n]
    def chord(n):
        return sorted(nsym[x] for x in range(n, M) if gid[x] == gid[n])
    def clean(j, slack):
        return (match[j] is not None and opens(j) and opens(match[j]) and abs(nt[match[j]] - nt[j] - typical) <= slack
                and chord(j) == chord(match[j]) and slow[j] == slow[match[j]])
    # within 1 ms of the usual period near the start; else the first within 10 ms (a later seam would
    # play the same, but make a long intro of it); else the first within 1 ms
    j = None
    for until, slack in ((20 * RATE, 44), (T, 441), (T, 44)):
        j = next((j for j in range(i0, M) if nt[j] < nt[i0] + until and clean(j, slack)), None)
        if j is not None:
            break
    if j is None:
        j = next((j for j in range(i0, M) if match[j] is not None and abs(nt[match[j]] - nt[j] - typical) <= 441), None)
    if j is None:
        # rounds that alternate either side of the period (Golden Axe's C7) never come back within
        # 10 ms: a whole chord as near the period as the rounds allow
        j = min((j for j in range(i0, M) if clean(j, tol)), key=lambda j: (abs(nt[match[j]] - nt[j] - typical), j), default=None)
    if j is None:
        return None
    return syms[j][0], syms[match[j]][0]

def vgm_2610(ev, tC, tE, rom_a, rom_b, title, game="", system="Arcade Machine", year="", clock=8000000, max_s=None):
    """rom_a: ADPCM-A sample ROM; rom_b: ADPCM-B ROM (the same ROM on boards that share it).
    max_s: a song that never loops is cut there (one with a part that never repeats, random ambience)."""
    ev = _drop_timers([e for e in ev if e[1] in ("A", "B")])
    pre = [e for e in ev if e[0] < tC]
    song = [e for e in ev if e[0] >= tC]
    state = {"A": {}, "B": {}}
    for _, k, a, d in pre:
        state[k][a] = d
    first = next((i for i, e in enumerate(song) if is_note_2610(*e[1:])), None)
    if first is None: return None, "no notes"
    t_start = song[first][0]
    body = song[first:]
    setup = song[:first]
    seq = [e[1:] for e in body]
    times = [round((e[0] - t_start) * RATE) for e in body]
    # by the notes: an exact match of every write can turn up only late in a long capture, where the
    # driver's jitter happens to line up, and would make most of the song an intro
    at_start = {"A": dict(state["A"]), "B": dict(state["B"])}
    for _, k, a, d in setup:
        at_start[k][a] = d
    syms, act = _note_syms_2610(seq, at_start), _activity_2610(seq, times)
    loop = find_loop_notes(seq, times, syms, act=act)
    if not loop:
        # some songs play samples at random on top (crowds, thunder, a drummer's variations): when the
        # FM part loops cleanly, loop on it; the samples then repeat one take of themselves
        fm = [x for x in syms if x[1][0] == "F"]
        if len(fm) >= 64 and len(fm) >= 0.3 * len(syms):
            loop = find_loop_notes(seq, times, fm, act=act)
    if loop:
        i0, end_i = loop
        end_t = times[end_i] if end_i < len(times) else times[-1]
    elif (loop := find_loop(seq, times, note=is_note_2610)):
        i0, P = loop
        end_i, end_t = i0 + P, times[i0 + P]
    else:
        last = max(i for i, e in enumerate(body) if is_note_2610(*e[1:]))
        end_i = len(body); end_t = min(round((tE - t_start) * RATE), times[last] + 3 * RATE)
        if max_s and end_t > max_s * RATE:
            end_t = max_s * RATE
            end_i = next((i for i, t in enumerate(times) if t > end_t), len(body))
        i0 = None
    # the chip state before the song, every voice off
    init = []
    for a in sorted(state["A"]):
        if a in (0x28, 0x10) or 0x08 <= a <= 0x0A: continue
        init.append(("A", a, state["A"][a]))
    init += [("A", 0x08, 0), ("A", 0x09, 0), ("A", 0x0A, 0)]       # SSG volumes
    init += [("A", 0x28, ch) for ch in (1, 2, 5, 6)]                  # FM key off
    init += [("A", 0x10, 0x01), ("A", 0x10, 0x00)]                    # ADPCM-B reset
    init.append(("B", 0x00, 0xBF))                                    # ADPCM-A dump (stop) all
    for a in sorted(state["B"]):
        if a == 0x00: continue
        init.append(("B", a, state["B"][a]))
    played = init + [e[1:] for e in setup] + [e[1:] for e in body[:end_i]]
    ra, rb = _sample_ranges(played)
    out = bytearray()
    def block(kind, rom, rs):
        for st, en in rs:
            en = min(en, len(rom) - 1)
            if st > en: continue
            data = rom[st:en + 1]
            out.extend((0x67, 0x66, kind)); out.extend(struct.pack("<III", len(data) + 8, len(rom), st)); out.extend(data)
    block(0x82, rom_a, ra)
    block(0x83, rom_b, rb)
    def w(k, a, d): out.extend((0x58 if k == "A" else 0x59, a, d))
    for x in init: w(*x)
    for _, k, a, d in setup: w(k, a, d)
    now = 0; loop_off = None
    def wait(n):
        while n > 0:
            k = min(n, 65535); out.extend((0x61, k & 255, k >> 8)); n -= k
    for i in range(end_i):
        wait(times[i] - now); now = times[i]
        if i == i0: loop_off = len(out)          # after the wait: the loop starts on this write, at times[i0]
        w(*body[i][1:])
    if i0 is not None and loop_off is None: loop_off = len(out)
    wait(end_t - now); now = end_t
    out.append(0x66)
    h = _header(now, loop_off, times[i0] if i0 is not None else None, {0x4C: clock}, len(out))
    f = h + bytes(out) + _gd3(title, game, system, year)
    f = f[:4] + struct.pack("<I", len(f) - 4) + f[8:]
    info = {"length_s": now / RATE, "notes": sum(1 for e in body if is_note_2610(*e[1:])),
            "loop_s": (now - times[i0]) / RATE if i0 is not None else None, "intro_s": times[i0] / RATE if i0 is not None else None,
            "samples_kb": (sum(en - st + 1 for st, en in ra) + sum(en - st + 1 for st, en in rb)) // 1024}
    return f, info


def _gd3(title, game, system, year):
    gd3s = [title, "", game, "", system, "", "", "", year, "RcadeStation ripper", ""]
    g = b"".join(s.encode("utf-16-le") + b"\0\0" for s in gd3s)
    return b"Gd3 " + struct.pack("<II", 0x100, len(g)) + g


def _header(total, loop_off, loop_start, clocks, data_len, size=0x80, version=0x151):
    h = bytearray(size); h[0:4] = b"Vgm "
    struct.pack_into("<I", h, 0x08, version)
    struct.pack_into("<I", h, 0x18, total)
    for off, clk in clocks.items():
        struct.pack_into("<I", h, off, clk)
    struct.pack_into("<I", h, 0x34, size - 0x34)
    if loop_off is not None:
        struct.pack_into("<I", h, 0x1C, size + loop_off - 0x1C)
        struct.pack_into("<I", h, 0x20, total - loop_start)
    struct.pack_into("<I", h, 0x14, size + data_len - 0x14)
    return bytes(h)


if __name__ == "__main__":
    log, dst, title = sys.argv[1], sys.argv[2], sys.argv[3]
    ev, tC, tE = load(log)
    rom = open(log + ".pcm", "rb").read()
    f, info = vgm(ev, tC, tE, rom, title)
    if f is None: print("skip:", info); sys.exit(1)
    gzip.open(dst, "wb").write(f)
    print(info)



# ---------------------------------------------------------------- YM2151 + OKI6295 (Capcom CPS1)
# Log kinds: Y = YM2151 register; O = OKI6295 (address 0: a command byte, 0xC: pin 7).

# ---------------------------------------------------------------- YM2151 + a sample chip
# Log kinds: Y = YM2151 register; O = OKI6295 (address 0: a command byte, 0xC: pin 7: Capcom CPS1);
# U = uPD7759 in slave mode (0: /RESET, 1: START, 2: a sample byte fed by the sound CPU: Sega System 16B).

def notes_cps1(seq):
    """Index of each note's write: YM2151 key-ons, the first byte of each OKI phrase that starts voices,
    a uPD7759 sample's START."""
    out, phrase, reset = [], None, 1
    for i, (k, a, d) in enumerate(seq):
        if k == "Y" and a == 0x08 and d & 0x78:
            out.append(i)
        elif k == "U":
            if a == 0: reset = d
            elif a == 1 and d and reset: out.append(i)
        elif k == "O" and a == 0:
            if phrase is not None:
                if d & 0xF0:
                    out.append(phrase)
                phrase = None
            elif d & 0x80:
                phrase = i
    return sorted(out)


def _note_syms_cps1(seq, init, secs=0.0):
    """Notes as find_loop_notes wants them: YM2151 channel, pitch, slots and levels; OKI phrase and
    volume, not the voice (drivers hand voices out in turn)."""
    # A channel keyed more than 10 times a second over the song is an effect, not a part: drivers give
    # those a random pitch (Street Fighter II's Sagat and Guile stages), so match them without it
    keys = [0] * 8
    for k, a, d in seq:
        if k == "Y" and a == 0x08 and d & 0x78:
            keys[d & 7] += 1
    noisy = {ch for ch in range(8) if secs > 20 and keys[ch] > 10 * secs}
    st = dict(init)
    out, phrase, pidx, reset = [], None, 0, 1
    for idx, (k, a, d) in enumerate(seq):
        if k == "U":
            if a == 0: reset = d
            elif a == 1 and d and reset:
                # which sample: its first bytes (the sound CPU feeds them right after START)
                head = []
                for k2, a2, d2 in seq[idx + 1:idx + 40]:
                    if k2 == "U" and a2 == 2:
                        head.append(d2)
                        if len(head) == 4: break
                out.append((idx, ("U",) + tuple(head), ()))
        elif k == "Y":
            st[a] = d
            if a == 0x08 and d & 0x78:
                ch = d & 7
                if ch in noisy:          # its pitch and levels are random (Guile's stage has both)
                    out.append((idx, ("Y", d), ()))
                else:
                    out.append((idx, ("Y", d, st.get(0x28 + ch), st.get(0x20 + ch))
                                + tuple(st.get(0x60 + ch + 8 * op) for op in range(4)), ()))
        elif k == "O" and a == 0:
            if phrase is not None:
                if d & 0xF0:     # at the phrase's first byte: a loop must never start between the two
                    out.append((pidx, ("O", phrase, d & 0x0F), ()))
                phrase = None
            elif d & 0x80:
                phrase, pidx = d & 0x7F, idx
    return out


def vgm_cps1(ev, tC, tE, oki_rom, title, game="", system="Arcade Machine", year="",
             ym_clock=3579545, oki_clock=1000000, max_s=None):
    """Capcom CPS1: YM2151 + OKI6295 with its sample ROM."""
    return _vgm_opm(ev, tC, tE, "O", oki_rom, title, game, system, year, ym_clock, oki_clock, max_s)


def vgm_s16b(ev, tC, tE, title, game="", system="Arcade Machine", year="",
             ym_clock=4000000, upd_clock=640000, max_s=None):
    """Sega System 16B: YM2151 + uPD7759 in slave mode (the samples travel in the log: no ROM block)."""
    return _vgm_opm(ev, tC, tE, "U", None, title, game, system, year, ym_clock, upd_clock, max_s)


def _vgm_opm(ev, tC, tE, pcm, rom, title, game, system, year, ym_clock, pcm_clock, max_s):
    ev = [e for e in ev if e[1] in ("Y", pcm)]
    pre = [e for e in ev if e[0] < tC]
    song = [e for e in ev if e[0] >= tC]
    ym, pin7, upd = {}, 1, {0: 1, 1: 0}
    for _, k, a, d in pre:
        if k == "Y": ym[a] = d
        elif k == "O" and a == 0xC: pin7 = d & 1
        elif k == "U" and a < 2: upd[a] = d
    seq_all = [e[1:] for e in song]
    nidx = notes_cps1(seq_all)
    if not nidx: return None, "no notes"
    first = nidx[0]
    t_start = song[first][0]
    body, setup = song[first:], song[:first]
    seq = [e[1:] for e in body]
    times = [round((e[0] - t_start) * RATE) for e in body]
    at_start = dict(ym)
    for _, k, a, d in setup:
        if k == "Y": at_start[a] = d
    syms = _note_syms_cps1(seq, at_start, times[-1] / RATE)
    loop = find_loop_notes(seq, times, syms)
    if not loop:
        # drum channels may loop on their own, a length that never lines up with the tune (Strider's
        # first stage: 10.469 s of drums against a 105.027 s tune): loop on the tune, the drums and
        # samples then repeat one take of themselves
        kinds = {}
        for _, sy, _ in syms:
            if sy[0] == "Y":
                kinds.setdefault(sy[1] & 7, set()).add(sy)
        tune = [x for x in syms if x[1][0] == "Y" and len(kinds[x[1][1] & 7]) > 4]
        if len(tune) >= 64 and len(tune) >= 0.3 * len(syms):
            # at least 30 s round, so the drums' jump at the seam comes seldom
            loop = find_loop_notes(seq, times, tune, min_loop_s=30.0)
    if not loop:
        # one channel may wander: its part a few ms longer than the rest (Golden Axe's C7: channel 5
        # loops every 18.72 s, the others every 18.78 s, so on the board they slide apart). Each
        # channel's own period; loop on the largest group that agree, when it holds half the notes
        # (again at least 30 s round); the others repeat one take of themselves
        parts = {}
        for x in syms:
            parts.setdefault(x[1][:1] + ((x[1][1] & 7,) if x[1][0] == "Y" else ()), []).append(x)
        own = {}
        for key, xs in parts.items():
            if len(xs) >= 64:
                lp = find_loop_notes(seq, times, xs)
                if lp:
                    own[key] = times[lp[1]] - times[lp[0]]
        groups = []
        for key, T in sorted(own.items(), key=lambda kv: kv[1]):
            g = next((g for g in groups if abs(g[0] - T) <= 441), None)
            if g: g[1].append(key)
            else: groups.append([T, [key]])
        if groups:
            _, keys = max(groups, key=lambda g: sum(len(parts[k]) for k in g[1]))
            inst = sorted((x for k in keys for x in parts[k]), key=lambda x: x[0])
            if len(keys) < len(parts) and len(inst) >= 0.5 * len(syms):
                loop = find_loop_notes(seq, times, inst, min_loop_s=30.0)
    is_n = set(notes_cps1(seq))
    if loop:
        i0, end_i = loop
        end_t = times[end_i] if end_i < len(times) else times[-1]
    elif (loop := find_loop(seq, times, note=lambda k, a, d: k == "Y" and a == 0x08 and d & 0x78)):
        i0, P = loop
        end_i, end_t = i0 + P, times[i0 + P]
    else:
        last = max(is_n)
        # (a uPD7759 sample goes on as long as the sound CPU feeds it bytes)
        fed = max((i for i, e in enumerate(body) if e[1] == "U" and e[2] == 2), default=last)
        end_i = len(body); end_t = min(round((tE - t_start) * RATE), max(times[last] + 3 * RATE, times[fed] + RATE // 2))
        if max_s and end_t > max_s * RATE:
            end_t = max_s * RATE
            end_i = next((i for i, t in enumerate(times) if t > end_t), len(body))
        i0 = None
    out = bytearray()
    if rom:
        out.extend((0x67, 0x66, 0x8B)); out.extend(struct.pack("<III", len(rom) + 8, len(rom), 0)); out.extend(rom)
    def w(k, a, d):
        if k == "Y": out.extend((0x54, a, d))
        elif k == "O": out.extend((0xB8, a, d))
        else: out.extend((0xB6, a, d))
    for a in sorted(ym):
        if a != 0x08: w("Y", a, ym[a])
    for ch in range(8): w("Y", 0x08, ch)               # every voice off
    if pcm == "O":
        w("O", 0x00, 0x78)                              # every OKI voice off
    else:
        w("U", 0, 0); w("U", 1, 0); w("U", 0, upd[0])   # the uPD7759 reset and idle
    for _, k, a, d in setup: w(k, a, d)
    now = 0; loop_off = None
    def wait(n):
        while n > 0:
            k = min(n, 65535); out.extend((0x61, k & 255, k >> 8)); n -= k
    for i in range(end_i):
        wait(times[i] - now); now = times[i]
        if i == i0: loop_off = len(out)
        w(*body[i][1:])
    if i0 is not None and loop_off is None: loop_off = len(out)
    wait(end_t - now); now = end_t
    out.append(0x66)
    h = _header(now, loop_off, times[i0] if i0 is not None else None,
                {0x30: ym_clock, **({0x98: pcm_clock | (pin7 << 31)} if pcm == "O" else {0x8C: pcm_clock | (1 << 31)})},
                len(out), size=0x100, version=0x161)       # (uPD7759 clock bit 31: slave mode)
    f = h + bytes(out) + _gd3(title, game, system, year)
    f = f[:4] + struct.pack("<I", len(f) - 4) + f[8:]
    info = {"length_s": now / RATE, "notes": len(is_n),
            "loop_s": (now - times[i0]) / RATE if i0 is not None else None, "intro_s": times[i0] / RATE if i0 is not None else None}
    return f, info


# ---------------------------------------------------------------- YM2612 + SN76489 (Sega Mega Drive)
# Log kinds: A / B = YM2612 port 0 / 1 register; P = a byte written to the SN76489 (address 0).
# The DAC (register 0x2A) travels in the log byte by byte, as the sound CPU fed it.

def _psg_notes(seq):
    """SN76489 notes: (index, channel, tone) where a channel's volume comes up from silence."""
    out, latch, tone, vol = [], 0, [0] * 4, [15] * 4
    for i, (k, a, d) in enumerate(seq):
        if k != "P":
            continue
        if d & 0x80:
            latch = d >> 5 & 3
            if d & 0x10:
                v = d & 0x0F
                if vol[latch] == 15 and v != 15:
                    out.append((i, latch, tone[latch]))
                vol[latch] = v
            else:
                tone[latch] = (tone[latch] & 0x3F0) | (d & 0x0F)
        elif not (d & 0x80) and latch < 3:
            tone[latch] = (tone[latch] & 0x0F) | (d & 0x3F) << 4
    return out


def _psg_tones(seq):
    """SN76489 notes for finding loops: a channel coming up from silence, and a new tone on a channel that
    is sounding (Master System drivers often shape each note's volume and never fall silent between)."""
    out, latch, tone, vol = [], 0, [0] * 4, [15] * 4
    for i, (k, a, d) in enumerate(seq):
        if k != "P":
            continue
        if d & 0x80:
            latch = d >> 5 & 3
            if d & 0x10:
                v = d & 0x0F
                if vol[latch] == 15 and v != 15:
                    out.append((i, latch, tone[latch]))
                vol[latch] = v
                continue
            new = (tone[latch] & 0x3F0) | (d & 0x0F) if latch < 3 else d & 7
        elif latch < 3:
            new = (tone[latch] & 0x0F) | (d & 0x3F) << 4
        else:
            continue
        if new != tone[latch]:
            tone[latch] = new
            if vol[latch] != 15:
                out.append((i, latch, new))
    return out


def _opll_notes(seq):
    """YM2413 notes: a channel keyed on (registers 20-28, bit 4), or rhythm hits (0E, bit 5 on)."""
    out, key = [], [False] * 9
    for i, (k, a, d) in enumerate(seq):
        if k != "F":
            continue
        if 0x20 <= a <= 0x28:
            on = bool(d & 0x10)
            if on and not key[a - 0x20]:
                out.append((i, 10 + a - 0x20, d & 0x0F))
            key[a - 0x20] = on
        elif a == 0x0E and d & 0x20 and d & 0x1F:
            out.append((i, 19, d & 0x1F))
    return out


def is_note_md(k, a, d):
    return k == "A" and a == 0x28 and d & 0xF0


def _note_syms_md(seq, init):
    """FM notes by channel, nearest semitone, algorithm and operator levels; PSG notes by channel and tone."""
    st = {"A": dict(init.get("A", {})), "B": dict(init.get("B", {}))}
    psg = {i: (ch, tone) for i, ch, tone in _psg_notes(seq)}
    out = []
    for idx, (k, a, d) in enumerate(seq):
        if k in ("A", "B"):
            st[k][a] = d
            if not is_note_md(k, a, d):
                continue
            ch = d & 7
            r = st["A"] if ch < 4 else st["B"]
            c = ch & 3
            hi, lo = r.get(0xA4 + c) or 0, r.get(0xA0 + c) or 0
            fnum, block = (hi & 7) << 8 | lo, hi >> 3 & 7
            semi = round(12 * math.log2(fnum)) + 12 * block if fnum else -1
            out.append((idx, ("F", d, semi, r.get(0xB0 + c)) + tuple(r.get(0x40 + c + 4 * op) for op in range(4)), ()))
        elif idx in psg:
            ch, tone = psg[idx]
            out.append((idx, ("P", ch, tone if ch < 3 else tone & 7), ()))
    return out


def vgm_md(ev, tC, tE, title, game="", system="Sega Mega Drive", year="",
           ym_clock=7670453, psg_clock=3579545, max_s=None):
    ev = _drop_timers([e for e in ev if e[1] in ("A", "B", "P")])
    pre = [e for e in ev if e[0] < tC]
    song = [e for e in ev if e[0] >= tC]
    state = {"A": {}, "B": {}}
    psg_pre = {}                      # the last of each PSG register before the song: (latch byte, data byte)
    latch = 0
    for _, k, a, d in pre:
        if k == "P":
            if d & 0x80:
                latch = d >> 4 & 7
                psg_pre[latch] = [d, None]
            elif latch in psg_pre:
                psg_pre[latch][1] = d
        else:
            state[k][a] = d
    seq_all = [e[1:] for e in song]
    starts = sorted([i for i, x in enumerate(seq_all) if is_note_md(*x)] + [i for i, _, _ in _psg_notes(seq_all)])
    if not starts: return None, "no notes"
    first = starts[0]
    t_start = song[first][0]
    body, setup = song[first:], song[:first]
    seq = [e[1:] for e in body]
    times = [round((e[0] - t_start) * RATE) for e in body]
    at_start = {"A": dict(state["A"]), "B": dict(state["B"])}
    for _, k, a, d in setup:
        if k in at_start: at_start[k][a] = d
    syms = _note_syms_md(seq, at_start)
    loop = find_loop_notes(seq, times, syms)
    if not loop:
        fm = [x for x in syms if x[1][0] == "F"]
        if len(fm) >= 64 and len(fm) >= 0.3 * len(syms):
            loop = find_loop_notes(seq, times, fm)
    if loop:
        i0, end_i = loop
        end_t = times[end_i] if end_i < len(times) else times[-1]
    else:
        last = max(i for i, _, _ in syms) if syms else 0
        end_i = len(body); end_t = min(round((tE - t_start) * RATE), times[last] + 3 * RATE)
        if max_s and end_t > max_s * RATE:
            end_t = max_s * RATE
            end_i = next((i for i, t in enumerate(times) if t > end_t), len(body))
        i0 = None
    init = []
    for p in ("A", "B"):
        for a in sorted(state[p]):
            if a in (0x28, 0x2A) or (p == "B" and a < 0x30): continue
            init.append((p, a, state[p][a]))
    init += [("A", 0x28, ch) for ch in (0, 1, 2, 4, 5, 6)]           # FM key off
    init += [("P", 0, 0x9F | ch << 5) for ch in range(4)]             # PSG silent
    for lt in sorted(psg_pre):
        if lt & 1: continue                                             # volumes: the song sets its own
        b1, b2 = psg_pre[lt]
        init.append(("P", 0, b1))
        if b2 is not None: init.append(("P", 0, b2))
    out = bytearray()
    def w(k, a, d):
        if k == "P": out.extend((0x50, d))
        else: out.extend((0x52 if k == "A" else 0x53, a, d))
    for x in init: w(*x)
    for _, k, a, d in setup: w(k, a, d)
    now = 0; loop_off = None
    def wait(n):
        while n > 0:
            k = min(n, 65535); out.extend((0x61, k & 255, k >> 8)); n -= k
    for i in range(end_i):
        wait(times[i] - now); now = times[i]
        if i == i0: loop_off = len(out)
        w(*body[i][1:])
    if i0 is not None and loop_off is None: loop_off = len(out)
    wait(end_t - now); now = end_t
    out.append(0x66)
    h = bytearray(_header(now, loop_off, times[i0] if i0 is not None else None, {0x0C: psg_clock, 0x2C: ym_clock}, len(out)))
    struct.pack_into("<HB", h, 0x28, 0x0009, 16)       # the Mega Drive's SN76489: feedback 0x0009, 16-bit shift
    f = bytes(h) + bytes(out) + _gd3(title, game, system, year)
    f = f[:4] + struct.pack("<I", len(f) - 4) + f[8:]
    info = {"length_s": now / RATE, "notes": len(syms),
            "loop_s": (now - times[i0]) / RATE if i0 is not None else None, "intro_s": times[i0] / RATE if i0 is not None else None}
    return f, info


# ------------------------------------------------------------------ Super Nintendo (SPC)
def _spc_syms(seq, init):
    """Each voice's key-on, with its pitch and sample."""
    dsp = dict(init)
    out = []
    for idx, (k, a, d) in enumerate(seq):
        if k != "D":
            continue
        dsp[a] = d
        if a == 0x4C and d:
            for v in range(8):
                if d >> v & 1:
                    out.append((idx, (v, dsp.get(v << 4 | 3, 0) << 8 | dsp.get(v << 4 | 2, 0), dsp.get(v << 4 | 4, 0)), ()))
    return out


def spc_file(raw, title="", game="", year="", play_s=0, fade_ms=10000, artist=""):
    """An SPC file from rip_snes.lua's snapshot of the sound chip (RAM, DSP and CPU registers)."""
    head, ram = raw.split(b"\nRAM\n", 1)
    info = {}
    for line in head.decode().splitlines():
        k, *v = line.split()
        info[k] = v
    vals = info["PC"]
    regs = {"PC": int(vals[0], 16)}
    for i in range(1, len(vals) - 1, 2):
        regs[vals[i]] = int(vals[i + 1], 16)
    dsp = bytearray(bytes.fromhex(info["DSP"][0]))
    io = bytes.fromhex(info["IO"][0])
    ports = bytes.fromhex(info["PORTS"][0])
    ram = bytearray(ram[:0x10000])
    ram[0xF1] = io[1] & 0x87                    # (the port-clearing bits act on write only)
    ram[0xF2] = io[2]
    ram[0xF4:0xF8] = ports                       # what the sound CPU reads from the main CPU
    ram[0xFA:0xFD] = io[0xA:0xD]                 # timer targets
    ram[0xFD:0x100] = b"\0\0\0"
    dsp[0x5C] = 0                                # no key-off pending (the key-on is the first note: kept)
    h = bytearray(0x100)
    h[0:33] = b"SNES-SPC700 Sound File Data v0.30"
    h[33:35] = b"\x1a\x1a"; h[35] = 26; h[36] = 30
    struct.pack_into("<H", h, 0x25, regs["PC"])
    h[0x27] = regs["A"] & 0xFF; h[0x28] = regs["X"] & 0xFF; h[0x29] = regs["Y"] & 0xFF
    h[0x2A] = regs["P"] & 0xFF; h[0x2B] = regs["SP"] & 0xFF

    def txt(off, n, v):
        b = str(v).encode("latin-1", "replace")[:n]
        h[off:off + len(b)] = b
    txt(0x2E, 32, title); txt(0x4E, 32, game); txt(0x6E, 16, "RcadeStation"); txt(0x7E, 32, f"Ripped from the game {year}".strip())
    if play_s:
        txt(0xA9, 3, min(999, int(math.ceil(play_s)))); txt(0xAC, 5, int(fade_ms))
    txt(0xB1, 32, artist)
    return bytes(h) + bytes(ram) + bytes(dsp) + bytes(64) + bytes(ram[0xFFC0:0x10000])


def spc_song(ev, tC, tE, raw, title, game="", system="Super Nintendo", year="", max_s=None):
    """The SPC file for one song, and its length and loop (from when its notes repeat)."""
    pre = [e for e in ev if e[0] < tC and e[1] == "D"]
    song = [e for e in ev if e[0] >= tC and e[1] == "D"]
    init = {}
    for _, _, a, d in pre:
        init[a] = d
    starts = [i for i, e in enumerate(song) if e[2] == 0x4C and e[3]]
    if not starts:
        return None, "no notes"
    first = starts[0]
    t_start = song[first][0]
    for _, _, a, d in song[:first]:
        init[a] = d
    body = song[first:]
    seq = [e[1:] for e in body]
    times = [round((e[0] - t_start) * RATE) for e in body]
    syms = _spc_syms(seq, init)
    loop = find_loop_notes(seq, times, syms)
    if loop:
        i0, end_i = loop
        end_t = times[end_i] if end_i < len(times) else times[-1]
        intro, period = times[i0] / RATE, (end_t - times[i0]) / RATE
        length = intro + period
        play, fade = intro + 2 * period, 10000
    else:
        last = max(i for i, _, _ in syms)
        end_t = min(round((tE - t_start) * RATE), times[last] + 3 * RATE)
        if max_s:
            end_t = min(end_t, max_s * RATE)
        intro = period = None
        length = play = end_t / RATE
        fade = 1000 if not max_s or end_t < max_s * RATE else 8000
    f = spc_file(raw, title, game, year, play, fade)
    return f, {"length_s": length, "loop_s": period, "intro_s": intro}


# ------------------------------------------------------------------ Master System / Game Gear (SN76489)
def vgm_sn(ev, tC, tE, title, game="", system="Sega Master System", year="", max_s=None, psg_clock=3579545, ti=False):
    """The PSG's writes (P), the Game Gear's stereo register (G) and the Mark III FM unit's YM2413 (F)
    from the song's first note on."""
    ev = [e for e in ev if e[1] in ("P", "G", "F")]
    fm_pre = {}
    for _, k, a, d in ev:
        if k == "F" and _ < tC:
            fm_pre[a] = d
    pre = [e for e in ev if e[0] < tC]
    song = [e for e in ev if e[0] >= tC]
    psg_pre, latch, stereo = {}, 0, None
    for _, k, a, d in pre:
        if k == "G":
            stereo = d
        elif d & 0x80:
            latch = d >> 4 & 7
            psg_pre[latch] = [d, None]
        elif latch in psg_pre:
            psg_pre[latch][1] = d
    seq_all = [e[1:] for e in song]
    notes = sorted(_psg_notes(seq_all) + [(i, 0, 0) for i, _, _ in _opll_notes(seq_all)])[:1]
    if not notes:
        return None, "no notes"
    first = notes[0][0]
    t_start = song[first][0]
    body, setup = song[first:], song[:first]
    seq = [e[1:] for e in body]
    times = [round((e[0] - t_start) * RATE) for e in body]
    syms = sorted([(i, ("P", ch, tone if ch < 3 else tone & 7), ()) for i, ch, tone in _psg_tones(seq)]
                  + [(i, ("F", ch, v), ()) for i, ch, v in _opll_notes(seq)])
    loop = find_loop_notes(seq, times, syms)
    if loop:
        i0, end_i = loop
        end_t = times[end_i] if end_i < len(times) else times[-1]
    else:
        last = max(i for i, _, _ in syms)
        end_i = len(body); end_t = min(round((tE - t_start) * RATE), times[last] + 3 * RATE)
        if max_s and end_t > max_s * RATE:
            end_t = max_s * RATE
            end_i = next((i for i, t in enumerate(times) if t > end_t), len(body))
        i0 = None
    out = bytearray()
    def w(k, a, d):
        if k == "F":
            out.extend((0x51, a, d))
        elif k == "P":
            out.extend((0x50, d))
        elif k == "G":
            out.extend((0x4F, d))
    # the FM unit as the song found it (instruments, volumes), every channel keyed off
    for a in sorted(fm_pre):
        w("F", a, fm_pre[a] & ~0x10 if 0x20 <= a <= 0x28 else fm_pre[a] & 0x20 if a == 0x0E else fm_pre[a])
    for ch in range(4):
        w("P", 0, 0x9F | ch << 5)                                   # silent
    for lt in sorted(psg_pre):
        if lt & 1: continue                                         # volumes: the song sets its own
        b1, b2 = psg_pre[lt]
        w("P", 0, b1)
        if b2 is not None: w("P", 0, b2)
    if stereo is not None:
        w("G", 0, stereo)
    for _, k, a, d in setup: w(k, a, d)
    now = 0; loop_off = None
    def wait(n):
        while n > 0:
            k = min(n, 65535); out.extend((0x61, k & 255, k >> 8)); n -= k
    for i in range(end_i):
        wait(times[i] - now); now = times[i]
        if i == i0: loop_off = len(out)
        w(*body[i][1:])
    if i0 is not None and loop_off is None: loop_off = len(out)
    wait(end_t - now); now = end_t
    out.append(0x66)
    fm_on = bool(fm_pre) or any(e[1] == "F" for e in body)
    h = bytearray(_header(now, loop_off, times[i0] if i0 is not None else None,
                          {0x0C: psg_clock, **({0x10: 3579545} if fm_on else {})}, len(out)))
    if ti:      # Texas Instruments' own SN76489A (SG-1000, ColecoVision): feedback 0x0003, 15-bit shift
        struct.pack_into("<HB", h, 0x28, 0x0003, 15)
    else:       # Sega's SN76489: feedback 0x0009, 16-bit shift
        struct.pack_into("<HB", h, 0x28, 0x0009, 16)
    f = bytes(h) + bytes(out) + _gd3(title, game, system, year)
    f = f[:4] + struct.pack("<I", len(f) - 4) + f[8:]
    info = {"length_s": now / RATE, "notes": len(syms),
            "loop_s": (now - times[i0]) / RATE if i0 is not None else None, "intro_s": times[i0] / RATE if i0 is not None else None}
    return f, info


# ------------------------------------------------------------------ NES (2A03 APU)
def _nes_notes(seq):
    """A channel's note: its length counter loading ($4003/7/B/F), with the period it starts at."""
    reg, out = {}, []
    for i, (k, a, d) in enumerate(seq):
        if k != "N":
            continue
        reg[a] = d
        if a in (3, 7, 0xB):
            out.append((i, ("N", a >> 2, (d & 7) << 8 | reg.get(a - 1, 0)), ()))
        elif a == 0xF:
            out.append((i, ("N", 3, reg.get(0xE, 0) & 0x8F), ()))
        elif a == 0x83 and not d & 0x80:                # the FDS channel: a new pitch
            f = (d & 0xF) << 8 | reg.get(0x82, 0)
            if f and f != reg.get("fds"):
                reg["fds"] = f
                out.append((i, ("N", 5, f), ()))
    return out


def vgm_nes(ev, tC, tE, dmc, title, game="", system="Nintendo Entertainment System", year="", max_s=None,
            clock=1789772):
    """The APU's writes from the song's first note on, with $C000-$FFFF (DPCM samples) as a RAM block."""
    ev = [e for e in ev if e[1] == "N"]
    pre = [e for e in ev if e[0] < tC]
    song = [e for e in ev if e[0] >= tC]
    state = {}
    for _, _, a, d in pre:
        state[a] = d
    starts = _nes_notes([e[1:] for e in song])
    if not starts:
        return None, "no notes"
    first = starts[0][0]
    t_start = song[first][0]
    body, setup = song[first:], song[:first]
    seq = [e[1:] for e in body]
    times = [round((e[0] - t_start) * RATE) for e in body]
    syms = _nes_notes(seq)
    loop = find_loop_notes(seq, times, syms)
    if loop:
        i0, end_i = loop
        end_t = times[end_i] if end_i < len(times) else times[-1]
    else:
        last = max(i for i, _, _ in syms)
        end_i = len(body); end_t = min(round((tE - t_start) * RATE), times[last] + 3 * RATE)
        if max_s and end_t > max_s * RATE:
            end_t = max_s * RATE
            end_i = next((i for i, t in enumerate(times) if t > end_t), len(body))
        i0 = None
    out = bytearray()
    if dmc:
        out.extend(b"\x67\x66\xC2" + struct.pack("<I", len(dmc) + 2) + struct.pack("<H", 0xC000) + dmc)
    fds = any(a >= 0x23 for _, _, a, _ in ev)
    def w(a, d):
        # VGM's NES registers: 00-1F = $4000-$401F, 20-3E = the FDS's $4080-$409E, 3F = $4023, 40-7F = $4040-$407F
        if a >= 0x80:
            a -= 0x60
        elif a == 0x23:
            a = 0x3F
        out.extend((0xB4, a, d))
    w(0x15, 0)                                                  # every channel off
    if fds:
        # the disk unit's sound on, and its wavetable (writable only while $4089 bit 7 is set) as it was
        w(0x23, state.get(0x23, 0x83) | 0x02)
        w(0x89, 0x80)
        for a in range(0x40, 0x80):
            if a in state:
                w(a, state[a])
    for a in sorted(state):                                     # the registers as the song found them
        if a not in (3, 7, 0xB, 0xF, 0x15, 0x83, 0x23) and not 0x40 <= a < 0x80:   # (no notes, no channel enables)
            w(a, state[a])
    # the channels on again as the game left them (that starts no note: their length counters are 0), for a
    # driver that sets $4015 once at boot (Metroid)
    w(0x15, state.get(0x15, 0x0F))
    for _, _, a, d in setup:
        w(a, d)
    now = 0; loop_off = None
    def wait(n):
        while n > 0:
            k = min(n, 65535); out.extend((0x61, k & 255, k >> 8)); n -= k
    for i in range(end_i):
        wait(times[i] - now); now = times[i]
        if i == i0: loop_off = len(out)
        w(*body[i][2:])
    if i0 is not None and loop_off is None: loop_off = len(out)
    wait(end_t - now); now = end_t
    out.append(0x66)
    h = bytearray(_header(now, loop_off, times[i0] if i0 is not None else None, {0x84: clock | (0x80000000 if fds else 0)}, len(out),
                          size=0xC0, version=0x161))
    f = bytes(h) + bytes(out) + _gd3(title, game, system, year)
    f = f[:4] + struct.pack("<I", len(f) - 4) + f[8:]
    info = {"length_s": now / RATE, "notes": len(syms),
            "loop_s": (now - times[i0]) / RATE if i0 is not None else None, "intro_s": times[i0] / RATE if i0 is not None else None}
    return f, info


# ------------------------------------------------------------------ PC Engine (HuC6280 PSG)
def _pce_notes(seq):
    """A channel switching on, or a new pitch on a sounding channel (more than 2%: not vibrato)."""
    sel, on, freq, at, out = 0, [False] * 8, [0] * 8, [0] * 8, []
    for i, (k, a, d) in enumerate(seq):
        if k != "H":
            continue
        if a == 0:
            sel = d & 7
        elif a == 2:
            freq[sel] = (freq[sel] & 0xF00) | d
        elif a == 3:
            freq[sel] = (freq[sel] & 0xFF) | (d & 0xF) << 8
            if on[sel] and freq[sel] and abs(freq[sel] - at[sel]) > 0.02 * max(at[sel], 1):
                at[sel] = freq[sel]
                out.append((i, ("H", sel, freq[sel]), ()))
        elif a == 4:
            was = on[sel]
            on[sel] = bool(d & 0x80) and not d & 0x40 and bool(d & 0x1F)
            if on[sel] and not was:
                at[sel] = freq[sel]
                out.append((i, ("H", sel, freq[sel]), ()))
    return out


def vgm_pce(ev, tC, tE, title, game="", system="PC Engine", year="", max_s=None, clock=3579545):
    """The PSG's writes from the song's first note on; before it each channel as the song found it
    (registers and its 32-sample waveform), switched off."""
    ev = [e for e in ev if e[1] == "H"]
    pre = [e for e in ev if e[0] < tC]
    song = [e for e in ev if e[0] >= tC]
    sel, regs, wave, glob = 0, [dict() for _ in range(8)], [[] for _ in range(8)], {}
    for _, _, a, d in pre:
        if a == 0:
            sel = d & 7
        elif a in (1, 8, 9):
            glob[a] = d
        elif a == 6:
            wave[sel] = (wave[sel] + [d])[-32:]
        else:
            if a == 4 and d & 0x40 and not d & 0x80:
                wave[sel] = []
            regs[sel][a] = d
    notes = _pce_notes([e[1:] for e in song])
    if not notes:
        return None, "no notes"
    first = notes[0][0]
    t_start = song[first][0]
    body, setup = song[first:], song[:first]
    seq = [e[1:] for e in body]
    times = [round((e[0] - t_start) * RATE) for e in body]
    syms = _pce_notes(seq)
    loop = find_loop_notes(seq, times, syms)
    if loop:
        i0, end_i = loop
        end_t = times[end_i] if end_i < len(times) else times[-1]
    else:
        last = max(i for i, _, _ in syms)
        end_i = len(body); end_t = min(round((tE - t_start) * RATE), times[last] + 3 * RATE)
        if max_s and end_t > max_s * RATE:
            end_t = max_s * RATE
            end_i = next((i for i, t in enumerate(times) if t > end_t), len(body))
        i0 = None
    out = bytearray()
    def w(a, d):
        out.extend((0xB9, a, d))
    for a in (1, 8, 9):
        if a in glob:
            w(a, glob[a])
    for ch in range(6):
        w(0, ch)
        w(4, 0x40); w(4, 0)                                     # off, waveform index back to 0
        for d in wave[ch]:
            w(6, d)
        for a in (2, 3, 5, 7):
            if a in regs[ch]:
                w(a, regs[ch][a])
    w(0, sel)
    for _, _, a, d in setup:
        w(a, d)
    now = 0; loop_off = None
    def wait(n):
        while n > 0:
            k = min(n, 65535); out.extend((0x61, k & 255, k >> 8)); n -= k
    for i in range(end_i):
        wait(times[i] - now); now = times[i]
        if i == i0: loop_off = len(out)
        w(*body[i][2:])
    if i0 is not None and loop_off is None: loop_off = len(out)
    wait(end_t - now); now = end_t
    out.append(0x66)
    h = bytearray(_header(now, loop_off, times[i0] if i0 is not None else None, {0xA4: clock}, len(out),
                          size=0xC0, version=0x161))
    f = bytes(h) + bytes(out) + _gd3(title, game, system, year)
    f = f[:4] + struct.pack("<I", len(f) - 4) + f[8:]
    info = {"length_s": now / RATE, "notes": len(syms),
            "loop_s": (now - times[i0]) / RATE if i0 is not None else None, "intro_s": times[i0] / RATE if i0 is not None else None}
    return f, info


# ------------------------------------------------------------------ Game Boy (DMG APU)
_GB_TRIG = {0x04: 0, 0x09: 1, 0x0E: 2, 0x13: 3}      # NRx4 (trigger, frequency high bits) -> channel
_GB_LO = {0x03: 0, 0x08: 1, 0x0D: 2}                 # NRx3: frequency low bits


def _gb_audible(reg, ch):
    """The channel's DAC is on with a volume (the wave channel: NR30 bit 7 and an output level)."""
    if ch == 2:
        return bool(reg.get(0x0A, 0) & 0x80) and bool(reg.get(0x0C, 0) & 0x60)
    return bool(reg.get((0x02, 0x07, None, 0x11)[ch], 0) & 0xF8)


def _gb_notes(seq):
    """A trigger the channel can be heard with, or a new pitch on a sounding channel (more than 2%: not
    vibrato). The noise channel's "pitch" is its polynomial register."""
    reg, freq, at, out = {}, [0] * 4, [0] * 4, []
    for i, (k, a, d) in enumerate(seq):
        if k != "B":
            continue
        reg[a] = d
        if a in _GB_LO:
            ch = _GB_LO[a]
            freq[ch] = (freq[ch] & 0x700) | d
        elif a in _GB_TRIG:
            ch = _GB_TRIG[a]
            if ch < 3:
                freq[ch] = (freq[ch] & 0xFF) | (d & 7) << 8
            else:
                freq[ch] = reg.get(0x12, 0)
            if d & 0x80:
                if _gb_audible(reg, ch):
                    at[ch] = freq[ch]
                    out.append((i, ("B", ch, freq[ch]), ()))
                continue
        else:
            continue
        ch = _GB_LO.get(a, _GB_TRIG.get(a))
        # (a pitch change without a trigger: 2048 - f is the period; compare those)
        if ch < 3 and _gb_audible(reg, ch) and abs((2048 - freq[ch]) - (2048 - at[ch])) > 0.02 * max(2048 - at[ch], 1):
            at[ch] = freq[ch]
            out.append((i, ("B", ch, freq[ch]), ()))
    return out


def vgm_gb(ev, tC, tE, title, game="", system="Game Boy", year="", max_s=None, clock=4194304):
    """The APU's writes (FF10-FF3F) from the song's first note on; before it the APU powered on, the
    master volume and panning, each channel's registers as the song found them (no trigger) and the
    wave channel's 32 samples."""
    ev = [e for e in ev if e[1] == "B"]
    pre = [e for e in ev if e[0] < tC]
    song = [e for e in ev if e[0] >= tC]
    state = {}
    for _, _, a, d in pre:
        state[a] = d
    notes = _gb_notes([e[1:] for e in song])
    if not notes:
        return None, "no notes"
    first = notes[0][0]
    t_start = song[first][0]
    body, setup = song[first:], song[:first]
    seq = [e[1:] for e in body]
    times = [round((e[0] - t_start) * RATE) for e in body]
    syms = _gb_notes(seq)
    loop = find_loop_notes(seq, times, syms)
    if loop:
        i0, end_i = loop
        end_t = times[end_i] if end_i < len(times) else times[-1]
    else:
        last = max(i for i, _, _ in syms)
        end_i = len(body); end_t = min(round((tE - t_start) * RATE), times[last] + 3 * RATE)
        if max_s and end_t > max_s * RATE:
            end_t = max_s * RATE
            end_i = next((i for i, t in enumerate(times) if t > end_t), len(body))
        i0 = None
    out = bytearray()
    def w(a, d):
        out.extend((0xB3, a, d))
    w(0x16, 0x80)                                               # NR52: power on
    for a in (0x14, 0x15):                                      # NR50, NR51
        if a in state: w(a, state[a])
    for a in (0x00, 0x01, 0x02, 0x03, 0x06, 0x07, 0x08, 0x0B, 0x0C, 0x0D, 0x10, 0x11, 0x12):
        if a in state: w(a, state[a])
    for a in (0x04, 0x09, 0x0E, 0x13):                          # frequency high bits and length enable, no trigger
        if a in state: w(a, state[a] & 0x7F)
    w(0x0A, 0x00)                                               # the wave channel's DAC off while its RAM is written
    for a in range(0x20, 0x30):
        if a in state: w(a, state[a])
    if 0x0A in state: w(0x0A, state[0x0A])
    for _, _, a, d in setup:
        w(a, d)
    now = 0; loop_off = None
    def wait(n):
        while n > 0:
            k = min(n, 65535); out.extend((0x61, k & 255, k >> 8)); n -= k
    for i in range(end_i):
        wait(times[i] - now); now = times[i]
        if i == i0: loop_off = len(out)
        w(*body[i][2:])
    if i0 is not None and loop_off is None: loop_off = len(out)
    wait(end_t - now); now = end_t
    out.append(0x66)
    h = bytearray(_header(now, loop_off, times[i0] if i0 is not None else None, {0x80: clock}, len(out),
                          size=0xC0, version=0x161))
    f = bytes(h) + bytes(out) + _gd3(title, game, system, year)
    f = f[:4] + struct.pack("<I", len(f) - 4) + f[8:]
    info = {"length_s": now / RATE, "notes": len(syms),
            "loop_s": (now - times[i0]) / RATE if i0 is not None else None, "intro_s": times[i0] / RATE if i0 is not None else None}
    return f, info
