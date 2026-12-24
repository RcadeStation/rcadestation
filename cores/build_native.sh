#!/bin/bash
# Build one RcadeStation-patched core natively, for the desktop app's engine:
#   build_native.sh <core> <linux|windows> [commit]
# Same source and patches as the browser build (build.sh): the commit is the one the
# server's installed build came from (data/cores/reports/<core>.json "source"), so saves and
# save states are the same in both. Output: $OUT/<linux|windows>/<core>_libretro.{so,dll}
set -euo pipefail
CORE="$1"; PLAT="$2"; COMMIT="${3:-}"
HERE="$(cd "$(dirname "$0")" && pwd)"
WORK="${WORK:-$HOME/.cache/rcade-build/native-src}"
OUT="${OUT:-$HOME/.cache/rcade-build/native-out}"
SHIM="${SHIM:-$HOME/.cache/rcade-build/native-shim}"
MINGW_DEPS="${MINGW_DEPS:-$HOME/.cache/rcade-build/mingw-deps}"

# Desktop-only cores (systems too heavy for the browser, so not in build.sh), built with CMake:
# repo, pinned commit, CMake options.
#   flycast (Dreamcast): OpenGL only (the engine gives cores an OpenGL context, engine/hw.rs)
#   dolphin (GameCube, Wii): libretro's fork; OpenGL only; its own copies of every library it
#     can bundle (USE_SYSTEM_LIBS=OFF; minizip-ng looks for zlib-ng by itself, so that too),
#     no Bluetooth (real Wii Remotes: libbluetooth isn't on every distribution). Its Sys data
#     folder goes beside it as dolphin_libretro.assets.zip (dolphin-emu/Sys in the system folder)
#   melondsds (DS, for LAN Play: local wireless through the engine's netpacket relay): fetches its
#     own libraries at configure time
#   pcsx2 (PS2): libretro's parallel-ps2, OpenGL only; data files (GameIndex.yaml) as
#     pcsx2_libretro.assets.zip (pcsx2/resources in the system folder)
declare -A NREPO=( [flycast]="https://github.com/flyinghead/flycast"
                   [dolphin]="https://github.com/libretro/dolphin"
                   [pcsx2]="https://github.com/libretro/parallel-ps2"
                   [ppsspp]="https://github.com/EmulatorJS/ppsspp"
                   [melondsds]="https://github.com/JesseTG/melonds-ds" )
declare -A NREV=( [flycast]="ec8e7148994762bc5f6778add4f460558a19c96a"
                  [dolphin]="e322f66d9cca0396cdfa540878f6bac3beb0d1c5"
                  [pcsx2]="b488ac00725b485a3d96cbbd9ef81c3e7dbf4cf6"
                  [ppsspp]="fa917ebd212e083912d742c830eecb242b6a98ae"
                  [melondsds]="f394adbacb5722ee97c1b37c8064da9a25818310" )
declare -A NCMAKE=( [flycast]="-DLIBRETRO=ON -DUSE_VULKAN=OFF -DUSE_DX9=OFF -DUSE_DX11=OFF -DUSE_HOST_LIBZIP=OFF -DUSE_OPENMP=OFF -DUSE_LUA=OFF -DUSE_BREAKPAD=OFF"
                    [dolphin]="-DLIBRETRO=ON -DUSE_SYSTEM_LIBS=OFF -DCMAKE_DISABLE_FIND_PACKAGE_ZLIBNG=ON -DENABLE_BLUEZ=OFF -DENABLE_VULKAN=OFF"
                    [pcsx2]="-DUSE_VULKAN=OFF"
                    [ppsspp]="-DLIBRETRO=ON -DVULKAN=OFF -DUSE_DISCORD=OFF -DUSE_MINIUPNPC=OFF -DUNITTEST=OFF -DHEADLESS=OFF"
                    [melondsds]="-DBUILD_TESTING=OFF" )
