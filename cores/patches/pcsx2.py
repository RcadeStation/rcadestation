#!/usr/bin/env python3
"""pcsx2 (libretro/parallel-ps2), the PlayStation 2 core (RcadeStation desktop app).

Streamed discs: the core's hybrid VFS opens plain paths with its own local file
implementation (and maps disc images), using the frontend's VFS only for
"scheme://" paths. The app streams a disc into a file of full size that fills in
as the game reads (engine/stream.rs), and only its VFS knows which parts are
there yet, so a local open read the parts not downloaded yet as zeros. Here a
file with the app's "<file>.rcade-parts" beside it (a disc still streaming) opens
through the frontend; every other file stays local, and a disc that has finished
downloading (the parts file gone) is local and mapped again from then on.

Usage: python3 pcsx2.py /path/to/parallel-ps2
"""
import sys
from pathlib import Path

root = Path(sys.argv[1])


def edit(rel, old, new):
    p = root / rel
    s = p.read_text(encoding="utf-8")
    if new in s:
        return
    if s.count(old) != 1:
        sys.exit(f"pcsx2.py: {rel}: expected one match for {old[:60]!r}, found {s.count(old)}")
    p.write_text(s.replace(old, new), encoding="utf-8")


edit("libretro/libretro-common/vfs/vfs_hybrid.c",
     """static struct retro_vfs_file_handle *hyb_open( const char *path, unsigned mode, unsigned hints ) {
	hyb_file_t *f;
	void *h = NULL;
	int be = 0;

	if ( !path )
		return NULL;
	if ( !hyb_is_uri( path )""",
     """/* (RcadeStation) a file the frontend is still streaming in: "<path>.rcade-parts" beside it */
static int hyb_streaming( const char *path ) {
	char parts[4096];
	if ( !path || hyb_is_uri( path ) || strlen( path ) + sizeof( ".rcade-parts" ) > sizeof( parts ) )
		return 0;
	strcpy( parts, path );
	strcat( parts, ".rcade-parts" );
	return retro_vfs_stat_impl( parts, NULL ) != 0;
}

static struct retro_vfs_file_handle *hyb_open( const char *path, unsigned mode, unsigned hints ) {
	hyb_file_t *f;
	void *h = NULL;
	int be = 0;

	if ( !path )
		return NULL;
	if ( hyb_front && hyb_front->open && hyb_streaming( path ) ) {
		h = hyb_front->open( path, mode, hints );
		if ( h )
			be = HYB_FRONT;
	}
	if ( !h && !hyb_is_uri( path )""")

# Part 2, the Windows build with clang-cl (the Microsoft SDK, as libretro's buildbot uses
# with MSVC): the monitorx/mwaitx and umonitor/umwait intrinsics need their CPU
# features enabled under clang ("requires target feature 'mwaitx'"), which MSVC doesn't
# check. clang takes the same code's inline-assembly path instead.
for intrin in ("_mm_monitorx((void*)addr, 0, 0);", "_mm_mwaitx(0, 2, ticks);",
               "_umonitor((void*)addr);", "_umwait(1, deadline);"):
    edit("libretro/libretro-common/rthreads/rthreads.c",
         f"#if defined(SCOND_HAVE_X86_INTRIN)\n   {intrin}",
         f"#if defined(SCOND_HAVE_X86_INTRIN) && !defined(__clang__) /* (RcadeStation) */\n   {intrin}")

# The CRC-32 (PCLMUL) and deflate-hash (SSE4.2 crc32) paths are chosen at run time from
# the CPU's features; under MSVC they need nothing more, but clang-cl wants each
# function marked with the feature it uses, as the code already does for clang/GCC.
C = "libretro/libretro-common/encodings/"
edit(C + "encoding_crc32.c",
     "#if defined(_MSC_VER)\n#include <wmmintrin.h>\n#define CRC32_TARGET_PCLMUL\n",
     "#if defined(_MSC_VER) && !defined(__clang__) /* (RcadeStation) */\n#include <wmmintrin.h>\n#define CRC32_TARGET_PCLMUL\n")
