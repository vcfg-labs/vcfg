#!/bin/bash
# L2 runner: boot a game dump in the local shadPS4 image with our .prx, all inputs mounted READ-ONLY.
#   run_game.sh --game <dir with eboot.bin> --title CUSAxxxxx [--prx <plugin.prx>]... [--sys-modules <dir of *.sprx>]
#               [--seconds 300] [--out <dir>] [--assert-job <job.json>] [--image <tag>] [--config <ini>]
#               [--gpu] [--netpool <MB>] [--neo] [--flag NAME[=TEXT]]... [--stop-hang-ok]
# --prx may repeat (or be left out for a run without plugin): the files are deployed in the given order as
# user/custom_modules/<title>/NN-<basename> (NN = 10, 20, ...), e.g. --prx vcfg_classic.prx --prx vcfg.prx.
# --sys-modules is optional (a homebrew ELF needs none).
# Options for the fork image:
#   --config <ini>  the plugin's per-title settings file (e.g. one line "framegen=1"), placed in the plugin data dir.
#   --gpu           render on the host's AMD card (Mesa RADV) instead of the CPU Vulkan driver. Linux only.
#   --netpool <MB>  ask the emulator for a shared physhm pool of 4, 8, 16, 24 or 32 MB and enable the plugin's
#                   netpool service for this title.
#   --neo           start the emulator in PS4 Pro mode. A game only sees Pro mode if its param.sfo supports it.
#   --flag NAME[=TEXT]  create the plugin flag file /data/bb_probe/NAME (user/data/bb_probe/NAME) holding TEXT
#                   (empty without =TEXT), e.g. --flag np720 --flag gov_depth=1. May repeat. NAME: [a-z0-9_]+.
#   --stop-hang-ok  accept a run that hung in its stop (see Exit) for a game known to do that (job key l2.stop_hang_ok).
# The run sets SHADPS4_GOLDHEN=1 and SHADPS4_GOLDHEN_TITLE_ID=<title> for a GoldHEN-style emulator (the forked build
# selected with --image; the pinned upstream build ignores both variables and only runs module_start).
# DOCKER_LIMITS, when set, must name --cpus, --memory and --memory-swap, each as --x=VALUE or --x VALUE (default
# --cpus=3 --memory=6g --memory-swap=6g).
# Exit: 0 = normal stop (and all --assert-job rules ok); 1 = a rule failed; 2 = bad arguments; 3 = less RAM available
# than the container's --memory (at least 4 GB); 4 = the emulator ended abnormally. A normal stop is exit 0, 124
# (stopped at --seconds) or 137 when the run lasted --seconds and the log has the known vk_swapchain.cpp:227 assert of
# the stop, or (only with --stop-hang-ok) 137 when the run lasted --seconds plus the 15 s kill grace (the emulator hung
# in its stop and SIGKILL cut the unflushed log tail) and the plugin's boot-<TITLE>.txt shows the game still flipped
# frames at the stop signal (stop_hang_proof). The run time is measured inside the container around `timeout` (not the
# docker start and teardown), and a container that the kernel OOM-killed (docker inspect State.OOMKilled), or whose
# OOMKilled state cannot be read, is always abnormal.
# <out>/emulator-exit holds the verdict.
# Rules (README "Dumps and GPL"): game, firmware and module dumps stay where the owner keeps them. They are never
# copied into an image, this repo or any artifact; this script refuses paths inside the VCFG repo and writes only to
# --out (default ~/.cache/vcfg-pipeline/l2/runs/<title>-<time>, outside the repo).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(git -C "$HERE" rev-parse --show-toplevel)
IMAGE=vcfg-l2-shadps4:latest; SECONDS_RUN=300; OUT=""; JOB=""; GAME=""; SYSM=""; PRX=(); TITLE=""
CONFIG=""; GPU=0; NETPOOL=""; NEO=0; FLAGS=(); STOP_HANG_OK=0
read -r -a LIMITS <<< "${DOCKER_LIMITS:---cpus=3 --memory=6g --memory-swap=6g}"
# Each limit as docker takes it, --name=VALUE or --name VALUE (run_jobs.py limits_memory reads --memory the same way).
MEM=""; HAVE_CPUS=0; HAVE_SWAP=0
for ((i = 0; i < ${#LIMITS[@]}; i++)); do
  case "${LIMITS[i]}" in
    --memory=*) MEM=${LIMITS[i]#--memory=};;
    --memory) MEM=${LIMITS[i + 1]:-};;
    --cpus|--cpus=*) HAVE_CPUS=1;;
    --memory-swap|--memory-swap=*) HAVE_SWAP=1;;
  esac