# (the one target to build, where the project makes more: PPSSPP's standalone programs)
declare -A NTARGET=( [ppsspp]="ppsspp_libretro" )
if [ -n "${NREPO[$CORE]:-}" ]; then
  WANT="${COMMIT:-${NREV[$CORE]}}"
  SRC="$WORK/$CORE-$PLAT"
  [ -d "$SRC/.git" ] || git clone -q "${NREPO[$CORE]}" "$SRC"
  git -C "$SRC" fetch -q origin "$WANT" 2>/dev/null || git -C "$SRC" fetch -q origin
  git -C "$SRC" checkout -q -f "$WANT" && git -C "$SRC" clean -qfdx
  git -C "$SRC" submodule update -q --init --recursive --depth 1
  [ -f "$HERE/patches/$CORE.py" ] && python3 "$HERE/patches/$CORE.py" "$SRC"
  # (PPSSPP for Windows runs a .cmd to stamp its Windows program's version: not from Linux)
  [ "$CORE" = ppsspp ] && [ "$PLAT" = windows ] \
    && sed -i -e 's/^if (WIN32)$/if (WIN32 AND CMAKE_HOST_WIN32)/' \
              -e '0,/^project(/s//add_compile_definitions(NOMINMAX)   # (as its Visual Studio projects do)\nproject(/' "$SRC/CMakeLists.txt"
  #   (newer clang stops at pointer mismatches in its network code that Microsoft's compiler only warns about)
  [ "$CORE" = ppsspp ] && [ "$PLAT" = windows ] \
    && sed -i '0,/^project(/s//add_compile_options($<$<COMPILE_LANGUAGE:C>:-Wno-error=incompatible-pointer-types>)\nproject(/' "$SRC/CMakeLists.txt"
  #   (and the SDK copy spells some headers in another case, on a file system where case counts)
  [ "$CORE" = ppsspp ] && [ "$PLAT" = windows ] \
    && python3 "$HERE/tools/fix_include_case.py" "$HOME/.cache/cargo-xwin/xwin/sdk/include" "$SRC/Common" "$SRC/GPU" "$SRC/Core" "$SRC/libretro" "$SRC/UI"
  B="$SRC/build-native"; rm -rf "$B"
  case "$PLAT" in
    linux)   CM=(); EXT=so ;;
    # (pkg-config would otherwise hand a Windows build this PC's own libraries and headers:
    # Dolphin found the host's systemd and put -I/usr/include in every compile)
    windows) export PKG_CONFIG_LIBDIR=/usr/x86_64-w64-mingw32/lib/pkgconfig PKG_CONFIG_PATH= PKG_CONFIG_SYSROOT_DIR=/usr/x86_64-w64-mingw32
             CM=(-DCMAKE_TOOLCHAIN_FILE="$HERE/mingw64.cmake"
                 "-DCMAKE_SHARED_LINKER_FLAGS=-static -static-libgcc -static-libstdc++"); EXT=dll ;;
    *) echo "platform: linux or windows" >&2; exit 2 ;;
  esac
  # pcsx2 builds for Windows only with Microsoft's compiler and SDK (as libretro's own
  # Windows builds are made): clang-cl with the SDK copy cargo-xwin keeps for the app,
  # the static C runtime, llvm-ml64 for its one MASM file, and OneCore through the SDK's
  # api-set library (its OneCore.lib isn't in that copy). Needs Windows 10 1803+.
  MSVC=""
  # (PPSSPP too: the FFmpeg it bundles for Windows, for game movies, is built for Microsoft's tools)
  if [ "$PLAT" = windows ] && { [ "$CORE" = pcsx2 ] || [ "$CORE" = ppsspp ]; }; then
    MSVC=1 XWIN="$HOME/.cache/cargo-xwin"
    [ -f "$XWIN/cmake/clang-cl/x86_64-pc-windows-msvc-toolchain.cmake" ] \
      || { echo "no cargo-xwin SDK: build the desktop app for Windows once first" >&2; exit 1; }
    mkdir -p "$HOME/.cache/rcade-build/winlibs"
    ln -sf "$XWIN/xwin/sdk/lib/um/x86_64/onecore_apiset.lib" "$HOME/.cache/rcade-build/winlibs/OneCore.lib"
    # (PPSSPP links "Version.lib"; the SDK copy spells it three other ways)
    ln -sf "$XWIN/xwin/sdk/lib/um/x86_64/version.lib" "$HOME/.cache/rcade-build/winlibs/Version.lib"
    WLIBS="kernel32.lib user32.lib gdi32.lib winspool.lib shell32.lib ole32.lib oleaut32.lib uuid.lib comdlg32.lib advapi32.lib winmm.lib ws2_32.lib"
    CM=(-DCMAKE_TOOLCHAIN_FILE="$XWIN/cmake/clang-cl/x86_64-pc-windows-msvc-toolchain.cmake"
        "-DCMAKE_C_STANDARD_LIBRARIES=$WLIBS" "-DCMAKE_CXX_STANDARD_LIBRARIES=$WLIBS"
        -DCMAKE_RC_COMPILER=llvm-rc -DCMAKE_MT=llvm-mt -DCMAKE_ASM_MASM_COMPILER="$HERE/tools/ml64")
    # (the toolchain file empties CMAKE_*_STANDARD_LIBRARIES; PPSSPP's DLL needs them at its link)
    [ "$CORE" = ppsspp ] && CM+=("-DCMAKE_SHARED_LINKER_FLAGS=$WLIBS")
  fi
  cmake -S "$SRC" -B "$B" -DCMAKE_BUILD_TYPE=Release ${NCMAKE[$CORE]} "${CM[@]}" > "$SRC/build-native.log" 2>&1 \
    && LIB="$HOME/.cache/rcade-build/winlibs" make -C "$B" -j"$(nproc)" ${NTARGET[$CORE]:-} >> "$SRC/build-native.log" 2>&1 || { tail -30 "$SRC/build-native.log"; exit 1; }
  LIB="$B/${CORE}_libretro.$EXT"; [ -f "$LIB" ] || LIB="$B/Binaries/${CORE}_libretro.$EXT"  # (Dolphin on Windows)
  [ -f "$LIB" ] || LIB="$B/bin/${CORE}_libretro.$EXT"       # (pcsx2 on Linux)
  [ -f "$LIB" ] || LIB="$B/libretro/${CORE}_libretro.$EXT"  # (pcsx2 on Windows)
  [ -f "$LIB" ] || LIB="$B/lib/${CORE}_libretro.$EXT"       # (ppsspp)
  [ -f "$LIB" ] || LIB="$B/src/libretro/${CORE}_libretro.$EXT"  # (melondsds)
  [ -f "$LIB" ] || { echo "no library built" >&2; exit 1; }
  mkdir -p "$OUT/$PLAT" "$OUT/$PLAT-symbols"
  NAME="${CORE}_libretro.$EXT"
  cp "$LIB" "$OUT/$PLAT/$NAME"; cp "$LIB" "$OUT/$PLAT-symbols/$NAME"
  [ "$PLAT" = linux ] && strip "$OUT/$PLAT/$NAME"
  [ "$PLAT" = windows ] && [ -z "$MSVC" ] && x86_64-w64-mingw32-strip "$OUT/$PLAT/$NAME"
  # data files the core reads from the system folder, zipped: (source folder, path in the zip)
  ASRC=""; [ "$CORE" = dolphin ] && ASRC="$SRC/Data/Sys" APFX="dolphin-emu/Sys/"
  [ "$CORE" = pcsx2 ] && ASRC="$SRC/bin/resources" APFX="pcsx2/resources/"
  [ "$CORE" = ppsspp ] && ASRC="$SRC/assets" APFX="PPSSPP/"      # (the PSP fonts, flash0, languages: the system folder's PPSSPP)
  if [ -n "$ASRC" ]; then
    # (same bytes for the same files: sorted, fixed dates, so its hash only changes with them)
    python3 - "$ASRC" "$OUT/$PLAT/${CORE}_libretro.assets.zip" "$APFX" <<'PY'
