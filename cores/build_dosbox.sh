#!/bin/bash
# Build the DOS core (DOSBox Pure, threads only) on the same RetroArch as the
# other cores. One variant: EmulatorJS only ships DOSBox Pure with threads.
#   docker run --rm -v $PWD/work:/work --entrypoint bash rcade-corebuild /tools/build_dosbox.sh
#   DEBUG=1 adds Emscripten assertions and function names, for crash reports.
#   output: /work/out/dosbox_pure-thread-wasm.data, /work/out/reports/dosbox_pure.json
set -euo pipefail
RA_COMMIT=31ccb892522a7b0e914dc71731f0834c6495a218   # EmulatorJS/RetroArch behind EJS 4.2.3
DOSBOX_COMMIT=ef363f86d                                # EmulatorJS/dosbox-pure (January 2026)
P=/work/src/dosbox_pure
git config --global --add safe.directory '*'

cd /work
if [ ! -d RetroArch ]; then
  git init -q RetroArch && git -C RetroArch remote add origin https://github.com/EmulatorJS/RetroArch.git
  git -C RetroArch fetch -q --depth 1 origin "$RA_COMMIT" && git -C RetroArch checkout -q FETCH_HEAD
fi
git -C RetroArch checkout -q -- . && python3 /tools/apply_patch.py RetroArch

[ -d "$P" ] || git clone -q https://github.com/EmulatorJS/dosbox-pure.git "$P"
git -C "$P" checkout -q -f "$DOSBOX_COMMIT"
[ -f /tools/patches/dosbox_pure.py ] && python3 /tools/patches/dosbox_pure.py "$P"

START=$(date -u -Is)
cd "$P"
emmake make -j"$(nproc)" platform=emscripten

cd /work/RetroArch/emulatorjs
rm -f ./*.bc && cp "$P"/dosbox_pure_libretro_emscripten.bc .
mkdir -p /work/EmulatorJS/data/cores && rm -f /work/EmulatorJS/data/cores/*
# DOSBox runs DOS on a thread of its own: give threads a real stack (Emscripten's default is 64 KB)
LINK="-sDEFAULT_PTHREAD_STACK_SIZE=${THREAD_STACK:-4194304}"
[ "${DEBUG:-0}" = 1 ] && LINK="$LINK -sASSERTIONS=1 --profiling-funcs"
EMCC_CFLAGS="$LINK" emmake ./build-emulatorjs.sh --clean --threads
rm -f ./*.bc

mkdir -p /work/pack /work/out/reports && cd /work/pack && rm -f ./*
cp /tools/meta/dosbox_pure.json core.json
cp "$P/LICENSE" license.txt
printf '{\n    "minimumEJSVersion": "4.2.2",\n    "version": "2.0.2-rcade.1"\n}\n' > build.json
OUT=/work/out/dosbox_pure-thread-wasm.data
rm -f "$OUT" && cp /work/EmulatorJS/data/cores/dosbox_pure-thread-wasm.data "$OUT"
7z d "$OUT" dosbox_pure_libretro.aw.js dosbox_pure_libretro.ww.js >/dev/null || true
7z a "$OUT" core.json license.txt build.json >/dev/null
7z l "$OUT" | grep -q ' dosbox_pure_libretro.js$'
printf '{ "core": "dosbox_pure", "buildStart": "%s", "buildEnd": "%s", "options": { "requireThreads": true, "supportsMouse": true, "useKeyboard": true }, "fixes": "rcade" }\n' \
  "$START" "$(date -u -Is)" > /work/out/reports/dosbox_pure.json
echo "BUILT $OUT"
