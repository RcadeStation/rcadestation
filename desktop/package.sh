#!/bin/bash
# Collect the built app into dist/: versioned names (copy these into a server's
# data/desktop/ to hand the app out from there) and dist/release/ with the fixed
# names the website links to in the latest GitHub release.
# Build first:  cargo tauri build  (Linux)  and
#               cargo tauri build --runner cargo-xwin --target x86_64-pc-windows-msvc  (Windows)
set -e
cd "$(dirname "$0")"
V=$(sed -n 's/^version = "\(.*\)"/\1/p' src-tauri/Cargo.toml | head -1)
T=src-tauri/target
W=$T/x86_64-pc-windows-msvc/release
mkdir -p dist/release
put() {  # source, versioned name, release name
  [ -f "$1" ] || { echo "missing: $1 (not built?)"; return; }
  cp "$1" "dist/$2" && cp "$1" "dist/release/$3" && echo "$2"
}
put "$W/bundle/nsis/RcadeStation_${V}_x64-setup.exe" "RcadeStation-${V}-windows-x64-setup.exe" RcadeStation-Setup-windows-x64.exe
if [ -f "$W/rcadestation.exe" ]; then
  tmp=$(mktemp -d); cp "$W/rcadestation.exe" "$tmp/RcadeStation.exe"
  printf 'RcadeStation %s for Windows (no install)\r\n\r\nRun RcadeStation.exe. The installer (RcadeStation-Setup) is easier: it adds a Start menu entry.\r\n' "$V" > "$tmp/README.txt"
  rm -f "dist/RcadeStation-${V}-windows-x64.zip"; (cd "$tmp" && python3 -m zipfile -c out.zip RcadeStation.exe README.txt)
  mv "$tmp/out.zip" "dist/RcadeStation-${V}-windows-x64.zip"; cp "dist/RcadeStation-${V}-windows-x64.zip" dist/release/RcadeStation-windows-x64.zip
  rm -rf "$tmp"; echo "RcadeStation-${V}-windows-x64.zip"
fi
# The AppImage without its own libudev: a copy that isn't the system's own misreads the
# system's device database, and the web view then sees controllers but none of their input
# (the AppImage rules say the same: libudev always comes from the system).
AI="$T/release/bundle/appimage/RcadeStation_${V}_amd64.AppImage"
AIT="$HOME/.cache/rcade-build/tools/aitool/squashfs-root/appimagetool-prefix/AppRun"
if [ -f "$AI" ]; then
  [ -x "$AIT" ] || { echo "appimagetool missing ($AIT): unpack ~/.cache/tauri/linuxdeploy-plugin-appimage-x86_64/*.AppImage there"; exit 1; }
  tmp=$(mktemp -d)
  (cd "$tmp" && "$OLDPWD/$AI" --appimage-extract > /dev/null)
  rm -f "$tmp"/squashfs-root/usr/lib/libudev.so*
  chmod 755 "$tmp/squashfs-root"
  off=$("$AI" --appimage-offset); head -c "$off" "$AI" > "$tmp/runtime"   # same runtime, no download
  ARCH=x86_64 "$AIT" --no-appstream --runtime-file "$tmp/runtime" "$tmp/squashfs-root" "$tmp/out.AppImage" > "$tmp/log" 2>&1 || { tail -20 "$tmp/log"; exit 1; }
  [ -f "$tmp/out.AppImage" ] || { tail -20 "$tmp/log"; exit 1; }
  cp "$tmp/out.AppImage" "dist/RcadeStation-${V}-linux-x86_64.AppImage" && cp "$tmp/out.AppImage" dist/release/RcadeStation-linux-x86_64.AppImage
  rm -rf "$tmp"; echo "RcadeStation-${V}-linux-x86_64.AppImage (without libudev)"
fi
put "$T/release/bundle/deb/RcadeStation_${V}_amd64.deb" "RcadeStation-${V}-linux-amd64.deb" RcadeStation-linux-amd64.deb
put "$T/release/bundle/rpm/RcadeStation-${V}-1.x86_64.rpm" "RcadeStation-${V}-linux-x86_64.rpm" RcadeStation-linux-x86_64.rpm
