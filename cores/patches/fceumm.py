#!/usr/bin/env python3
"""FCEUmm: exact save states for the Famicom Disk System, and the layers behind the 3D view.

1. Exact save states (RcadeStation rollback netplay).

The FDS sound unit's timing lives partly outside its save state: the sub-cycle
accumulator that decides when the next sound clock fires (fdso.count), the
envelope timer (fdso.envcount), the two envelope step counters (a static
inside DoEnv) and the render position (FBC). After a rollback they carry on
from frames that were undone, so the modulation clock (CLOC, B88) and the
envelope levels, which games can read back at $4090/$4092, drift apart.
Found by the boot test's rollback check (Bubble Bobble, FDS).

They are added to the state as new chunks. Older states still load (the
chunks are just missing), and plain NES games are unaffected.

2. The 3D view's frame data: see the second half of this file.

Usage: python3 fceumm.py /path/to/libretro-fceumm
"""
import sys
from pathlib import Path

root = Path(sys.argv[1]) / "src"
TAG = "RcadeStation: netplay-exact"


p = root / "fds_apu.c"
s = p.read_text()


def edit(old, new):
    global s
    if s.count(old) != 1:
        sys.exit(f"patch point in fds_apu.c found {s.count(old)}x, expected 1: {old[:70]!r}")
    s = s.replace(old, new, 1)


if TAG in s:
    sys.exit(0)        # already patched
# the envelope step counters and the render position move up, so the state can reach them
edit("\nstatic int32 FBC = 0;\n", "\n")
edit("\t\t\tstatic int counto[2] = { 0, 0 };\n\n", "")
edit("static FDSSOUND fdso;\n",
     f"static FDSSOUND fdso;\nstatic int counto[2] = {{ 0, 0 }};   /* {TAG}: was a static inside DoEnv */\nstatic int32 FBC = 0;\n")
edit('\tAddExState(&b17latch76, 4, 1, "B76");\n',
     '\tAddExState(&b17latch76, 4, 1, "B76");\n'
     f'\t/* {TAG}: the sound unit\'s timing */\n'
     '\tAddExState(&fdso.count, 8, 1, "FCNT");\n'
     '\tAddExState(&fdso.envcount, 8, 1, "FENV");\n'
     '\tAddExState(&counto[0], 4, 1, "FCO0");\n'
     '\tAddExState(&counto[1], 4, 1, "FCO1");\n'
     '\tAddExState(&FBC, 4, 1, "FFBC");\n')
p.write_text(s)


# ---------------------------------------------------------------- 3D view
"""The page's 3D view (frontend/src/player/nes3d.js) rebuilds each frame from
what the graphics chip drew, before the layers are flattened into a picture.
For every scanline this keeps the background pixels, the sprite pixels, which
of the 64 sprites each came from, and for every background tile a fingerprint
of its artwork. Recording per scanline means scrolling, status bars and
cartridge bank switching need no special handling.

It only copies: nothing here is read back by the emulation or saved in states,
so netplay, saves and achievements are unaffected. Off until the page asks."""
CAP = "RcadeStation: 3D view"
p = root / "ppu.c"
s = p.read_text()


def edit3d(old, new, count=1):
    global s
    if s.count(old) != count:
        sys.exit(f"3D view: patch point in {p.name} found {s.count(old)}x, expected {count}: {old[:70]!r}")
    s = s.replace(old, new)


edit3d("static void ResetRL(uint8 *target) {\n", f"""/* ---- {CAP} (cores/patches/fceumm.py) ---- */
#define R3D_COLS 34
static struct {{
	uint32 frame;                       /* counts finished frames */
	uint32 spr_hash[64][2];             /* artwork of each sprite: upper (or only) tile, lower tile */
	uint8  line[240][4];                /* palette bits, emphasis, background on, sprites on */
	uint32 cell[240][R3D_COLS][2];      /* background tiles: artwork, info (see R3D_CELL) */
	uint8  bg[240][256];                /* colour 0-63; 0x40 = see-through */
	uint8  sp[240][256];                /* colour 0-63; 0x40 = behind the background, 0x80 = none */
	uint8  sid[240][256];               /* sprite number of sp[] */
}} r3d;
static int r3d_on = 0;
static int r3d_row = 0;
static uint8 r3d_idx[64];               /* sprite number of each entry in SPRBUF */

__attribute__((used, visibility("default"))) void *rcade3d_ptr(void) {{ return &r3d; }}
__attribute__((used, visibility("default"))) void rcade3d_enable(int on) {{
	memset(&r3d, 0, sizeof(r3d));
	memset(r3d.sp, 0x80, sizeof(r3d.sp));
	r3d_on = on;
}}

/* fingerprint of a tile's 16 bytes: the same artwork has the same one in any bank */
static uint32 r3d_hash(const uint8 *t) {{
	uint32 w[4], h = 0x9E3779B9u;
	int i;
	memcpy(w, t, 16);
	for (i = 0; i < 4; i++) {{
		h = (h ^ w[i]) * 0x85EBCA6Bu;
		h ^= h >> 15;
	}}
	return h ? h : 1;
}}

/* All recording sits in functions of its own, never inlined: the drawing loops
 * stay as small and fast as before while the 3D view is off. */
#define R3D_FN static __attribute__((noinline)) void

/* info: nametable address | fine y << 12 | fine x << 15 | palette << 18 | one colour << 20 | which << 21 */
R3D_FN r3d_cell(const uint8 *t, int col, uint32 addr, int y, uint32 pal) {{
	uint32 *c, one = 0;
	if (col >= R3D_COLS) return;
	t -= y;
	if ((t[0] == 0 || t[0] == 0xFF) && (t[8] == 0 || t[8] == 0xFF) && !memcmp(t, t + 1, 7) && !memcmp(t + 8, t + 9, 7))
		one = 1 | (t[0] & 1) << 1 | (t[8] & 1) << 2;
	c = r3d.cell[r3d_row][col];
	c[0] = r3d_hash(t);
	c[1] = (addr & 0xFFF) | y << 12 | (uint32)XOffset << 15 | pal << 18 | one << 20;
}}

R3D_FN r3d_sprite(int slot, int no, const uint8 *t, uint32 vadr, int tall) {{
	r3d_idx[slot] = no;
	r3d.spr_hash[no][tall ? (vadr >> 4) & 1 : 0] = r3d_hash(t - (vadr & 7));
}}

static void ResetRL(uint8 *target) {{
	r3d_row = (int)((target - XBuf) >> 8);
	if (r3d_row < 0 || r3d_row > 239) r3d_row = 239;
	if (r3d_on) memset(r3d.cell[r3d_row], 0, sizeof(r3d.cell[0]));
""")
# sprites: remember which one each buffered entry is
edit3d("*(uint32*)&SPRBUF[ns << 2] = *(uint32*)&dst;\n",
       "*(uint32*)&SPRBUF[ns << 2] = *(uint32*)&dst;\n"
       "\t\t\t\t\tif (r3d_on) r3d_sprite(ns, 63 - n, C, vadr, Sprite16 != 0);\n", 2)
