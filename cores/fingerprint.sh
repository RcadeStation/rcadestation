#!/bin/sh
# fingerprint.sh <cores dir> <core>: a short hash of RcadeStation's own changes to a core:
# apply_patch.py, the core's patches (patches/<core>.py and patches/<core>_*), and whether it
# is built with lean asyncify (LEAN in build.sh). cores/build.sh writes it into the core's
# report; the core updater (tools/coreupdate/updater.sh) compares against it to see whether
# a rebuild is due. Both must use this one script, or a core is rebuilt every night.
# POSIX sh: the updater runs it in a small Alpine container.
d="$1"; c="$2"
{
  cat "$d/apply_patch.py"
  cat "$d/patches/$c.py" 2>/dev/null
  for f in "$d/patches/$c"_*; do [ -f "$f" ] && cat "$f"; done
  grep -q "^declare -A LEAN=.*\[$c\]=1" "$d/build.sh" && echo "lean asyncify"
} | sha1sum | cut -c1-12
