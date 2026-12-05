#!/bin/sh
# Package the patched cores for a release: everything in a cores folder (as
# installed under data/cores) into dist/rcade-cores.tar.gz with a
# manifest. Attach that file to the GitHub release; the Docker build fetches
# it (CORES_URL) or takes cores/dist/bundle/ if you unpacked it there.
#
# Usage: cores/package.sh /path/to/data/cores 2026.11.29
set -eu
SRC=${1:?cores folder (data/cores)}
VER=${2:?version, e.g. 2026.11.29}
OUT=$(cd "$(dirname "$0")" && pwd)/dist
STAGE=$(mktemp -d)
mkdir -p "$STAGE/reports" "$OUT"
cores=""
for f in "$SRC"/*-legacy-wasm.data; do
  core=$(basename "$f" -legacy-wasm.data)
  [ -f "$SRC/$core-wasm.data" ] && [ -f "$SRC/reports/$core.json" ] || continue
  grep -q '"rcade"' "$SRC/reports/$core.json" || continue      # RcadeStation-patched builds only
  cp "$SRC/$core-wasm.data" "$SRC/$core-legacy-wasm.data" "$STAGE/"
  cp "$SRC/reports/$core.json" "$STAGE/reports/"
  cores="$cores \"$core\","
done
# threads-only cores built with RcadeStation's fixes but no rollback (PSP:
# cores/build_ppsspp.sh); their reports say "fixes": "rcade"
extra=""
for f in "$SRC"/*-thread-wasm.data; do
  [ -f "$f" ] || continue
  core=$(basename "$f" -thread-wasm.data)
  [ -f "$SRC/reports/$core.json" ] && grep -q '"fixes": *"rcade"' "$SRC/reports/$core.json" || continue
  cp "$f" "$STAGE/" && cp "$SRC/reports/$core.json" "$STAGE/reports/"
  extra="$extra \"$core\","
done
printf '{"version": "%s", "cores": [%s], "thread_cores": [%s]}\n' "$VER" "$(echo "$cores" | sed 's/,$//')" "$(echo "$extra" | sed 's/,$//')" > "$STAGE/manifest.json"
tar -C "$STAGE" -czf "$OUT/rcade-cores.tar.gz" .
( cd "$OUT" && sha256sum rcade-cores.tar.gz > rcade-cores.tar.gz.sha256 )
rm -rf "$STAGE"
echo "$OUT/rcade-cores.tar.gz (cores version $VER)"