edit3d("static void RefreshSprites(void) {\n\tint n;\n\tSPRB *spr;\n\n\tspork = 0;\n\tif (!numsprites) return;\n",
       """/* which sprite each pixel of the next line belongs to */
R3D_FN r3d_sprites(int row) {
	int n, i;
	if (row >= 240) return;
	for (n = numsprites - 1; n >= 0; n--) {
		SPRB *b = (SPRB*)SPRBUF + n;
		uint8 j = b->ca[0] | b->ca[1];
		for (i = 0; i < 8 && b->x + i < 256; i++)
			if (j & ((b->atr & H_FLIP) ? 1 << i : 0x80 >> i)) r3d.sid[row][b->x + i] = r3d_idx[n];
	}
}

static void RefreshSprites(void) {
	int n;
	SPRB *spr;

	spork = 0;
	if (!numsprites) return;
	if (r3d_on) r3d_sprites(scanline + 1);
""")
# each finished line, before the sprites are drawn into it
edit3d("void MMC5_hb(int);\t\t/* Ugh ugh ugh. */\n",
       """R3D_FN r3d_line(const uint8 *target) {
	uint8 *l = r3d.line[scanline];
	uint8 grey = ((ScreenON || SpriteON) && (PPU[1] & 1)) ? 0x30 : 0x3F, e = PPU[1] >> 5;
	int x, show = SpriteON && spork && !(rendis & 1), from = (PPU[1] & 4) ? 0 : 8;
	l[0] = e == 7 ? 0xC0 : e ? 0x40 : 0x80;
	l[1] = e;
	l[2] = ScreenON ? 1 : 0;
	l[3] = SpriteON ? 1 : 0;
	for (x = 0; x < 256; x++) {
		r3d.bg[scanline][x] = target[x] & (grey | 0x40);
		r3d.sp[scanline][x] = (show && x >= from) ? sprlinebuf[x] & (grey | 0xC0) : 0x80;
	}
}

void MMC5_hb(int);\t\t/* Ugh ugh ugh. */
""")
edit3d("\tif (SpriteON)\n\t\tCopySprites(target);\n",
       "\tif (r3d_on && scanline < 240) r3d_line(target);\n\n\tif (SpriteON)\n\t\tCopySprites(target);\n")
edit3d("\t\t\tSetNESDeemph(maxref, 0);\n\t\t}\n\t}\n", "\t\t\tSetNESDeemph(maxref, 0);\n\t\t\tr3d.frame++;\n\t\t}\n\t}\n")
p.write_text(s)

p = root / "pputile.h"
s = p.read_text()
# C is the tile's row here, RefreshAddr still its place in the nametable
edit3d("""#ifdef PPUT_HOOK
	PPU_hook(vadr);
#endif
""", """if (r3d_on) r3d_cell(C, X1, RefreshAddr, vofs & 7, cc);

#ifdef PPUT_HOOK
	PPU_hook(vadr);
#endif
""")
p.write_text(s)

p = root / "drivers" / "libretro" / "libretro.c"
s = p.read_text()
edit3d("static uint32_t retro_palette[1024];\n",
       "static uint32_t retro_palette[1024];\n"
       f"/* {CAP}: the colours in use (XRGB), and whether the raw palette is (its colours start at 256) */\n"
       '__attribute__((used, visibility("default"))) void *rcade3d_palette(void) { return retro_palette; }\n'
       'static bool use_raw_palette;\n'
       '__attribute__((used, visibility("default"))) int rcade3d_raw(void) { return use_raw_palette; }\n')
p.write_text(s)
