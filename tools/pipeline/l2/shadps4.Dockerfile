# L2 "PS4 image": toolchain + runtime for shadPS4 (https://github.com/shadps4-emu/shadPS4, GPL-2.0-or-later).
# This file holds NO shadPS4 code: build.sh clones the pinned commit at build time, compiles it in a container with
# CPU/RAM limits, and the `runtime` stage only copies the resulting binary in. Never vendor shadPS4 sources here.
#
#   stage deps     compilers and -dev packages (used by build.sh to compile; no source inside)
#   stage runtime  shared libs + Xvfb + Mesa lavapipe (software Vulkan) + the compiled binary from the build context
ARG UBUNTU=ubuntu:24.04

FROM ${UBUNTU} AS deps
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      ca-certificates git cmake ninja-build build-essential clang-19 clang-tools-19 lld-19 libstdc++-14-dev python3 pkg-config \
      libx11-dev libxext-dev libwayland-dev libdecor-0-dev libxkbcommon-dev libxcursor-dev libxi-dev libxss-dev \
      libxtst-dev libxrandr-dev libxfixes-dev libasound2-dev libpulse-dev libopenal-dev libudev-dev libevdev-dev \
      libssl-dev zlib1g-dev libedit-dev libjack-dev libsndio-dev libvulkan-dev libpng-dev uuid-dev \
 && rm -rf /var/lib/apt/lists/*

FROM ${UBUNTU} AS runtime
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      xvfb xauth mesa-vulkan-drivers libvulkan1 vulkan-tools \
      libx11-6 libxext6 libwayland-client0 libwayland-cursor0 libwayland-egl1 libdecor-0-0 libxkbcommon0 \
      libxcursor1 libxi6 libxss1 libxtst6 libxrandr2 libxfixes3 libasound2t64 libpulse0 libopenal1 libudev1 \
      libevdev2 libssl3t64 zlib1g libedit2 libjack-jackd2-0 libsndio7.0 libpng16-16t64 libuuid1 \
 && rm -rf /var/lib/apt/lists/*
# Software Vulkan only (no host GPU passthrough): lavapipe.
ENV VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.json \
    VK_DRIVER_FILES=/usr/share/vulkan/icd.d/lvp_icd.json
# with-xvfb CMD...: start Xvfb on :99 and run CMD with DISPLAY set. Used instead of xvfb-run, which waits forever
# for the server's ready signal when it runs as the container's main process.
RUN printf '%s\n' '#!/bin/sh' \
      'Xvfb :99 -screen 0 1920x1080x24 -nolisten tcp >/tmp/xvfb.log 2>&1 &' \
      'i=0; while [ ! -e /tmp/.X11-unix/X99 ] && [ $i -lt 50 ]; do sleep 0.2; i=$((i+1)); done' \
      'export DISPLAY=:99' 'exec "$@"' > /usr/local/bin/with-xvfb \
 && chmod +x /usr/local/bin/with-xvfb
ARG SHADPS4_COMMIT=unknown
LABEL org.opencontainers.image.title="vcfg-l2-shadps4" \
      org.opencontainers.image.source="https://github.com/shadps4-emu/shadPS4" \
      org.opencontainers.image.revision="${SHADPS4_COMMIT}" \
      org.opencontainers.image.licenses="GPL-2.0-or-later" \
      vcfg.note="local test image only; contains no game, firmware or module dumps; do not publish"
COPY shadps4 /opt/shadps4/shadps4
COPY SHADPS4_COMMIT /opt/shadps4/SHADPS4_COMMIT
WORKDIR /work
ENTRYPOINT ["/opt/shadps4/shadps4"]
