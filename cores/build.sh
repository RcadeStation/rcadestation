#!/bin/bash
# Build one RcadeStation-patched core, both variants EmulatorJS may load:
#   build.sh <core>              the newest source (or the REV pin below)
#   COMMIT=<sha> build.sh <core> that source commit (the core updater, tools/coreupdate)
#   build.sh --upstream <core>   print upstream's newest commit (ignores REV pins), and exit
#   output: /work/out/<core>-wasm.data, /work/out/<core>-legacy-wasm.data,
#           /work/out/reports/<core>.json   (drop-ins for EmulatorJS data/cores)
set -euo pipefail
MODE=build
[ "${1:-}" = --upstream ] && MODE=upstream && shift
CORE="$1"
RA_COMMIT=31ccb892522a7b0e914dc71731f0834c6495a218   # EmulatorJS/RetroArch behind EJS 4.2.3

# core -> repo, makefile, makefile dir   (same as EmulatorJS/build cores.json)
declare -A REPO=( [fceumm]=https://github.com/EmulatorJS/libretro-fceumm [snes9x]=https://github.com/EmulatorJS/snes9x [genesis_plus_gx]=https://github.com/EmulatorJS/Genesis-Plus-GX [fbneo]=https://github.com/EmulatorJS/FBNeo [mednafen_pce]=https://github.com/EmulatorJS/beetle-pce-libretro [gambatte]=https://github.com/EmulatorJS/gambatte-libretro [mgba]=https://github.com/EmulatorJS/mgba [pcsx_rearmed]=https://github.com/EmulatorJS/pcsx_rearmed [stella2014]=https://github.com/EmulatorJS/stella2014-libretro [prosystem]=https://github.com/EmulatorJS/prosystem-libretro [a5200]=https://github.com/EmulatorJS/a5200 [gearcoleco]=https://github.com/EmulatorJS/Gearcoleco [handy]=https://github.com/EmulatorJS/libretro-handy [mednafen_ngp]=https://github.com/EmulatorJS/beetle-ngp-libretro [mednafen_wswan]=https://github.com/EmulatorJS/beetle-wswan-libretro [beetle_vb]=https://github.com/EmulatorJS/beetle-vb-libretro [picodrive]=https://github.com/EmulatorJS/picodrive [mupen64plus_next]=https://github.com/EmulatorJS/mupen64plus-libretro-nx [mednafen_pcfx]=https://github.com/EmulatorJS/beetle-pcfx-libretro [yabause]=https://github.com/EmulatorJS/yabause [opera]=https://github.com/EmulatorJS/opera-libretro [virtualjaguar]=https://github.com/libretro/virtualjaguar-libretro [vice_x64sc]=https://github.com/EmulatorJS/vice-libretro [vice_x64]=https://github.com/EmulatorJS/vice-libretro [puae]=https://github.com/EmulatorJS/libretro-uae [desmume]=https://github.com/EmulatorJS/desmume [cap32]=https://github.com/EmulatorJS/libretro-cap32 [vice_xvic]=https://github.com/EmulatorJS/vice-libretro [vice_xplus4]=https://github.com/EmulatorJS/vice-libretro )
declare -A MK=( [fceumm]="Makefile.libretro" [snes9x]="Makefile" [genesis_plus_gx]="Makefile.libretro" [fbneo]="Makefile" [mednafen_pce]="Makefile" [gambatte]="Makefile.libretro" [mgba]="Makefile.libretro" [pcsx_rearmed]="Makefile.libretro" [stella2014]="Makefile" [prosystem]="Makefile" [a5200]="Makefile" [gearcoleco]="Makefile" [handy]="Makefile" [mednafen_ngp]="Makefile" [mednafen_wswan]="Makefile" [beetle_vb]="Makefile" [picodrive]="Makefile.libretro" [mupen64plus_next]="Makefile" [mednafen_pcfx]="Makefile" [yabause]="Makefile" [opera]="Makefile" [virtualjaguar]="Makefile" [vice_x64sc]="Makefile" [vice_x64]="Makefile" [puae]="Makefile" [desmume]="Makefile.libretro" [cap32]="Makefile" [vice_xvic]="Makefile" [vice_xplus4]="Makefile" )
# extra compiler flags some cores need (emcc reads EMCC_CFLAGS on every call)
declare -A CFL=(  [pcsx_rearmed]="-sUSE_ZLIB=1" [mednafen_pcfx]="-msimd128" )   # mednafen_pcfx: the sound filter in SIMD (patches/mednafen_pcfx.py)
# extra make arguments, if a core needs any
# puae: archive the objects (emar) like the other cores; its emscripten rule links
# a .bc with emcc, which current Emscripten turns into a whole program. And its
# emscripten CFLAGS add -I$(ZLIB_DIR), set only for the PS3: empty, it swallowed the
# -O3 after it (the core was built unoptimised, 4.2 instead of 2.7 ms a frame).
declare -A MKA=( [vice_x64sc]="EMUTYPE=x64sc" [vice_x64]="EMUTYPE=x64" [puae]="STATIC_LINKING_LINK=1 ZLIB_DIR=." [vice_xvic]="EMUTYPE=xvic" [vice_xplus4]="EMUTYPE=xplus4" )
# Cores whose RetroArch is built with lean asyncify (apply_patch.py, RCADE_LEAN_ASYNC): the
# core's own code is not instrumented at all; the core updater's boot test checks each one
# (boots, exact for rollback, not slower) before it is installed. Main-thread time per frame
# in Chrome, before -> after (2026-12-15): PlayStation 8.0 -> 5.8 ms (Crash Bandicoot), Jaguar
# 12.0 -> 8.4 ms (Tempest 2000), 32X 6.5 -> 4.5 ms (Doom), Saturn see patches/yabause.py.
# On the test server (boot tests, ms/frame installed -> lean): 3DO 4.3 -> 2.9, arcade 3.7 -> 2.7,
# PC Engine 3.6 -> 2.4, PC-FX 10.0 -> 7.1, GBA 1.2 -> 1.0, Mega Drive 1.9 -> 1.6, Virtual Boy
# 2.2 -> 1.7, WonderSwan Color 1.0 -> 0.7; every handheld and 8-bit core a little faster.
# A core may only be lean if its own code never sleeps (retro_sleep is emscripten_sleep on
# Emscripten): see patches/puae.py. vice_x64, vice_x64sc, puae, desmume replace stock
# EmulatorJS cores and are HELD by the updater (backend/app/coreupdate.py), so they go in by
# hand. The C64 runs on vice_x64 (VICE's fast C64, not cycle-exact): in the browser it takes
# 5-8x less time a frame than x64sc, whose per-cycle pointer calls wasm handles badly.
# mupen64plus_next: its browser build no longer runs the console in a libco fiber (an
# Emscripten fiber needs the full instrumentation): see patches/mupen64plus_next.py, part 3.
# snes9x: no measurable gain.
declare -A LEAN=( [mupen64plus_next]=1 [yabause]=1 [pcsx_rearmed]=1 [virtualjaguar]=1 [picodrive]=1 [opera]=1 [genesis_plus_gx]=1 [fbneo]=1 [mednafen_pcfx]=1 [mednafen_pce]=1 [mgba]=1 [beetle_vb]=1 [mednafen_wswan]=1 [handy]=1 [gambatte]=1 [mednafen_ngp]=1 [stella2014]=1 [prosystem]=1 [a5200]=1 [gearcoleco]=1 [vice_x64sc]=1 [vice_x64]=1 [puae]=1 [desmume]=1 [cap32]=1 [vice_xvic]=1 [vice_xplus4]=1 )
# pinned source commits for hand builds (default: the repo's newest), for cores whose patches were
# written against a known base. The core updater still tries newer commits (COMMIT=), and a patch
# that no longer fits stops the build, so the installed core stays.
# vice_x64(sc), puae, desmume: the commits of the stock EmulatorJS builds they replace (2025-06-14), so
# only the build changes (lean asyncify), not the emulation or its save states
declare -A REV=( [mupen64plus_next]=4a3925d2861f17719586dffb178c1dd5339d3a68 [vice_x64sc]=f27798806c60f024ce25dc9b8478f12b4d1aa0b6 [vice_x64]=f27798806c60f024ce25dc9b8478f12b4d1aa0b6 [puae]=3eece7a5447fde5ddf12be11bb5cb421d8fd8f97 [desmume]=c6317a446c3146ee30efe55a5c0763975a100ce7 [vice_xvic]=f27798806c60f024ce25dc9b8478f12b4d1aa0b6 [vice_xplus4]=f27798806c60f024ce25dc9b8478f12b4d1aa0b6 )
declare -A DIR=( [fceumm]="." [snes9x]="libretro" [genesis_plus_gx]="." [fbneo]="src/burner/libretro" [mednafen_pce]="." [gambatte]="." [mgba]="." [pcsx_rearmed]="." [stella2014]="." [prosystem]="." [a5200]="." [gearcoleco]="platforms/libretro" [handy]="." [mednafen_ngp]="." [mednafen_wswan]="." [beetle_vb]="." [picodrive]="." [mupen64plus_next]="." [mednafen_pcfx]="." [yabause]="yabause/src/libretro" [opera]="." [virtualjaguar]="." [vice_x64sc]="." [vice_x64]="." [puae]="." [desmume]="desmume/src/frontend/libretro" [cap32]="." [vice_xvic]="." [vice_xplus4]="." )

if [ -z "${REPO[$CORE]:-}" ]; then echo "unknown core: $CORE" >&2; exit 2; fi
if [ $MODE = upstream ]; then
  git ls-remote "${REPO[$CORE]}" HEAD | cut -f1
  exit 0
fi
WANT="${COMMIT:-${REV[$CORE]:-}}"

cd /work
if [ ! -d RetroArch ]; then
  git init -q RetroArch && git -C RetroArch remote add origin https://github.com/EmulatorJS/RetroArch.git
  git -C RetroArch fetch -q --depth 1 origin "$RA_COMMIT" && git -C RetroArch checkout -q FETCH_HEAD
fi
git -C RetroArch checkout -q -- . && python3 /tools/apply_patch.py RetroArch
[ -d "src/$CORE" ] || git clone -q --depth 1 --recursive "${REPO[$CORE]}" "src/$CORE"
git config --global --add safe.directory '*'
if [ -n "$WANT" ] && [ "$(git -C "src/$CORE" rev-parse HEAD)" != "$WANT" ]; then
  git -C "src/$CORE" fetch -q --depth 1 origin "$WANT" && git -C "src/$CORE" checkout -q -f "$WANT"
  git -C "src/$CORE" submodule update -q --init --recursive --depth 1 || true
fi
SOURCE=$(git -C "src/$CORE" rev-parse HEAD)
# fingerprint of RcadeStation's own changes (the updater rebuilds when they change too)
PATCH=$(sh /tools/fingerprint.sh /tools "$CORE")
# core-specific additions (cores/patches/<core>.py), applied to a clean checkout
git -C "src/$CORE" checkout -q -- .
[ -f "/tools/patches/$CORE.py" ] && python3 "/tools/patches/$CORE.py" "src/$CORE"

START=$(date -u -Is)
mkdir -p /work/out/reports /work/EmulatorJS/data/cores
for VARIANT in normal legacy; do
  echo "=== $CORE ($VARIANT)"
  EXTRA=(); FLAGS=(--clean)
  [ $VARIANT = legacy ] && EXTRA=(EMULATORJS_LEGACY=1) && FLAGS+=(--legacy)

  cd "/work/src/$CORE/${DIR[$CORE]}"
  rm -f *.bc
  emmake make -f "${MK[$CORE]}" clean >/dev/null || true
  EMCC_CFLAGS="${CFL[$CORE]:-}" emmake make -j"$(nproc)" -f "${MK[$CORE]}" platform=emscripten ${MKA[$CORE]:-} "${EXTRA[@]}"
  BC=( *.bc )

  cd /work/RetroArch/emulatorjs
  rm -f *.bc /work/EmulatorJS/data/cores/* && cp "/work/src/$CORE/${DIR[$CORE]}/${BC[0]}" .
  RCADE_LEAN_ASYNC="${LEAN[$CORE]:-0}" emmake ./build-emulatorjs.sh "${FLAGS[@]}"
  rm -f *.bc

  # same extras EmulatorJS packs: core info, the core's licence, build info
  mkdir -p /work/pack && cd /work/pack && rm -f ./*
  cp /tools/meta/$CORE.json core.json
  # the core's license file; some cores.json entries leave it blank, so look for the usual names
  LIC="$(jq -r '.license // ""' core.json)"
  if [ -z "$LIC" ] || [ ! -f "/work/src/$CORE/$LIC" ]; then
    LIC="$(cd "/work/src/$CORE" && ls -1 COPYING* LICENSE* License* license* docs/License* 2>/dev/null | head -n 1 || true)"
  fi
  if [ -n "$LIC" ]; then cp "/work/src/$CORE/$LIC" license.txt; else echo "See the upstream repository: ${REPO[$CORE]}" > license.txt; fi
  printf '{\n    "minimumEJSVersion": "4.2.2",\n    "version": "2.0.2-rcade.1"\n}\n' > build.json
  SRC=$(ls /work/EmulatorJS/data/cores/*.data)
  OUT=/work/out/$(basename "$SRC")
  rm -f "$OUT" && cp "$SRC" "$OUT"
  7z a "$OUT" core.json license.txt build.json >/dev/null && echo "packed $OUT"
done

# a new buildStart makes browsers drop their cached copy of the stock core
printf '{ "core": "%s", "buildStart": "%s", "buildEnd": "%s", "options": {}, "rcade": true, "source": "%s", "patch": "%s" }\n' \
  "$CORE" "$START" "$(date -u -Is)" "$SOURCE" "$PATCH" > /work/out/reports/$CORE.json
# keep the options EmulatorJS reads from the report (defaultWebGL2 for 3D cores)
jq -c --argjson o "$(jq -c ".options // {}" /tools/meta/$CORE.json)" ".options = \$o" /work/out/reports/$CORE.json > /tmp/r.json && mv /tmp/r.json /work/out/reports/$CORE.json
# cores that can join two machines with a link cable say so (backend/app/cores.py link_system)
if grep -qs 'RCADE_LINK' "/tools/patches/$CORE.py"; then
  jq -c '.link = true' /work/out/reports/$CORE.json > /tmp/r.json && mv /tmp/r.json /work/out/reports/$CORE.json
fi
echo "report /work/out/reports/$CORE.json"
