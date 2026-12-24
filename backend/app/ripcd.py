"""CD soundtracks: a disc game's music is often plain CD audio tracks next to its data (Sega CD,
PC Engine CD, PC-FX, Saturn, 3DO, some PlayStation games). Ripping those is reading them off the
player's own disc image, the same as ripping an audio CD: no emulator needed.

The image (a CHD, or a .cue with its .bin files, or the first disc of an .m3u) comes out as a cue
sheet and raw sectors (chdman extractcd for a CHD); each AUDIO track, from its INDEX 01 to where the
next track starts, is 44.1 kHz 16-bit stereo, and goes to MP3 with LAME (VBR ~190 kbps, plays in
every browser and every music player a downloaded album lands in). Track numbers stay the disc's,
so "02 Track 2" is the CD's track 2; the name list (tracknames.py) keys on them like a song number.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

log = logging.getLogger("rcade.soundrip")

CD_SYSTEMS = {"segacd", "megacd", "saturn", "psx", "pcecd", "tgcd", "pcfx", "3do"}
LAME = shutil.which("lame") or "/usr/bin/lame"
CHDMAN = shutil.which("chdman") or "/usr/bin/chdman"
SECTOR = {"AUDIO": 2352, "MODE1/2048": 2048, "MODE1/2352": 2352, "MODE2/2336": 2336, "MODE2/2352": 2352,
          "MODE2/2048": 2048, "CDG": 2448, "CDI/2336": 2336, "CDI/2352": 2352}
MIN_S = 3.0          # shorter: a click or a silent gap track


def is_cd(g: dict) -> bool:
    return g["system_id"] in CD_SYSTEMS


def support(g: dict) -> dict:
    if not Path(LAME).exists():
        return {"ok": False, "why": "This server has no MP3 encoder (lame) to rip CD audio with."}
    ext = Path(g["file_name"]).suffix.lower()
    if ext == ".chd" and not Path(CHDMAN).exists():
        return {"ok": False, "why": "This server has no chdman to read CHD discs with."}
    if ext not in (".chd", ".cue", ".m3u"):
        return {"ok": False, "why": f"CD audio can be ripped from .chd and .cue discs, not {ext or 'this file'}."}
    return {"ok": True, "board": "CD audio"}


def _msf(s: str) -> int:
    m, sec, f = (int(x) for x in s.split(":"))
    return (m * 60 + sec) * 75 + f


def parse_cue(text: str) -> list[dict]:
    """[{n, mode, file, idx0, idx1}] in disc order (sector positions within their own file)."""
    tracks, cur_file = [], None
    for line in text.splitlines():
        p = line.strip()
        m = re.match(r'FILE\s+"?(.*?)"?\s+(\w+)$', p, re.I)
        if m:
            cur_file = m.group(1)
            continue
        m = re.match(r"TRACK\s+(\d+)\s+(\S+)", p, re.I)
        if m:
            tracks.append({"n": int(m.group(1)), "mode": m.group(2).upper(), "file": cur_file, "idx0": None, "idx1": None})
            continue
        m = re.match(r"INDEX\s+(\d+)\s+(\d+:\d+:\d+)", p, re.I)
        if m and tracks:
            k = "idx0" if int(m.group(1)) == 0 else "idx1" if int(m.group(1)) == 1 else None
            if k:
                tracks[-1][k] = _msf(m.group(2))
    return tracks


def audio_spans(tracks: list[dict], folder: Path) -> list[dict]:
    """Byte ranges of each AUDIO track's music (INDEX 01 to the next track's start) in its file."""
    out = []
    by_file: dict[str, list[dict]] = {}
    for t in tracks:
        by_file.setdefault(t["file"], []).append(t)
    for fname, ts in by_file.items():
        path = folder / fname
        if not path.exists():
            alt = next((p for p in folder.iterdir() if p.name.lower() == Path(fname).name.lower()), None)
            if not alt:
                raise RuntimeError(f"The disc's {fname} is missing")
            path = alt
        size = path.stat().st_size
        base, pos = 0, 0           # byte offset of sector pos (each track has its own sector size)
        starts = []
        for t in ts:
            first = t["idx0"] if t["idx0"] is not None else t["idx1"] or 0
            sz = SECTOR.get(t["mode"], 2352)
            starts.append((first, sz))
        offs = []
        for i, (first, sz) in enumerate(starts):
            if i:
                psz = starts[i - 1][1]
                base += (first - pos) * psz
            pos = first
            offs.append(base)
        for i, t in enumerate(ts):
            if t["mode"] != "AUDIO":
                continue
            first, sz = starts[i]
            a = offs[i] + ((t["idx1"] if t["idx1"] is not None else first) - first) * sz
            b = offs[i + 1] if i + 1 < len(ts) else size
            if b - a >= MIN_S * 44100 * 4:
                out.append({"n": t["n"], "path": path, "start": a, "end": b})
    return out


def _big_endian(path: Path, start: int, end: int) -> bool:
    """CD audio is little-endian; some images carry it swapped. Music is smooth: the wrong byte
    order turns it into noise, so the order with the smaller sample-to-sample steps is the right one."""
    import array
    with path.open("rb") as f:
        f.seek(start + (end - start) // 3)
        raw = f.read(min(end - start, 1 << 20)) or b""
    raw = raw[: len(raw) // 2 * 2]
    if len(raw) < 4000:
        return False
    le = array.array("h", raw)
    be = array.array("h", raw); be.byteswap()
    step = lambda a: sum(abs(a[i] - a[i - 2]) for i in range(2, len(a), 7))
    return step(be) < step(le) * 0.5


def _silent(path: Path, start: int, end: int, swap: bool) -> bool:
    import array
    with path.open("rb") as f:
        peak = 0
        for at in range(start, end, max(4, (end - start) // 24) // 4 * 4):
            f.seek(at)
            a = array.array("h", f.read(8820)[:8820 // 2 * 2])
            if swap:
                a.byteswap()
            peak = max(peak, max((abs(x) for x in a), default=0))
            if peak > 300:
                return False
    return True


# Not every audio track is music: discs carry their cutscenes' voices and their sound beds (rain and
# hoofbeats under an intro) as CD audio too. Three measures, tried on Rondo of Blood and Alshark:
# rain and other noise have no notes (the spectrum is flat between 100 Hz and 2 kHz, where even
# distorted guitars keep their harmonics); speech has no beat (the onsets never repeat at a steady
# tempo) unless it's a held, tonal piece like an organ requiem; and a voice track is mostly pauses.
# A track that looks like none of these is music. The others are set aside, not thrown away: a
# curator can put one back ("It's music").
NOISE_FLAT, MIN_BEAT, TONAL, MAX_QUIET = 0.2, 0.12, 0.9, 0.3


def measure(span: dict, swap: bool) -> dict:
    import numpy as np
    with span["path"].open("rb") as f:
        f.seek(span["start"])
        raw = np.frombuffer(f.read(span["end"] - span["start"]), "<i2" if not swap else ">i2")
    x = raw[: len(raw) // 2 * 2].reshape(-1, 2).astype(np.float32).mean(1)[::2] / 32768    # mono, 22 kHz
    sr = 22050
    if len(x) < sr * 2:
        return {}
    n, hop = 2048, 1024
    fr = np.lib.stride_tricks.sliding_window_view(x, n)[::hop] * np.hanning(n).astype(np.float32)
    S = np.abs(np.fft.rfft(fr, axis=1)) ** 2 + 1e-12
    f = np.fft.rfftfreq(n, 1 / sr)
    rms = np.sqrt(fr.var(axis=1))
    loud = rms > max(1e-3, float(np.percentile(rms, 90)) * 0.1)
    if loud.sum() < 8:
        return {"flat": 0, "beat": 0, "tonal": 0, "quiet": 1.0}
    band = (f > 100) & (f < 2000)
    Sb = S[loud][:, band]
    flat = float(np.median(np.exp(np.log(Sb).mean(1)) / Sb.mean(1)))
    k = max(1, int(0.05 * Sb.shape[1]))
    tonal = float(np.median(np.sort(Sb, axis=1)[:, -k:].sum(1) / Sb.sum(1)))
    # the beat: how strongly the onsets repeat at one tempo (a lag of 0.25 to 2 s)
    flux = np.maximum(0, np.diff(np.log(S[:, f < 2150]), axis=0)).sum(1)
    flux = flux - flux.mean()
    fps = sr / hop
    ac = np.correlate(flux, flux, "full")[len(flux) - 1:]
    ac = ac / (ac[0] + 1e-9)
    beat = float(ac[int(0.25 * fps):int(2 * fps)].max())
    quiet = float(1 - loud.mean())
    return {"flat": round(flat, 3), "beat": round(beat, 3), "tonal": round(tonal, 3), "quiet": round(quiet, 3)}


def not_music(m: dict) -> str | None:
    """Why a track isn't music, or None when it is."""
    if not m:
        return None
    if m["flat"] > NOISE_FLAT:
        return "Sound effects or ambience: no notes in it"
    if m["quiet"] > MAX_QUIET:
        return "Mostly pauses: a voice or a cutscene"
    if m["beat"] < MIN_BEAT and m["tonal"] < TONAL:
        return "No beat or held notes: a voice or a cutscene"
    return None