edit(C + "encoding_deflate.c",
     "#if defined(_MSC_VER)\n#include <nmmintrin.h>\nstatic uint32_t rd_hash_crc",
     "#if defined(_MSC_VER) && !defined(__clang__) /* (RcadeStation) */\n#include <nmmintrin.h>\nstatic uint32_t rd_hash_crc")

# rpng.c calls libretro-common's colour management (image_cms), whose source this tree
# doesn't carry. Linux links anyway (the PNG paths that use it are dropped as unused);
# Windows refuses. A stand-in that applies no transform, which image_cms_new returning
# NULL means to rpng (it decodes the PNG's pixels as they are).
stub = root / "libretro/rcade_image_cms_stub.c"
if not (root / "libretro/libretro-common/formats/image/image_cms.c").exists():
    stub.write_text("""/* (RcadeStation) see cores/patches/pcsx2.py */
#include <formats/image_cms.h>
void image_cms_space_srgb(struct image_cms_space *s) { (void)s; }
void image_cms_space_set_gamma(struct image_cms_space *s, double e) { (void)s; (void)e; }
bool image_cms_space_set_primaries(struct image_cms_space *s, const double xy[8]) { (void)s; (void)xy; return false; }
bool image_cms_space_set_endpoints(struct image_cms_space *s, const double xyz[9]) { (void)s; (void)xyz; return false; }
bool image_cms_space_from_icc(struct image_cms_space *s, const uint8_t *icc, size_t len) { (void)s; (void)icc; (void)len; return false; }
bool image_cms_icc_is_gray(const uint8_t *icc, size_t len) { (void)icc; (void)len; return false; }
image_cms_t *image_cms_new(const struct image_cms_space *s, unsigned flags) { (void)s; (void)flags; return NULL; }
void image_cms_free(image_cms_t *cms) { (void)cms; }
void image_cms_row(const image_cms_t *c, uint32_t *px, size_t n, bool rgba) { (void)c; (void)px; (void)n; (void)rgba; }
void image_cms_row_bytes(const image_cms_t *c, uint8_t *px, size_t n, bool rgba) { (void)c; (void)px; (void)n; (void)rgba; }
void image_cms_row_rgba8(const image_cms_t *c, uint32_t *dst, const uint8_t *src, size_t n) { (void)c; (void)dst; (void)src; (void)n; }
void image_cms_row_2101010(const image_cms_t *c, uint32_t *px, size_t n) { (void)c; (void)px; (void)n; }
""", encoding="utf-8")
    edit("libretro/CMakeLists.txt",
         "   ${CMAKE_SOURCE_DIR}/libretro/libretro-common/formats/png/rpng.c\n",
         "   ${CMAKE_SOURCE_DIR}/libretro/libretro-common/formats/png/rpng.c\n   ${CMAKE_SOURCE_DIR}/libretro/rcade_image_cms_stub.c\n")

# Memory card writes reach the disk at once (the app syncs the card file to the server
# while the game runs, and the C library would otherwise hold the last save in its buffer).
M = "pcsx2/MemoryCardFile.c"
edit(M, "	return filestream_write(c->file, dst, size) == (int64_t)size;\n}",
        "	{ /* (RcadeStation) flushed: see cores/patches/pcsx2.py */\n		bool ok = filestream_write(c->file, dst, size) == (int64_t)size;\n		filestream_flush(c->file);\n		return ok;\n	}\n}")
edit(M, "	return filestream_write(c->file, c->data + adr, MC2_ERASE_SIZE) == (int64_t)MC2_ERASE_SIZE;\n}",
        "	{ /* (RcadeStation) flushed */\n		bool ok = filestream_write(c->file, c->data + adr, MC2_ERASE_SIZE) == (int64_t)MC2_ERASE_SIZE;\n		filestream_flush(c->file);\n		return ok;\n	}\n}")

