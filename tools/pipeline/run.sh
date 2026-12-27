#!/bin/bash
# VCFG local test pipeline. Usage: tools/pipeline/run.sh L0|L1|L2|all
#   L0  trace replay + every tools/tests/test_*.py in Docker, classified against l0/baseline.txt
#   L1  DM-model slot: tools/tests/dm_model_*.py and test_real_traces.py --open-bugs (when they exist), XFAIL/XPASS
#   L2  shadPS4 fork image ($L2_IMAGE, default vcfg-l2-shadps4:fork): l2/jobs/*.json, PASS/FAIL/SKIP per job;
#       without that image: pinned upstream image build (or reuse) + smoke start of the binary
# `all` runs L0..L2 in order and stops at the first failing level. A summary table is printed at the end.
# Env: VCFG_PIPELINE_WORK (work copies, default ~/.cache/vcfg-pipeline/work), DOCKER_LIMITS, VCFG_L2_CACHE,
#      L2_IMAGE, VCFG_L2_INPUTS, VCFG_L2_TREE, VCFG_L2_PRX_<NAME> (see l2/run_jobs.py).
set -uo pipefail
export PYTHONDONTWRITEBYTECODE=1
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(git -C "$HERE" rev-parse --show-toplevel)
TEST_IMAGE=vcfg-test:l0
case " ${DOCKER_LIMITS:-} " in
  "  ") ;;
  # --memory=X or --memory X, as l2/run_game.sh and l2/run_jobs.py read it (--memory-swap alone is not --memory)
  *" --memory="* | *" --memory "*) case "$DOCKER_LIMITS" in *--cpus*) ;; *) echo "DOCKER_LIMITS must contain --cpus"; exit 2;; esac;;
  *) echo "DOCKER_LIMITS must contain --memory"; exit 2;;