def _encode(span: dict, out: Path, swap: bool, title: str, game: str) -> None:
    cmd = [LAME, "--quiet", "-r", "-s", "44.1", "--bitwidth", "16", "--signed",
           "--big-endian" if swap else "--little-endian", "-m", "j", "-V", "2",
           "--tt", title, "--tl", game, "--tn", str(span["n"]), "--add-id3v2", "-", str(out)]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    with span["path"].open("rb") as f:
        f.seek(span["start"])
        left = span["end"] - span["start"]
        while left > 0:
            b = f.read(min(left, 1 << 20))
            if not b:
                break
            p.stdin.write(b)
            left -= len(b)
    p.stdin.close()
    if p.wait() != 0:
        raise RuntimeError("The MP3 encoder failed: " + p.stderr.read().decode(errors="replace")[-300:])


def copy_disc(g: dict, work: Path) -> tuple[Path, Path]:
    """The disc into work/: returns (the cue sheet to read, the image the checksum is taken of)."""
    from .api_library import _folder_src, _full
    folder, src = _folder_src(g)
    rel = _full(folder, g["rel_path"])
    name = Path(g["file_name"]).name
    if name.lower().endswith(".m3u"):
        with src.open(rel) as fi:
            first = next((ln.strip() for ln in fi.read().decode("utf-8", "replace").splitlines()
                          if ln.strip() and not ln.startswith("#")), None)
        if not first:
            raise RuntimeError("The game's .m3u lists no disc")
        rel, name = str(Path(rel).parent / first), Path(first).name
    with src.open(rel) as fi, (work / name).open("wb") as fo:
        shutil.copyfileobj(fi, fo, 1 << 20)
    disc = work / name
    if name.lower().endswith(".chd"):
        r = subprocess.run([CHDMAN, "extractcd", "-i", str(disc), "-o", str(work / "x.cue"), "-ob", str(work / "x.bin")],
                           capture_output=True, text=True, timeout=1800)
        if r.returncode != 0:
            raise RuntimeError("chdman couldn't read the disc: " + (r.stderr or r.stdout)[-300:])
        return work / "x.cue", disc
    # a cue sheet: its .bin files from the same folder
    for t in parse_cue(disc.read_text("latin-1")):
        fn = Path(t["file"]).name
        if not (work / fn).exists():
            with src.open(str(Path(rel).parent / fn)) as fi, (work / fn).open("wb") as fo:
                shutil.copyfileobj(fi, fo, 1 << 20)
    return disc, disc