import sys, zipfile
from pathlib import Path
src, out, prefix = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for f in sorted(p for p in src.rglob("*") if p.is_file()):
        zi = zipfile.ZipInfo(prefix + f.relative_to(src).as_posix(), (2000, 1, 1, 0, 0, 0))
        zi.compress_type, zi.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
        z.writestr(zi, f.read_bytes())
PY
  fi
  echo "$CORE $PLAT $(git -C "$SRC" rev-parse --short HEAD) $(du -h "$OUT/$PLAT/$NAME" | cut -f1)"
  exit 0
fi

# the core tables from build.sh (repo, makefile, its folder, make arguments, pinned commits)
eval "$(grep -E '^declare -A (REPO|MK|DIR|MKA|REV)=' "$HERE/build.sh")"
[ -n "${REPO[$CORE]:-}" ] || { echo "unknown core: $CORE" >&2; exit 2; }
WANT="${COMMIT:-${REV[$CORE]:-}}"
SRC="$WORK/$CORE-$PLAT"
if [ ! -d "$SRC/.git" ]; then
  git clone -q --recursive "${REPO[$CORE]}" "$SRC"
fi
git config --global --add safe.directory '*' 2>/dev/null || true
if [ -n "$WANT" ]; then
  git -C "$SRC" fetch -q --depth 50 origin "$WANT" 2>/dev/null || git -C "$SRC" fetch -q origin
  git -C "$SRC" checkout -q -f "$WANT"