esac
read -r -a LIMITS <<< "${DOCKER_LIMITS:---cpus=2 --memory=4g --memory-swap=4g}"
WORK=${VCFG_PIPELINE_WORK:-$HOME/.cache/vcfg-pipeline/work}/$(date +%Y%m%d-%H%M%S)
case "$WORK/" in "$REPO"/*) echo "VCFG_PIPELINE_WORK must be outside the repo"; exit 2;; esac
SUMMARY=$WORK/summary.tsv

usage() { echo "usage: $0 L0|L1|L2|all"; exit 2; }
[ $# -eq 1 ] || usage
case "$1" in L0|L1|L2) LEVELS=("$1");; all) LEVELS=(L0 L1 L2);; *) usage;; esac
mkdir -p "$WORK"
printf 'level\tresult\tpass\tknown-fail\tfixed\tskip\tfail\txfail\txpass\tsecs\tnote\n' > "$SUMMARY"

need_ram() {
  awk '/MemAvailable/ {exit !($2 >= 4*1048576)}' /proc/meminfo && return 0
  echo "less than 4 GB RAM available: stop"; return 1
}

print_summary() {
  echo
  echo "== VCFG pipeline summary (work dir $WORK)"
  column -t -s $'\t' "$SUMMARY"
}
trap print_summary EXIT

row() { printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$@" >> "$SUMMARY"; }

# Tests need git history (git show <sha>:path) and write config.json, so they run on a disposable copy:
# a local clone for the history plus the current working tree on top (uncommitted edits included).
work_copy() {
  [ -d "$WORK/src/.git" ] && return 0
  git clone -q --no-hardlinks "$REPO" "$WORK/src" || return 1
  rsync -a --delete --exclude=.git --exclude=build --exclude=config.json "$REPO"/ "$WORK/src"/
}

test_image() {
  docker image inspect "$TEST_IMAGE" >/dev/null 2>&1 && return 0
  echo "== building $TEST_IMAGE (vcfg-build + git + numpy)"
  docker build -q -t "$TEST_IMAGE" -f "$HERE/l0/test.Dockerfile" "$HERE/l0" >/dev/null
}

# run_tests <level> <baseline|-> <spec>...  -> results in $WORK/<level>.json, logs in $WORK/<level>-logs/
run_tests() {
  local level=$1 base=$2; shift 2
  local bargs=(); [ "$base" != - ] && bargs=(--baseline "/pipeline/${base#"$HERE"/}" --windows-only /pipeline/l0/windows_only.txt --assumed /pipeline/l0/assumed_traces.txt)
  docker run --rm "${LIMITS[@]}" -u "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$WORK:/w" -v "$HERE:/pipeline:ro" "$TEST_IMAGE" \
    python3 -s /pipeline/pytests.py --root /w/src --shim /w/src/tools/docker-build/shim \
      --out "/w/$level.json" --logs "/w/$level-logs" "${bargs[@]}" "$@"
}

# counts <json> -> "pass known fixed skip fail xfail xpass"
counts() {
  python3 -I - "$1" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
c = lambda s: sum(1 for x in r if x["status"] == s)
print(c("PASS"), c("KNOWN-FAIL"), c("FIXED"), c("SKIP"), c("FAIL"), sum(x["xfail"] for x in r), sum(x["xpass"] for x in r))
PY
}

level_tests() {  # <level> <baseline|-> <spec>...
  local level=$1 t0=$SECONDS rc
  work_copy && test_image && need_ram || { row "$level" ERROR - - - - - - - $((SECONDS - t0)) "setup failed"; return 1; }
  echo "== $level: $(( $# - 2 )) test runs"
  run_tests "$@"; rc=$?
  if [ ! -f "$WORK/$level.json" ]; then row "$level" ERROR - - - - - - - $((SECONDS - t0)) "runner rc=$rc"; return 1; fi
  read -r p k f s x xf xp < <(counts "$WORK/$level.json")
  local note="logs $WORK/$level-logs"; [ "$f" != 0 ] && note="FIXED tests: remove them from the baseline; $note"
  local na; na=$(python3 -I -c 'import json,sys; print(max([len(x.get("assumed", [])) for x in json.load(open(sys.argv[1]))] or [0]))' "$WORK/$level.json")
  [ "$na" != 0 ] && note="ASSUMED INPUT: $na gate trace(s) pass on an assumed figure (see l0/assumed_traces.txt); $note"
  row "$level" "$([ $rc = 0 ] && echo PASS || echo FAIL)" "$p" "$k" "$f" "$s" "$x" "$xf" "$xp" $((SECONDS - t0)) "$note"
  return $rc
}

L0() {
  local gate=(test_lowmem_valve test_real_traces test_launcher_ini_state test_busy_memo
              test_title_families test_runtime_autohealer test_canvas_lowmem test_cusa06782_sigabrt
              test_scanout_share test_netpool test_lowmem_valve@msvc test_real_traces@msvc)
  local ext=() f n
  for f in "$REPO"/tools/tests/test_*.py; do
    n=$(basename "$f" .py)
    [[ " ${gate[*]} " == *" $n "* ]] || ext+=("$n")
  done
  level_tests L0 "$HERE/l0/baseline.txt" "${gate[@]}" "${ext[@]}"
}

L1() {
  local specs=() f
  for f in "$REPO"/tools/tests/dm_model_*.py; do [ -e "$f" ] && specs+=("$(basename "$f" .py)"); done
  grep -q -- '--open-bugs' "$REPO/tools/tests/test_real_traces.py" && specs+=("test_real_traces+--open-bugs")
  if [ ${#specs[@]} -eq 0 ]; then
    row L1 SKIP 0 0 0 0 0 0 0 0 "no tools/tests/dm_model_*.py and no test_real_traces.py --open-bugs yet"
    echo "== L1: slot empty (SKIP)"
    return 0
  fi
  level_tests L1 - "${specs[@]}"; local rc=$?
  # XFAIL -> XPASS does not gate L1. It means the fix works or the sim does not reproduce the bug: name it in the note.
  local xpassed
  xpassed=$(cat "$WORK"/L1-logs/*.log 2>/dev/null | sed -n 's/^[[:space:]]*XPASS[[:space:]]\{1,\}\([^:]*\):.*/\1/p' | paste -sd, -)
  if [ -n "$xpassed" ]; then
    awk -F'\t' -v OFS='\t' -v f="XPASS (fixed, or the sim does not reproduce it; check before moving out of the open list): $xpassed; " \
      '$1 == "L1" { $11 = f $11 } { print }' "$SUMMARY" > "$SUMMARY.tmp" && mv "$SUMMARY.tmp" "$SUMMARY"
  fi
  return $rc
}

