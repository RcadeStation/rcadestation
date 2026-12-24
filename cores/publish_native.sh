#!/bin/bash
# Put the native cores built by build_native.sh on a server, for the desktop app:
#   publish_native.sh <ssh-target> <server data dir> [core ...]
# Each goes to <data>/desktop-cores/<linux|windows>/ through a temporary name, then into
# place, so an app downloading at that moment never gets half a file; sources.json records
# the commit each was built from (read from the build's source folder).
set -euo pipefail
TARGET="$1"; DATA="$2"; shift 2
OUT="${OUT:-$HOME/.cache/rcade-build/native-out}"
WORK="${WORK:-$HOME/.cache/rcade-build/native-src}"
SSH=(ssh ${SSH_OPTS:-} "$TARGET")
for PLAT in linux windows; do
  [ -d "$OUT/$PLAT" ] || continue
  EXT=$([ $PLAT = linux ] && echo so || echo dll)
  CORES=("$@"); [ ${#CORES[@]} -eq 0 ] && CORES=($(cd "$OUT/$PLAT" && ls *_libretro.$EXT | sed "s/_libretro.$EXT//"))
  SRC_JSON="{"
  for c in "${CORES[@]}"; do
    f="$OUT/$PLAT/${c}_libretro.$EXT"; [ -f "$f" ] || continue
    rev=$(git -C "$WORK/$c-$PLAT" rev-parse HEAD 2>/dev/null || echo "")
    SRC_JSON+="\"$c\": \"$rev\","
    "${SSH[@]}" "mkdir -p '$DATA/desktop-cores/$PLAT'"
    cat "$f" | "${SSH[@]}" "cat > '$DATA/desktop-cores/$PLAT/.${c}.tmp' && mv '$DATA/desktop-cores/$PLAT/.${c}.tmp' '$DATA/desktop-cores/$PLAT/${c}_libretro.$EXT'"
    # its data files, if it has any (the zip goes first: the core's listing names it)
    a="$OUT/$PLAT/${c}_libretro.assets.zip"
    if [ -f "$a" ]; then
      cat "$a" | "${SSH[@]}" "cat > '$DATA/desktop-cores/$PLAT/.${c}.assets.tmp' && mv '$DATA/desktop-cores/$PLAT/.${c}.assets.tmp' '$DATA/desktop-cores/$PLAT/${c}_libretro.assets.zip'"
    fi
    echo "$PLAT $c ${rev:0:8}"
  done
  SRC_JSON="${SRC_JSON%,}}"
  # merge with the commits already recorded there
  echo "$SRC_JSON" | "${SSH[@]}" "python3 -c \"
import json,sys,os
p='$DATA/desktop-cores/$PLAT/sources.json'
d=json.load(open(p)) if os.path.exists(p) else {}
d.update(json.loads(sys.stdin.read()))
json.dump(d,open(p+'.tmp','w'),indent=1,sort_keys=True); os.replace(p+'.tmp',p)
\""
done
