#!/bin/bash
# Build Sound Test's player (frontend/public/soundtest/st.wasm) from libgme + st_gme.cpp.
# libgme is fetched at a pinned commit and built unmodified (LGPL-2.1+; YM2612 = MAME core, GPL-2.0+: ~13x faster than Nuked in wasm).
# Needs Emscripten on PATH (emcc/em++/emcmake) and cmake. Usage: soundtest/build.sh
set -euo pipefail
GME_REPO=https://github.com/libgme/game-music-emu.git
GME_COMMIT=579fc3b64ae20fe3c1adbd4561c44c9f222136b9
# VGM engine chips (vgm/): ymfm (BSD-3) and chip cores from Furnace's tree (each file keeps its
# own licence: MAME BSD-3, cam900's vgsound_emu zlib, GPL-2+ cores), all compatible with GPL-3.
YMFM_REPO=https://github.com/aaronsgiles/ymfm.git
YMFM_COMMIT=7c14828549bcfc0fde5347aa32518eb25386d68b
FUR_REPO=https://github.com/tildearrow/furnace.git
FUR_COMMIT=640c70db8f2b64b90b630b142c2ecc52aaa9f8ea
# MAME sound cores (each file BSD-3-Clause, Aaron Giles / R. Belmont / others): C352, K054539,
# MultiPCM (GEW), uPD7759, ES5503, YMF271. Fetched at a pinned commit, then vgm/mame/patch.py adds
# per-channel outputs for the scopes; vgm/mame/emu.h stands in for MAME's device framework.
MAME_REPO=https://github.com/mamedev/mame.git
MAME_COMMIT=a2b4e547abd9ac3ddc58fa78adcde8d08960f759
MAME_FILES="c352 k054539 multipcm gew upd7759 es5503 ymf271"
HERE=$(cd "$(dirname "$0")" && pwd)
WORK=${WORK:-$HERE/.build}
OUT=$HERE/../frontend/public/soundtest
mkdir -p "$WORK" "$OUT"
if [ ! -d "$WORK/gme/.git" ]; then git clone -q "$GME_REPO" "$WORK/gme"; fi
git -C "$WORK/gme" fetch -q origin "$GME_COMMIT" 2>/dev/null || true
git -C "$WORK/gme" checkout -q "$GME_COMMIT"
if [ ! -d "$WORK/ymfm/.git" ]; then git clone -q "$YMFM_REPO" "$WORK/ymfm"; fi
git -C "$WORK/ymfm" checkout -q "$YMFM_COMMIT"
if [ ! -d "$WORK/furnace/.git" ]; then
  git clone -q --filter=blob:none --no-checkout "$FUR_REPO" "$WORK/furnace"
  git -C "$WORK/furnace" sparse-checkout init --no-cone
  git -C "$WORK/furnace" sparse-checkout set '/src/engine/platform/sound/**' '/extern/vgsound_emu-modified/**' '/LICENSE'
fi
git -C "$WORK/furnace" fetch -q origin "$FUR_COMMIT" 2>/dev/null || true
git -C "$WORK/furnace" checkout -q "$FUR_COMMIT"
if [ ! -d "$WORK/mame/.git" ]; then
  git init -q "$WORK/mame"; git -C "$WORK/mame" remote add origin "$MAME_REPO"
  git -C "$WORK/mame" sparse-checkout set --no-cone '/src/devices/sound/*' '/docs/legal/*'
fi
if [ "$(git -C "$WORK/mame" rev-parse -q --verify HEAD 2>/dev/null)" != "$MAME_COMMIT" ]; then
  git -C "$WORK/mame" fetch -q --depth 1 --filter=blob:none origin "$MAME_COMMIT"
  git -C "$WORK/mame" checkout -q "$MAME_COMMIT"
