#!/bin/bash
# Build the PSP core (PPSSPP, threads only) with RcadeStation's fixes
# (patches/ppsspp.py: audio dropouts, saving) on the same RetroArch as the
# other cores. No rollback netplay for the PSP, so there is one variant.
#   docker run --rm -v $PWD/work:/work --entrypoint bash rcade-corebuild /tools/build_ppsspp.sh
#   output: /work/out/ppsspp-thread-wasm.data, /work/out/reports/ppsspp.json
#   COMMIT=<sha> ...build_ppsspp.sh     another source commit (the core updater, tools/coreupdate)
#   ...build_ppsspp.sh --upstream       print upstream's newest commit, and exit
# The first build compiles FFmpeg and all of PPSSPP (about an hour); later
# ones rebuild only what changed.
set -euo pipefail
RA_COMMIT=31ccb892522a7b0e914dc71731f0834c6495a218      # EmulatorJS/RetroArch behind EJS 4.2.3
PPSSPP_COMMIT=fa917ebd212e083912d742c830eecb242b6a98ae  # EmulatorJS/ppsspp (hand builds)
P=/work/src/ppsspp
if [ "${1:-}" = --upstream ]; then git ls-remote https://github.com/EmulatorJS/ppsspp.git HEAD | cut -f1; exit 0; fi
WANT="${COMMIT:-$PPSSPP_COMMIT}"
git config --global --add safe.directory '*'

cd /work
if [ ! -d RetroArch ]; then
  git init -q RetroArch && git -C RetroArch remote add origin https://github.com/EmulatorJS/RetroArch.git
  git -C RetroArch fetch -q --depth 1 origin "$RA_COMMIT" && git -C RetroArch checkout -q FETCH_HEAD
fi
git -C RetroArch checkout -q -- . && python3 /tools/apply_patch.py RetroArch

if [ ! -d "$P" ]; then
  git init -q "$P" && git -C "$P" remote add origin https://github.com/EmulatorJS/ppsspp.git
  git -C "$P" fetch -q --depth 1 origin "$WANT" && git -C "$P" checkout -q FETCH_HEAD
fi
if [ "$(git -C "$P" rev-parse HEAD)" != "$WANT" ]; then
  # another commit: switch over (the build below only recompiles what changed)
  git -C "$P" fetch -q --depth 1 origin "$WANT" && git -C "$P" checkout -q -f FETCH_HEAD
  git -C "$P" submodule update -q --init --recursive --depth 1
fi
SOURCE=$(git -C "$P" rev-parse HEAD)
PATCH=$(sh /tools/fingerprint.sh /tools ppsspp)   # same hash the core updater computes
git -C "$P" checkout -q -- Core libretro Common
python3 /tools/patches/ppsspp.py "$P"

START=$(date -u -Is)
cd "$P"
if [ ! -f libretro/emscripten/build/ppsspp_libretro_emscripten.bc ]; then
  bash libretro/emscripten/build_emscripten.sh     # submodules, FFmpeg, then the core
else
  (cd libretro && emmake make platform=emscripten -j"$(nproc)" && cp ./*.bc emscripten/build/)
fi

cd /work/RetroArch
mkdir -p ffmpeg && cp -r "$P/libretro/emscripten/build/." ffmpeg/
cd emulatorjs && rm -f ./*.bc && cp "$P"/libretro/emscripten/build/*.bc .
mkdir -p /work/EmulatorJS/data/cores && rm -f /work/EmulatorJS/data/cores/*
emmake ./build-emulatorjs.sh --clean --threads
rm -f ./*.bc

mkdir -p /work/pack /work/out/reports && cd /work/pack && rm -f ./*
cp /tools/meta/ppsspp.json core.json
cp "$P/LICENSE.TXT" license.txt
printf '{\n    "minimumEJSVersion": "4.2.2",\n    "version": "2.0.2-rcade.1"\n}\n' > build.json
OUT=/work/out/ppsspp-thread-wasm.data
rm -f "$OUT" && cp /work/EmulatorJS/data/cores/ppsspp-thread-wasm.data "$OUT"
# EmulatorJS takes the archive's last *.js as the core: drop helper scripts a
# build with other options (AudioWorklet, Wasm workers) may have left behind
7z d "$OUT" ppsspp_libretro.aw.js ppsspp_libretro.ww.js >/dev/null || true
7z a "$OUT" core.json license.txt build.json >/dev/null
7z l "$OUT" | grep -q ' ppsspp_libretro.js$'
# no "rcade" key: the PSP core is not a rollback core
printf '{ "core": "ppsspp", "buildStart": "%s", "buildEnd": "%s", "options": { "defaultWebGL2": true, "requireThreads": true }, "fixes": "rcade", "source": "%s", "patch": "%s" }\n' \
  "$START" "$(date -u -Is)" "$SOURCE" "$PATCH" > /work/out/reports/ppsspp.json
echo "BUILT $OUT"