done
[ -n "$MEM" ] && [ "$HAVE_CPUS" = 1 ] && [ "$HAVE_SWAP" = 1 ] ||
  { echo "DOCKER_LIMITS must name --cpus, --memory and --memory-swap (got: ${LIMITS[*]})"; exit 2; }
# --memory in KiB (docker sizes: bytes, or a number with b, k, m or g), for the RAM check before the start.
MEM_KIB=${MEM,,}; MEM_KIB=${MEM_KIB%b}
case "$MEM_KIB" in
  *[!0-9kmg]*|[kmg]*|*[kmg]?*|"") echo "DOCKER_LIMITS: bad --memory size '$MEM' (like 6g, 512m)"; exit 2;;
  *k) MEM_KIB=$((10#${MEM_KIB%k}));;
  *m) MEM_KIB=$((10#${MEM_KIB%m} * 1024));;
  *g) MEM_KIB=$((10#${MEM_KIB%g} * 1048576));;
  *) MEM_KIB=$((10#$MEM_KIB / 1024));;
esac
while [ $# -gt 0 ]; do
  case "$1" in
    --game) GAME=$2; shift 2;; --sys-modules) SYSM=$2; shift 2;; --prx) PRX+=("$2"); shift 2;;
    --title) TITLE=$2; shift 2;; --seconds) SECONDS_RUN=$2; shift 2;; --out) OUT=$2; shift 2;;
    --assert-job) JOB=$2; shift 2;; --image) IMAGE=$2; shift 2;; --config) CONFIG=$2; shift 2;;
    --gpu) GPU=1; shift;; --netpool) NETPOOL=$2; shift 2;; --neo) NEO=1; shift;; --flag) FLAGS+=("$2"); shift 2;;
    --stop-hang-ok) STOP_HANG_OK=1; shift;;
    *) echo "unknown argument $1"; exit 2;;
  esac
done
[[ "$TITLE" =~ ^CUSA[0-9]{5}$ ]] || { echo "--title must be CUSA and five digits"; exit 2; }
[[ "$SECONDS_RUN" =~ ^[0-9]+$ ]] || { echo "--seconds must be a number"; exit 2; }
case "$NETPOOL" in
  ""|4|8|16|24|32) ;;
  *) echo "--netpool: no $NETPOOL MB pool in the fork; pick one of 4 8 16 24 32"; exit 2;;
esac
for f in "${FLAGS[@]}"; do
  [[ "${f%%=*}" =~ ^[a-z0-9_]+$ ]] || { echo "--flag: bad name in '$f' (NAME[=TEXT], NAME of a-z 0-9 _)"; exit 2; }