fi
MW="$WORK/mame-st"; rm -rf "$MW"; mkdir -p "$MW"
for f in $MAME_FILES; do cp "$WORK/mame/src/devices/sound/$f.cpp" "$WORK/mame/src/devices/sound/$f.h" "$MW/"; done
python3 "$HERE/vgm/mame/patch.py" "$MW" >/dev/null
FS="$WORK/furnace/src/engine/platform/sound"
VE="$WORK/furnace/extern/vgsound_emu-modified/vgsound_emu/src"
VGM_SRC="$HERE/vgm/vgm.cpp $HERE/vgm/chips.cpp $WORK/ymfm/src/ymfm_opm.cpp $HERE/vgm/ymfm_inst_opn.cpp $HERE/vgm/ymfm_inst_opl.cpp \
  $WORK/ymfm/src/ymfm_adpcm.cpp $WORK/ymfm/src/ymfm_ssg.cpp $WORK/ymfm/src/ymfm_misc.cpp $WORK/ymfm/src/ymfm_pcm.cpp $FS/segapcm.cpp \
  $HERE/vgm/chips_pcm.cpp $FS/rf5c68.cpp $FS/oki/okim6258.cpp $FS/ymz280b.cpp $FS/ga20/iremga20.cpp \
  $VE/msm6295/msm6295.cpp $VE/core/vox/vox.cpp $VE/k053260/k053260.cpp \
  $HERE/vgm/chips_blip.cpp $FS/swan.c $VE/x1_010/x1_010.cpp \
  $HERE/vgm/chips_more.cpp $FS/c140_c219.c $FS/saa1099.cpp $FS/vsu.cpp \
  $HERE/vgm/chips_mame.cpp $(for f in $MAME_FILES; do printf '%s ' "$MW/$f.cpp"; done)"
# fstub/a/b: SAA1099 and VSU include "../../dispatch.h" (Furnace's engine, not fetched) and blip_buf.h
VGM_INC="-I$WORK/ymfm/src -I$FS -I$VE -I$HERE/vgm/fstub/a/b -I$MW -I$HERE/vgm/mame"
emcmake cmake -S "$WORK/gme" -B "$WORK/b" -DCMAKE_BUILD_TYPE=Release -DGME_BUILD_SHARED=OFF -DGME_BUILD_STATIC=ON \
  -DGME_ZLIB=OFF -DGME_BUILD_EXAMPLES=OFF -DGME_BUILD_TESTING=OFF -DGME_YM2612_EMU=MAME -DUSE_GME_GYM=OFF \
  -DCMAKE_CXX_FLAGS="-O3 -fno-exceptions" -DCMAKE_C_FLAGS="-O3" >/dev/null
cmake --build "$WORK/b" -j"$(nproc)" >/dev/null
LIB=$(find "$WORK/b" -name 'libgme.a' | head -1)
EXP='["_malloc","_free","_st_error","_st_open","_st_close","_st_multi","_st_track_count","_st_voice_count","_st_voice_name","_st_type","_st_info","_st_enable_solo","_st_start","_st_seek","_st_tell","_st_ended","_st_fade","_st_mute","_st_tempo","_st_echo","_st_stereo","_st_render"]'
em++ -O3 -fno-exceptions -std=c++20 -DNDEBUG -include "$HERE/vgm/quiet.h" -I"$WORK/gme/gme" -I"$WORK/b/gme" $VGM_INC "$HERE/st_gme.cpp" $VGM_SRC "$LIB" -o "$OUT/st.wasm" \
  -sSTANDALONE_WASM --no-entry -sEXPORTED_FUNCTIONS="$EXP" -sALLOW_MEMORY_GROWTH=1 -sINITIAL_MEMORY=8MB \
  -sFILESYSTEM=0 -sERROR_ON_UNDEFINED_SYMBOLS=0
cp "$WORK/gme/license.txt" "$OUT/LICENSE-libgme.txt"; cp "$WORK/gme/license.gpl2.txt" "$OUT/LICENSE-gpl2.txt"
echo "$GME_COMMIT" > "$OUT/libgme-commit.txt"
# every function must be linked in: the only import allowed is the memory-growth hook (so any
# st-core.js can load any st.wasm)
MISSING=$(node -e 'const m=new WebAssembly.Module(require("fs").readFileSync(process.argv[1]));console.log(WebAssembly.Module.imports(m).map(i=>i.name).filter(n=>n!=="emscripten_notify_memory_growth").join(" "))' "$OUT/st.wasm")
if [ -n "$MISSING" ]; then echo "error: unresolved symbols: $MISSING" >&2; exit 1; fi
ls -l "$OUT/st.wasm"
