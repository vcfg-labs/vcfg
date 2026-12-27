#!/bin/bash
# L2: build the local "PS4 image" (shadPS4 at a pinned commit, software Vulkan via lavapipe, Xvfb).
#   build.sh [--smoke-only]
# shadPS4 is GPL-2.0-or-later: it is cloned at build time into a cache dir OUTSIDE this repo and compiled in a
# container with CPU/RAM limits; only the binary goes into the image. Nothing of it is vendored here.
# Optional SHADPS4_SRC=<local checkout of a shadPS4 fork>: it is bind-mounted read-only and built instead of cloning
# (SHADPS4_REPO/SHADPS4_COMMIT are then ignored). The image tag is vcfg-l2-shadps4:fork-<HEAD12>[-dirty] and the
# moving alias is vcfg-l2-shadps4:fork (the default :latest alias is left alone). Submodules must be checked out.
# Env: SHADPS4_REPO, SHADPS4_COMMIT (pin), SHADPS4_SRC, VCFG_L2_CACHE (default ~/.cache/vcfg-pipeline/l2), L2_JOBS (default 2),
#      DOCKER_LIMITS (default "--cpus=3 --memory=6g --memory-swap=6g").
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=${SHADPS4_REPO:-https://github.com/shadps4-emu/shadPS4}
COMMIT=${SHADPS4_COMMIT:-11557f2eb60b3b00712c8887c30852de7615d6df}   # tag v.0.21.0 (2026-10-30)
CACHE=${VCFG_L2_CACHE:-$HOME/.cache/vcfg-pipeline/l2}
JOBS=${L2_JOBS:-2}
case " ${DOCKER_LIMITS:-} " in
  "  ") ;;
  *) case "$DOCKER_LIMITS" in *--memory*) ;; *) echo "DOCKER_LIMITS must contain --memory"; exit 2;; esac
     case "$DOCKER_LIMITS" in *--cpus*) ;; *) echo "DOCKER_LIMITS must contain --cpus"; exit 2;; esac;;
esac
read -r -a LIMITS <<< "${DOCKER_LIMITS:---cpus=3 --memory=6g --memory-swap=6g}"
SRC=${SHADPS4_SRC:-}
KEY=${COMMIT:0:12}; ALIAS=latest
if [ -n "$SRC" ]; then
  [ -d "$SRC" ] || { echo "SHADPS4_SRC is not a directory: $SRC"; exit 2; }
  SRC=$(realpath "$SRC")
  COMMIT=$(git -C "$SRC" rev-parse HEAD) || { echo "SHADPS4_SRC is not a git checkout: $SRC"; exit 2; }
  KEY=fork-${COMMIT:0:12}; ALIAS=fork
  [ -z "$(git -C "$SRC" status --porcelain --untracked-files=no)" ] || KEY=$KEY-dirty
fi
TAG=vcfg-l2-shadps4:$KEY
DEPS=vcfg-l2-deps:${COMMIT:0:12}

avail_gb() { awk '/MemAvailable/ {print int($2/1048576)}' /proc/meminfo; }
need_ram() { local a; a=$(avail_gb); if [ "$a" -lt 4 ]; then echo "L2: only ${a} GB RAM available (< 4 GB): stop"; exit 3; fi; }

smoke() {
  echo "== L2 smoke: $TAG"
  docker run --rm "${LIMITS[@]}" -u "$(id -u):$(id -g)" -e HOME=/tmp --entrypoint cat "$TAG" /opt/shadps4/SHADPS4_COMMIT
  # the emulator binary starts and prints its CLI help (no game, no display needed); ./user is its portable user dir
  docker run --rm "${LIMITS[@]}" -u "$(id -u):$(id -g)" -e HOME=/tmp --entrypoint sh "$TAG" \
    -c 'mkdir -p /tmp/user && cd /tmp && exec /opt/shadps4/shadps4 --help' | head -n 30
  # software Vulkan is visible under Xvfb (what a game boot would use)
  docker run --rm --init "${LIMITS[@]}" -u "$(id -u):$(id -g)" -e HOME=/tmp --entrypoint with-xvfb "$TAG" \
    vulkaninfo --summary 2>/dev/null | grep -E "deviceName|driverName|apiVersion" | head -n 3
}

case "$(git -C "$CACHE" rev-parse --show-toplevel 2>/dev/null || true)" in
  "$(git -C "$HERE" rev-parse --show-toplevel)") echo "VCFG_L2_CACHE must be outside the VCFG repo"; exit 2;;
esac
if [ "${1:-}" = "--smoke-only" ]; then smoke; exit 0; fi

mkdir -p "$CACHE/ctx"
need_ram
echo "== L2 deps image $DEPS"
docker build -q -f "$HERE/shadps4.Dockerfile" --target deps -t "$DEPS" "$HERE" >/dev/null

echo "== L2 ${SRC:+local fork $SRC: }clone + compile shadPS4 $COMMIT in a limited container (jobs=$JOBS)"
need_ram
SRC_MOUNT=()
if [ -n "$SRC" ]; then SRC_MOUNT=(-v "$SRC:/fork-src:ro"); fi
docker run --rm "${LIMITS[@]}" -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$CACHE:/cache" "${SRC_MOUNT[@]}" "$DEPS" bash -euo pipefail -c "
  S=/cache/src-$COMMIT
  if [ -n '$SRC' ]; then S=/fork-src; BUILD=/cache/build-$KEY; else BUILD=/cache/build-$COMMIT; fi
  if [ -z '$SRC' ] && [ ! -d \$S/.git ]; then
    rm -rf \$S; git init -q \$S; git -C \$S remote add origin '$REPO'
    git -C \$S fetch -q --depth 1 origin '$COMMIT'; git -C \$S checkout -q FETCH_HEAD
    git -C \$S submodule update -q --init --recursive --depth 1 --jobs 4
  fi
  if [ -z '$SRC' ]; then test \"\$(git -C \$S rev-parse HEAD)\" = '$COMMIT'; fi
  cmake -S \$S -B \$BUILD -G Ninja -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_C_COMPILER=clang-19 -DCMAKE_CXX_COMPILER=clang++-19 -DCMAKE_CXX_COMPILER_CLANG_SCAN_DEPS=/usr/bin/clang-scan-deps-19 \
    -DCMAKE_EXE_LINKER_FLAGS=-fuse-ld=lld-19 -DCMAKE_INTERPROCEDURAL_OPTIMIZATION=OFF >/cache/configure.log 2>&1 \
    || { tail -n 40 /cache/configure.log; exit 1; }
  cmake --build \$BUILD --parallel $JOBS 2>&1 | tail -n 5
  test -x \$BUILD/shadps4
"
BUILD_DIR=$CACHE/build-$COMMIT; if [ -n "$SRC" ]; then BUILD_DIR=$CACHE/build-$KEY; fi
cp "$BUILD_DIR/shadps4" "$CACHE/ctx/shadps4"
echo "$COMMIT" > "$CACHE/ctx/SHADPS4_COMMIT"
echo "== L2 runtime image $TAG"
docker build -q -f "$HERE/shadps4.Dockerfile" --target runtime --build-arg SHADPS4_COMMIT="$COMMIT" \
  -t "$TAG" -t "vcfg-l2-shadps4:$ALIAS" "$CACHE/ctx" >/dev/null
smoke