done
[ -n "$GAME" ] || { echo "need --game"; exit 2; }
for p in "$GAME" "${PRX[@]}" ${CONFIG:+"$CONFIG"}; do [ -e "$p" ] || { echo "missing input: '$p'"; exit 2; }; done
[ -z "$SYSM" ] || [ -d "$SYSM" ] || { echo "missing --sys-modules dir: '$SYSM'"; exit 2; }
[ -f "$GAME/eboot.bin" ] || { echo "$GAME has no eboot.bin"; exit 2; }
if [ "$GPU" = 1 ] && [ ! -d /dev/dri ]; then echo "--gpu asked, but there is no /dev/dri here"; exit 2; fi
GAME=$(realpath "$GAME"); [ -z "$SYSM" ] || SYSM=$(realpath "$SYSM")
PRX_REAL=(); for p in "${PRX[@]}"; do PRX_REAL+=("$(realpath "$p")"); done
OUT=${OUT:-${VCFG_L2_CACHE:-$HOME/.cache/vcfg-pipeline/l2}/runs/$TITLE-$(date +%Y%m%d-%H%M%S)}
OUT=$(realpath -m "$OUT")
for p in "$GAME" ${SYSM:+"$SYSM"} "$OUT"; do
  case "$p/" in "$REPO"/*) echo "refused: $p is inside the VCFG repo (dumps and run output stay outside it)"; exit 2;; esac
done

seed_user_dir() {   # everything the emulator and the plugin read from user/ before the first frame
  local user=$OUT/user data=$OUT/user/data/bb_probe id
  mkdir -p "$data" "$user/custom_modules/$TITLE"
  # A new user home makes the emulator stop at a modal save-data dialog. Users 1000..1003 exist from the start.
  for id in 1000 1001 1002 1003; do mkdir -p "$user/home/$id/"{savedata,trophy,inputs}; done
  if [ -n "$CONFIG" ]; then install -m 0644 "$CONFIG" "$data/config-$TITLE.ini"; fi
  # The plugin starts its netpool service only for the title named in this file.
  if [ -n "$NETPOOL" ]; then echo "$TITLE" > "$data/netpool"; fi
  # Only this key is given; the emulator fills in the other settings and rewrites the file.
  if [ "$NEO" = 1 ]; then echo '{"General": {"neo_mode": true}}' > "$user/config.json"; fi
  # Plugin flag files (/data/bb_probe/<name>): NAME alone = an empty file, NAME=TEXT = the file holds TEXT
  local f; for f in "${FLAGS[@]}"; do
    if [[ "$f" == *=* ]]; then printf '%s' "${f#*=}" > "$data/${f%%=*}"; else : > "$data/$f"; fi
  done
}
seed_user_dir
# The container may use its whole --memory: that much must be free, and never less than 4 GB.
NEED_KIB=$((MEM_KIB > 4 * 1048576 ? MEM_KIB : 4 * 1048576))
awk -v need="$NEED_KIB" '/MemAvailable/ {exit !($2 >= need)}' /proc/meminfo ||
  { echo "less than $((NEED_KIB / 1024)) MB RAM available (--memory=$MEM, at least 4 GB): stop"; exit 3; }

MOUNTS=(-v "$OUT/user:/work/user" -v "$GAME:/game:ro")
[ -z "$SYSM" ] || MOUNTS+=(-v "$SYSM:/work/user/sys_modules:ro")
i=10; DEPLOYED=()
for p in "${PRX_REAL[@]}"; do
  MOUNTS+=(-v "$p:/work/user/custom_modules/$TITLE/$i-$(basename "$p"):ro"); DEPLOYED+=("$i-$(basename "$p")"); i=$((i + 10))
done
RUNARGS=(-e SHADPS4_GOLDHEN=1 -e "SHADPS4_GOLDHEN_TITLE_ID=$TITLE")
if [ -n "$NETPOOL" ]; then RUNARGS+=(-e "SHADPS4_PHYSHM_POOL_MB=$NETPOOL"); fi
if [ "$GPU" = 1 ]; then
  # Use RADV only: the image has no other hardware Vulkan driver.
  radv_json=/usr/share/vulkan/icd.d/radeon_icd.json
  RUNARGS+=(--device /dev/dri)
  for kv in "VK_ICD_FILENAMES=$radv_json" "VK_DRIVER_FILES=$radv_json" MESA_VK_WSI_DEBUG=sw; do RUNARGS+=(-e "$kv"); done
  # MESA_VK_WSI_DEBUG=sw: Xvfb offers no DRI3, so RADV must present its frames through the CPU copy path.
  # The container process has the host uid but not its groups, and the DRM nodes are open to their group only.
  while read -r gid; do RUNARGS+=(--group-add "$gid"); done \
    < <(find /dev/dri -maxdepth 1 \( -name 'card*' -o -name 'renderD*' \) -printf '%G\n' | sort -nu)
fi

printf 'L2 run %s (%ss) out=%s\n  image %s, game %s, sys_modules %s\n  prx [%s], config %s, gpu %s, netpool %s, neo %s\n  flags [%s], stop hang ok %s, limits %s\n' \
  "$TITLE" "$SECONDS_RUN" "$OUT" "$IMAGE" "$GAME" "${SYSM:-none}" "${DEPLOYED[*]}" "${CONFIG:-none}" "$GPU" \
  "${NETPOOL:-off}" "$NEO" "${FLAGS[*]}" "$STOP_HANG_OK" "${LIMITS[*]}"
echo "NOTE: SHADPS4_GOLDHEN=1 is set. Only the forked image runs plugin_load and the GoldHEN-style hooks; with the"
echo "      pinned upstream image only module_start runs (see tools/pipeline/README.md)."
KILL_AFTER=15
# No --rm: the container is kept until its State.OOMKilled is read, then removed here. It has a name of its own (this
# shell's PID in it), so the EXIT trap removes it also when the script stops before docker run wrote anything back.
CNAME=vcfg-l2-$TITLE-$$; RUNFILE=$OUT/user/l2-run-ms; STARTFILE=$OUT/user/l2-start
rm -f "$RUNFILE" "$STARTFILE"
remove_container() { docker rm -f "$CNAME" >/dev/null 2>&1 || true; }
trap remove_container EXIT
T0=$SECONDS
set +e
# The run time is taken inside the container, around `timeout` only, on the monotonic /proc/uptime clock (a wall clock
# step cannot change it): "<rc> <ms>" in user/l2-run-ms. user/l2-start is touched just before `timeout`: its mtime is
# the start on the clock of the log files' mtimes (the stop signal comes --seconds later).
# shellcheck disable=SC2016  # $1 $2 ... are expanded by the container's sh
docker run --init --name "$CNAME" "${LIMITS[@]}" -u "$(id -u):$(id -g)" -e HOME=/tmp \
  "${RUNARGS[@]}" -w /work "${MOUNTS[@]}" \
  --entrypoint with-xvfb "$IMAGE" \
  sh -c ': > /work/user/l2-start; read -r u0 _ < /proc/uptime
         timeout --signal=INT --kill-after="$2" "$1" /opt/shadps4/shadps4 -g /game/eboot.bin; rc=$?
         read -r u1 _ < /proc/uptime
         echo "$rc $(( (${u1%.*}${u1#*.} - ${u0%.*}${u0#*.}) * 10 ))" > /work/user/l2-run-ms; exit $rc' \
  sh "$SECONDS_RUN" "$KILL_AFTER"
RC=$?
set -e
WALL=$((SECONDS - T0))
OOM=$(docker inspect -f '{{.State.OOMKilled}}' "$CNAME" 2>/dev/null || echo unknown)
remove_container
# --stop-hang-ok needs proof that the game still ran at the stop signal: a deadlock earlier in the run also ends in a
# 137 after the kill grace. The proof is the plugin's boot-<TITLE>.txt (stage lines "<s.ms since the plugin start>
# [t:..] ..."; the plugin writes "STALL SNAPSHOT (<N>s no flip" 4 s and 10 s into a stretch without a flip). It must
# have been written at most LIVE_SLACK s before the stop signal (start mtime + --seconds), and its last stall must have
# begun at most LIVE_SLACK s before it; the file mtime maps the stage clock to the file clock. Prints the reason when
# the proof is missing (exit 1).
LIVE_SLACK=5
stop_hang_proof() {
  local boot=$OUT/user/data/bb_probe/boot-$TITLE.txt
  [ -f "$STARTFILE" ] || { echo "no user/l2-start, the start time is unknown"; return 1; }
  [ -f "$boot" ] || { echo "no boot-$TITLE.txt of the plugin to show the game ran until the stop"; return 1; }
  awk -v stop="$(( $(stat -c %Y "$STARTFILE") + SECONDS_RUN ))" -v mt="$(stat -c %Y "$boot")" -v slack="$LIVE_SLACK" \
      -v f="boot-$TITLE.txt" '
    /^ *[0-9]+\.[0-9][0-9][0-9] \[t:/ { last = $1 + 0; n++ }
    /STALL SNAPSHOT \([0-9]+s no flip/ { i = index($0, "STALL SNAPSHOT ("); stall = $1 - (substr($0, i + 16) + 0); ns++ }
    END {
      if (!n) { printf "%s has no stage line\n", f; exit 1 }
      if (mt < stop - slack) { printf "%s was last written %d s before the stop signal\n", f, stop - mt; exit 1 }
      if (ns && mt - last + stall < stop - slack) {
        printf "the frames stopped about %d s before the stop signal (last STALL SNAPSHOT in %s)\n", stop - (mt - last + stall), f
        exit 1
      }
    }' "$boot"
}
RAN_MS=-1
if [ -s "$RUNFILE" ]; then read -r _ RAN_MS < "$RUNFILE" || RAN_MS=-1; fi
[[ "$RAN_MS" =~ ^[0-9]+$ ]] || RAN_MS=-1
RAN="$((RAN_MS / 1000)).$(printf '%03d' $((RAN_MS < 0 ? 0 : RAN_MS % 1000)))"
[ "$RAN_MS" -ge 0 ] || RAN="unknown"
mkdir -p "$OUT/$TITLE"
cp -f "$OUT"/user/log/*.txt "$OUT/$TITLE/" 2>/dev/null || true
for f in "$OUT"/user/data/bb_probe/*.log "$OUT"/user/data/bb_probe/*.txt; do [ -f "$f" ] && cp -f "$f" "$OUT/$TITLE/"; done
# Only a literal "false" is a run without an OOM kill: "true", an unreadable state (docker inspect failed) or anything
# else is BAD. The exit code cannot clear it: after the stop signal `timeout` returns 124 even when the kernel killed
# the emulator in its stop.
if [ "$OOM" = true ]; then
  VERDICT="BAD: the kernel OOM-killed a process in the container (limits ${LIMITS[*]}) after ${RAN}s"
elif [ "$OOM" != false ]; then
  VERDICT="BAD: the container's OOMKilled state is unknown (docker inspect gave '$OOM'), so an OOM kill cannot be ruled out"
else
  case $RC in
    0) VERDICT="ok: emulator exited by itself";;
    124) VERDICT="ok: stopped at --seconds";;
    137) if [ "$RAN_MS" -ge $((SECONDS_RUN * 1000)) ] && grep -qs 'vk_swapchain.cpp:227' "$OUT/$TITLE"/*.txt; then
           VERDICT="ok: killed after the known vk_swapchain.cpp:227 assert of the stop"
         elif [ "$STOP_HANG_OK" = 1 ] && [ "$RAN_MS" -ge $(((SECONDS_RUN + KILL_AFTER) * 1000)) ]; then
           # The emulator hung in its stop (a known hang of this game, opted in by the job). SIGKILL drops the unflushed
           # log tail, so the assert line can be missing. Only when the game was alive at the stop signal.
           if why=$(stop_hang_proof); then
             VERDICT="ok: hung at the stop signal, killed after the ${KILL_AFTER}s grace (log tail not flushed)"
           else
             VERDICT="BAD: killed after ${RAN}s, not a hang at the stop: $why"
           fi
         else
           VERDICT="BAD: killed after ${RAN}s without the known stop assert"
         fi;;
    *) VERDICT="BAD: abnormal exit after ${RAN}s";;
  esac
fi
echo "$RC $VERDICT" > "$OUT/emulator-exit"
echo "emulator exit $RC after ${RAN}s (wall ${WALL}s, OOMKilled $OOM): $VERDICT"
ls -la "$OUT/$TITLE"
RES=0
if [ -n "$JOB" ]; then
  python3 "$HERE/rules.py" "$JOB" --check-logs "$OUT" --only "$TITLE" || RES=1
fi
case $VERDICT in BAD*) exit 4;; esac
exit $RES