# Part 3, lockstep online play (2026-12-23). retro_run waits for the EE thread's vsync, but
# gives up when the EE made no progress for a second (mtgs_wait_or_wedge: a wedged EE must not
# hang the frontend) and finishes that frame in a later retro_run. A disc the app is still
# streaming in blocks the EE in a read for as long as the download takes, so on the machine
# streaming, retro_run counted frames the EE had not run, and the two players' frames slid
# apart (a drift, repaired, then again at the next slow read). A read through the frontend in
# progress is not a wedge: the wait goes on while one is.
V = "libretro/libretro-common/vfs/vfs_hybrid.c"
edit(V, """static int64_t hyb_read( struct retro_vfs_file_handle *fh, void *s, uint64_t len ) {
	hyb_file_t *f = (hyb_file_t *)fh;
	if ( !f )
		return -1;
	if ( f->be == HYB_LOCAL )
		return retro_vfs_file_read_impl( (libretro_vfs_implementation_file *)f->h, s, len );
	return hyb_front->read( (struct retro_vfs_file_handle *)f->h, s, len );
}""", """/* (RcadeStation) reads through the frontend in progress: see cores/patches/pcsx2.py part 3 */
volatile int rcade_front_reading = 0;

static int64_t hyb_read( struct retro_vfs_file_handle *fh, void *s, uint64_t len ) {
	hyb_file_t *f = (hyb_file_t *)fh;
	int64_t r;
	if ( !f )
		return -1;
	if ( f->be == HYB_LOCAL )
		return retro_vfs_file_read_impl( (libretro_vfs_implementation_file *)f->h, s, len );
	rcade_front_reading++;
	r = hyb_front->read( (struct retro_vfs_file_handle *)f->h, s, len );
	rcade_front_reading--;
	return r;
}""")
edit("pcsx2/MTGS.c", """static int mtgs_wait_or_wedge(void)
{""", """extern volatile int rcade_front_reading; /* (RcadeStation) vfs_hybrid.c */
static int mtgs_wait_or_wedge(void)
{""")
edit("pcsx2/MTGS.c", """		now = *(volatile const u32*)&cpuRegs.cycle;
		if (now == seen)
			return 0;""", """		now = *(volatile const u32*)&cpuRegs.cycle;
		if (now == seen && !rcade_front_reading) /* (RcadeStation) a streaming read is no wedge */
			return 0;""")

# LAN Play (PS2 network adapter games' LAN modes: Gran Turismo 4, Star Wars Battlefront,
# Twisted Metal: Black Online...): when the app has a LAN Play link for the game
# (RCADE_PS2_LAN), the network adapter is on and its frames go to the app instead of the
# sockets backend, which would NAT every PS2 onto this PC's own network and never let one see
# another's broadcasts. The adapter itself is pcsx2/net_rcade.c, copied in beside the others.
import shutil
shutil.copy(Path(__file__).with_name("pcsx2") / "net_rcade.c", root / "pcsx2/DEV9/net_rcade.c")
edit("pcsx2/CMakeLists.txt", "		DEV9/sockets.c\n", "		DEV9/sockets.c\n		DEV9/net_rcade.c\n")
edit("Makefile.common", "	$(LRPS2_DIR)/DEV9/sockets.c \\\n", "	$(LRPS2_DIR)/DEV9/sockets.c \\\n	$(LRPS2_DIR)/DEV9/net_rcade.c \\\n")
edit("pcsx2/DEV9/net.h", "netif* net_sockets_new(void);", "netif* net_sockets_new(void);\nnetif* net_rcade_new(const char* spec);   /* (RcadeStation LAN Play) */")
edit("pcsx2/DEV9/net.c", """static netif* GetNetAdapter(void)
{
	switch (EmuConfig.DEV9.EthApi)""", """static netif* GetNetAdapter(void)
{
	const char* rcade_lan = getenv("RCADE_PS2_LAN");
	if (rcade_lan && *rcade_lan)
		return net_rcade_new(rcade_lan);
	switch (EmuConfig.DEV9.EthApi)""")
edit("pcsx2/DEV9/net.c", "#include <stddef.h>\n#include <string.h>\n", "#include <stddef.h>\n#include <stdlib.h>\n#include <string.h>\n")
edit("libretro/main.c", """		setting_dev9_eth = !strcmp(var.value, "enabled");
""", """		setting_dev9_eth = !strcmp(var.value, "enabled") ||
			(getenv("RCADE_PS2_LAN") && *getenv("RCADE_PS2_LAN"));   /* (RcadeStation LAN Play) */
""")
