# L0/L1 test image: the build image plus what tools/tests/*.py need beyond the two gate suites
# (git for the tests that read history with `git show <sha>:<path>`, numpy for the shader/flow reference models,
#  Pillow for the screenshot tests, gcc for test_latency_fifo).
#   docker build -f tools/pipeline/l0/test.Dockerfile -t vcfg-test:l0 tools/pipeline/l0
ARG BASE=vcfg-build:oo054-llvm18
FROM ${BASE}
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends git python3-numpy python3-pil gcc libc6-dev \
 && rm -rf /var/lib/apt/lists/*
