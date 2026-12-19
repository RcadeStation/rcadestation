#!/bin/sh
# RcadeStation core updater. About every ten minutes it asks RcadeStation
# whether a check is due (nightly at the hour set in Settings > Boot tests, or
# after "Check now"). When it is, for each patched core RcadeStation lists:
#   1. ask upstream for the newest source commit (cores/build.sh --upstream)
#   2. same as the installed build, or as a build that failed before: skip
#   3. otherwise build it (COMMIT=<sha> cores/build.sh <core>) and upload it as
#      a candidate
# and finally ask RcadeStation to boot-test the candidates. RcadeStation
# installs a candidate only if its tests pass (backend/app/coreupdate.py).
#
# Environment:
#   RCADE_URL   RcadeStation as this container reaches it (default http://rcadestation:8080)
#   RCADE_DATA  the data folder, read-only, holding .boottest-token (default /data)
#   CORES_SRC   RcadeStation's cores/ folder: the build image is made from it (default /src/cores)
#   WORK        build folder; must be the SAME path on the host and in here, because
#               the build containers are started on the host (default /corebuild)
#   POLL        seconds between asking (default 600)
set -u
VERSION="coreupdate 3"
RCADE_URL="${RCADE_URL:-http://rcadestation:8080}"
RCADE_DATA="${RCADE_DATA:-/data}"
CORES_SRC="${CORES_SRC:-/src/cores}"
WORK="${WORK:-/corebuild}"
POLL="${POLL:-600}"
IMAGE=rcade-corebuild
LOGS="$WORK/logs"

log() { echo "$(date -u '+%F %T') $*"; }

api() {   # api <path> [json]
  curl -fsS -m 120 -H "X-Rcade-Token: $(cat "$RCADE_DATA/.boottest-token")" \
    -H 'Content-Type: application/json' -d "${2:-"{}"}" "$RCADE_URL$1"
}

checked() {   # checked <core> <upstream> <result> [note]
  api /api/coreupdate/checked "$(jq -nc --arg c "$1" --arg u "$2" --arg r "$3" --arg n "${4:-}" \
    '{core: $c, upstream: (if $u == "" then null else $u end), result: $r, note: $n}')" >/dev/null
}

build_one() {   # build_one <core> <installed> <rejected> <kind> <installed patch>
  core="$1"; inst="$2"; rej="$3"; kind="$4"; ipatch="$5"
  # RcadeStation's own changes to this core (same fingerprint as build.sh puts in the report)
  patch=$(sh "$CORES_SRC/fingerprint.sh" "$CORES_SRC" "$core")   # the same hash build.sh writes into the report
  # threads-only cores (PSP) have their own build script and give one file
  if [ "$kind" = thread ]; then
    set -- --entrypoint bash "$IMAGE" "/tools/build_$core.sh"
    outs="$core-thread-wasm.data"
  else
    set -- "$IMAGE" "$core"
    outs="$core-wasm.data $core-legacy-wasm.data"
  fi
  if [ "$kind" = thread ]; then up=$(docker run --rm "$@" --upstream 2>"$LOGS/$core.upstream.log" | tail -n 1)
  else up=$(docker run --rm "$IMAGE" --upstream "$core" 2>"$LOGS/$core.upstream.log" | tail -n 1); fi
  if ! echo "$up" | grep -Eq '^[0-9a-f]{40}$'; then
    log "  $core: can't reach upstream"
    checked "$core" "" upstream_failed "$(tail -c 500 "$LOGS/$core.upstream.log")"
    return
  fi
  if [ "$up" = "$inst" ] && [ "$patch" = "$ipatch" ]; then log "  $core: up to date (${up%"${up#???????}"})"; checked "$core" "$up" unchanged; return; fi
  if [ "$up@$patch" = "$rej" ] || { [ "$up" = "$rej" ] && [ "$patch" = "$ipatch" ]; }; then
    log "  $core: ${up%"${up#???????}"} failed before, waiting for a change"; checked "$core" "$up" unchanged; return
  fi
  why="new source"; [ "$up" = "$inst" ] && why="RcadeStation's patch changed"
  log "  $core: building ${up%"${up#???????}"} ($why; installed: ${inst:-unknown})"
  rm -rf "$WORK/work/out"
  t0=$(date +%s)
  ok=1
  docker run --rm -e COMMIT="$up" -v "$WORK/work:/work" "$@" >"$LOGS/$core.log" 2>&1 || ok=0
  for f in $outs; do [ -f "$WORK/work/out/$f" ] || ok=0; done
  if [ $ok = 0 ]; then
    log "  $core: build failed (see $LOGS/$core.log)"
    checked "$core" "$up@$patch" build_failed "$(tail -c 1500 "$LOGS/$core.log")"
    return
  fi
  secs=$(( $(date +%s) - t0 ))
  o="$WORK/work/out"
  if curl -fsS -m 600 -H "X-Rcade-Token: $(cat "$RCADE_DATA/.boottest-token")" \
      --form-string "source=$up" --form-string "patch=$patch" --form-string "note=Built in ${secs} s ($why)" \
      $(if [ "$kind" = thread ]; then echo "-F thread=@$o/$core-thread-wasm.data"; else echo "-F normal=@$o/$core-wasm.data -F legacy=@$o/$core-legacy-wasm.data"; fi) \
      -F "report=@$o/reports/$core.json" \
      "$RCADE_URL/api/coreupdate/candidate/$core" >/dev/null; then
    log "  $core: built in ${secs} s, uploaded for testing"
  else
    log "  $core: upload failed"
  fi
}

check() {
  plan=$(api /api/coreupdate/plan "$(jq -nc --arg v "$VERSION" '{version: $v}')") || return 1
  [ "$(echo "$plan" | jq -r .due)" = true ] || return 0
  mkdir -p "$LOGS" "$WORK/work"
  log "check: $(echo "$plan" | jq -r '[.cores[].core] | join(" ")')"
  # the build image always comes from this RcadeStation's own cores/ folder (its patches)
  if ! docker build -q -t "$IMAGE" "$CORES_SRC" >"$LOGS/image.log" 2>&1; then
    log "can't make the build image (see $LOGS/image.log)"
    return 1
  fi
  echo "$plan" | jq -r '.cores[] | "\(.core)|\(.installed // "")|\(.rejected // "")|\(.kind // "rollback")|\(.patch // "")"' > "$WORK/plan.txt"
  while IFS='|' read -r core inst rej kind ipatch; do
    build_one "$core" "$inst" "$rej" "$kind" "$ipatch"
  done < "$WORK/plan.txt"
  n=$(api /api/coreupdate/test | jq -r '.cores | length')
  log "check done: $n new build(s) to boot-test"
}

log "$VERSION, asking $RCADE_URL every $POLL s"
while true; do
  check || log "check failed"
  sleep "$POLL"
done