L2() {
  local t0=$SECONDS rc args=() tag image=${L2_IMAGE:-vcfg-l2-shadps4:fork}
  # A GoldHEN-style fork image (build.sh with SHADPS4_SRC, or L2_IMAGE): run the jobs in l2/jobs/ and gate on them.
  if docker image inspect "$image" >/dev/null 2>&1; then
    need_ram || { row L2 BLOCKED - - - - - - - $((SECONDS - t0)) "RAM below 4 GB"; return 1; }
    echo "== L2: jobs l2/jobs/*.json on $image"
    # Only the user's own DOCKER_LIMITS: without it each job gets its "l2"."memory" (run_jobs.py), not the L0 default.
    DOCKER_LIMITS="${DOCKER_LIMITS:-}" python3 -s "$HERE/l2/run_jobs.py" --image "$image" --out "$WORK/L2-jobs" 2>&1 \
      | tee "$WORK/L2.log"; rc=${PIPESTATUS[0]}
    local n=(- - -)
    [ -f "$WORK/L2-jobs/results.json" ] && read -r -a n < <(python3 -I -c '
import json, sys
r = json.load(open(sys.argv[1]))
print(*(sum(x["status"] == s for x in r) for s in ("PASS", "SKIP", "FAIL")))' "$WORK/L2-jobs/results.json")
    local res=PASS note="jobs on $image; log $WORK/L2.log"
    [ $rc = 3 ] && { res=BLOCKED; note="RAM below a job's --memory (at least 4 GB); $note"; }
    [ $rc != 0 ] && [ $rc != 3 ] && res=FAIL
    [ -z "${n[0]:-}" ] && { res=FAIL; note="results.json unreadable; $note"; }
    if [ $rc = 0 ] && [ "${n[0]:--}" = 0 ]; then res=SKIP; note="no job ran (all SKIP), not a pass; $note"; echo "== L2: SKIP, no job ran"; fi
    row L2 "$res" "${n[0]:--}" - - "${n[1]:--}" "${n[2]:--}" - - $((SECONDS - t0)) "$note"
    return $rc
  fi
  # No fork image: build (or reuse) the pinned upstream image and run its smoke check.
  tag=${SHADPS4_COMMIT:-}; tag=${tag:0:12}; [ -n "$tag" ] || tag=$(sed -n 's/^COMMIT=\${SHADPS4_COMMIT:-\([0-9a-f]\{12\}\).*/\1/p' "$HERE/l2/build.sh")
  docker image inspect "vcfg-l2-shadps4:${tag:-none}" >/dev/null 2>&1 && args=(--smoke-only)
  echo "== L2: no image $image: shadPS4 image ${args[*]:-build + smoke}"
  bash "$HERE/l2/build.sh" "${args[@]}" 2>&1 | tee "$WORK/L2.log"; rc=${PIPESTATUS[0]}
  local res=PASS note="no $image, smoke only; log $WORK/L2.log"
  [ $rc = 3 ] && { res=BLOCKED; note="RAM below 4 GB; $note"; }
  [ $rc != 0 ] && [ $rc != 3 ] && res=FAIL
  row L2 "$res" - - - - - - - $((SECONDS - t0)) "$note"
  return $rc
}

for L in "${LEVELS[@]}"; do
  if ! "$L"; then
    echo "== $L failed: later levels not run"
    exit 1
  fi
done
exit 0
