#!/bin/sh
# Package the desktop app's native cores for a release: one file a platform,
# rcade-desktop-cores-<linux|windows>.tar.gz, from a server's data/desktop-cores
# (as cores/publish_native.sh fills it). Attach both to the GitHub release: a
# server with none fetches its platform's file the first time an app asks
# (backend/app/api_library.py _fetch_native_cores).
#
# Usage: cores/package_native.sh /path/to/data/desktop-cores
set -eu
SRC=${1:?desktop-cores folder (data/desktop-cores)}
OUT=$(cd "$(dirname "$0")" && pwd)/dist
mkdir -p "$OUT"
for plat in linux windows; do
  [ -d "$SRC/$plat" ] || continue
  tar -C "$SRC/$plat" -czf "$OUT/rcade-desktop-cores-$plat.tar.gz" .
  (cd "$OUT" && sha256sum "rcade-desktop-cores-$plat.tar.gz" > "rcade-desktop-cores-$plat.tar.gz.sha256")
  echo "$OUT/rcade-desktop-cores-$plat.tar.gz"
done