def rip(gid: int, g: dict, set_status, work: Path) -> tuple[list[Path], list[dict], Path]:
    """Rip a disc's audio tracks into work/out: (files, tracks, image) for the pack."""
    set_status(gid, step="Copying the disc", pct=5)
    cue, image = copy_disc(g, work)
    set_status(gid, step="Reading the disc's tracks", pct=35)
    spans = audio_spans(parse_cue(cue.read_text("latin-1")), cue.parent)
    if not spans:
        raise RuntimeError("This disc has no CD audio tracks: its music is in the game's data, which can't be ripped yet.")
    swap = _big_endian(spans[0]["path"], spans[0]["start"], spans[0]["end"])
    spans = [s for s in spans if not _silent(s["path"], s["start"], s["end"], swap)]
    if not spans:
        raise RuntimeError("This disc's audio tracks are all silent.")
    out = work / "out"
    out.mkdir()
    game = re.sub(r"\s*[\(\[].*", "", g["title"]).strip() or g["title"]
    done = [0]
    files, tracks = [], []

    def one(s):
        f = out / f"{s['n']:02d} Track {s['n']}.mp3"
        _encode(s, f, swap, f"Track {s['n']}", game)
        done[0] += 1
        set_status(gid, step=f"Encoding the songs ({done[0]} of {len(spans)})", pct=40 + int(50 * done[0] / len(spans)))
        return f

    with ThreadPoolExecutor(max(1, min(6, (os.cpu_count() or 2) // 2))) as ex:
        files = list(ex.map(one, spans))
    set_status(gid, step="Telling music from voices and sound effects", pct=91)
    for s, f in zip(spans, files):
        m = measure(s, swap)
        tracks.append({"file": f.name, "cmd": s["n"], "length_s": round((s["end"] - s["start"]) / 176400, 2),
                       "loop_s": None, "intro_s": None, "measure": m, **({"aside": why} if (why := not_music(m)) else {})})
    return files, tracks, image