fi
git -C "$SRC" checkout -q -- . && git -C "$SRC" clean -qfdx
git -C "$SRC" submodule update -q --init --recursive || true
[ -f "$HERE/patches/$CORE.py" ] && python3 "$HERE/patches/$CORE.py" "$SRC"
# browser-only patch parts undone for a native build
#   opera: the header gives fill_pathname_basedir RetroArch's type (the browser links the core
#   into RetroArch, whose copy wins); natively the core's own libretro-common copy is used
#   mupen64plus_next: GLideN64's texture loader needs <cstdint> with newer compilers
#   and its unix link line ends in a bare -Wl (a flag with nothing after it)
[ "$CORE" = mupen64plus_next ] && sed -i '0,/^#include/s//#include <cstdint>\n#include/' "$SRC/GLideN64/src/GLideNHQ/TxHiResLoader.h" \
  && sed -i 's|link.T -Wl$|link.T -Wl,--no-undefined -ldl|' "$SRC/Makefile"
#   (MinGW declares rand_s only when _CRT_RAND_S comes before <stdlib.h>)
[ "$CORE" = mupen64plus_next ] && [ "$PLAT" = windows ] && ! grep -q _CRT_RAND_S "$SRC/libretro/libretro.c" \
  && sed -i '1i #define _CRT_RAND_S' "$SRC/libretro/libretro.c"
#   desmume: std::memory_order::memory_order_relaxed is gone from newer C++ (MinGW's default)
[ "$CORE" = desmume ] && sed -i 's/std::memory_order::memory_order_/std::memory_order_/g' "$SRC/desmume/src/types.h"
[ "$CORE" = opera ] && sed -i 's|^size_t fill_pathname_basedir(char \*out_path, const char \*in_path, size_t size);   /\* RcadeStation: RetroArch.s type \*/|void fill_pathname_basedir(char *out_path, const char *in_path, size_t size);|' "$SRC/libretro-common/include/file/file_path.h"
# The patched cores learn they're in an online game (or on a link cable) from a marker file the
# browser's page writes into its virtual file system root (/rcade_netplay, /rcade_link). Natively
# that root is the computer's own: the app names its own marker file in RCADE_NETPLAY /
# RCADE_LINK instead, and the core opens that (the same file, the same reading).
for flag in netplay link; do
  grep -rlF --include='*.c' --include='*.cpp' --include='*.h' "fopen(\"/rcade_$flag\"" "$SRC" 2>/dev/null | while read -r f; do
    sed -i "s|fopen(\"/rcade_$flag\"|fopen(getenv(\"RCADE_${flag^^}\") ? getenv(\"RCADE_${flag^^}\") : \"/rcade_$flag\"|g" "$f"
    grep -q '#include <stdlib.h>\|#include <cstdlib>' "$f" || sed -i '1i #include <stdlib.h>' "$f"
  done || true   # (a core without one of them)
done
D="$SRC/${DIR[$CORE]}"
ARGS=(-C "$D" -f "${MK[$CORE]}" -j"$(nproc)")
# make arguments: build.sh's, except where a native build needs others
#   puae: STATIC_LINKING_LINK (the browser's archive step) would make a static archive, not a library
#   pcsx_rearmed: files through the front end's file interface (its makefile does that on Windows
#   only), so discs can play while they download (the desktop app's engine/stream.rs)
#   gambatte: its own network link cable off, as in the browser build: it adds two fields to every
#   state, and online games need the app's states to load in the browser and back
declare -A NATIVE_MKA=( [puae]="" [pcsx_rearmed]="USE_LIBRETRO_VFS=1" [gambatte]="HAVE_NETWORK=0" )
if [ -n "${NATIVE_MKA[$CORE]+x}" ]; then MARGS="${NATIVE_MKA[$CORE]}"; else MARGS="${MKA[$CORE]:-}"; fi
for a in $MARGS; do ARGS+=("$a"); done
# Windows: MinGW, every runtime library linked in (the DLL needs nothing beside it), and a
# static zlib for the cores that use the system's on Linux (MINGW_DEPS).
# extra link flags a core needs on Windows only
#   genesis_plus_gx: the link-cable patch builds a second, renamed copy of the core from a name
#   list made on the browser build; four MP3 helpers exist only on Windows, so both copies keep
#   them. They are the same code: the linker keeps one.
declare -A WINLD=( [genesis_plus_gx]="-Wl,--allow-multiple-definition" [snes9x]="-lz" )
# extra compile flags on Windows only: snes9x uses the system's zlib (the others bring their own,
# whose headers must win)
declare -A WINCF=( [snes9x]="-I$MINGW_DEPS/include" )
EXTRA_CFLAGS="-I$SHIM"; EXTRA_LDFLAGS=""
case "$PLAT" in
  linux)   ARGS+=(platform=unix) ; EXT=so ;;
  windows) ARGS+=(platform=win CC=x86_64-w64-mingw32-gcc CXX=x86_64-w64-mingw32-g++ AR=x86_64-w64-mingw32-ar)
           EXTRA_CFLAGS+=" ${WINCF[$CORE]:-}"
           # (Mupen64Plus picks its 64-bit dynarec and nasm's win64 output by MSYS2's variable)
           [ "$CORE" = mupen64plus_next ] && ARGS+=(MSYSTEM=MINGW64)
           # (DeSmuME: the threads library gcc adds at the end came in as libwinpthread-1.dll, which
           # Windows lacks; MinGW's system libraries are static import archives, so it stays static)
           # (and gcc's own -static-libstdc++ switches back to dynamic before it: -static throughout)
           BDYN="-Wl,-Bdynamic"; [ "$CORE" = desmume ] && BDYN="-static"
           EXTRA_LDFLAGS="-L$MINGW_DEPS/lib ${WINLD[$CORE]:-} -static-libgcc -static-libstdc++ -Wl,-Bstatic -lstdc++ -lpthread $BDYN"
           EXT=dll ;;
  *) echo "platform: linux or windows" >&2; exit 2 ;;
esac
# through the environment, so each makefile's own flags (+=) are kept
export CFLAGS="${CFLAGS:-} $EXTRA_CFLAGS" CXXFLAGS="${CXXFLAGS:-} $EXTRA_CFLAGS" LDFLAGS="${LDFLAGS:-} $EXTRA_LDFLAGS"
make "${ARGS[@]}" > "$SRC/build-native.log" 2>&1 || { tail -30 "$SRC/build-native.log"; exit 1; }
LIB=$(ls "$D"/*_libretro.$EXT 2>/dev/null | head -1)
[ -n "$LIB" ] || { echo "no library built" >&2; tail -20 "$SRC/build-native.log"; exit 1; }
# a real shared library, not an archive under that name
head -c 4 "$LIB" | grep -q $'\x7fELF\|MZ' || { echo "not a shared library: $LIB" >&2; exit 1; }
mkdir -p "$OUT/$PLAT" "$OUT/$PLAT-symbols"
NAME="${CORE}_libretro.$EXT"
cp "$LIB" "$OUT/$PLAT/$NAME"
cp "$LIB" "$OUT/$PLAT-symbols/$NAME"   # unstripped: crash offsets in the app's log map to functions here
[ "$PLAT" = linux ] && strip "$OUT/$PLAT/$NAME"
[ "$PLAT" = windows ] && x86_64-w64-mingw32-strip "$OUT/$PLAT/$NAME"
echo "$CORE $PLAT $(git -C "$SRC" rev-parse --short HEAD) $(du -h "$OUT/$PLAT/$NAME" | cut -f1)"
