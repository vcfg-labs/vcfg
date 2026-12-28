# VCFG local test pipeline

A layered pipeline that catches regressions as cheaply as possible, before a build reaches the console.

```
 +-----------------+   +-----------------+   +------------------+
 | L0  replay      |-->| L1  DM model    |-->| L2  shadPS4      |
 | tools/tests/*.py|   | dm_model_*.py   |   | pinned image,    |
 | trace replay,   |   | --open-bugs     |   | our .prx loaded, |
 | known-fail      |   | XFAIL / XPASS   |   | logs asserted    |
 | baseline        |   |                 |   | jobs l2/jobs/    |
 +-----------------+   +-----------------+   +------------------+
```

All levels run in Docker on Linux. A run on a real console comes after them; the maintainers do it before a release.

Entry point: `tools/pipeline/run.sh L0|L1|L2|all`. `all` runs the levels in order and stops at the first
failing level. Each run prints a summary table:

```
level  result  pass  known-fail  fixed  skip  fail  xfail  xpass  secs  note
```

Work copies, logs and results go to `~/.cache/vcfg-pipeline/work/<time>/` (override with `VCFG_PIPELINE_WORK`;
it must be outside the repo). Every container runs with `--cpus=2 --memory=4g --memory-swap=4g` (override with
`DOCKER_LIMITS`; it must contain `--memory` and `--cpus`, else the script exits with an error); the L2 jobs use
their own per-job memory unless `DOCKER_LIMITS` is set (L2 below). The `docker build` steps
(L0 test image, L2 images) run without limits: BuildKit does not support `--memory`/`--cpus`. The scripts stop when less than 4 GB RAM is available.

## L0: replay and unit tests

`run.sh L0` builds `vcfg-test:l0` (the `vcfg-build:oo054-llvm18` image plus git and numpy, `l0/test.Dockerfile`) if
it is missing. It then runs every `tools/tests/test_*.py` through `pytests.py`. The tests need git history
(`git show <sha>:path`) and write `config.json`, so they run on a disposable copy: a local clone of the repo with
the current working tree synced on top. `llvm_bin` points at `tools/docker-build/shim/host` (Linux retarget of the
test bitcode). The `shim/msvc` variants (`name@msvc`) of the gate tests `test_lowmem_valve` and
`test_real_traces` are listed in `l0/windows_only.txt`, so they are SKIP here.

Each result is classified against `l0/baseline.txt`:

| status     | meaning                                              | stops the pipeline |
|------------|------------------------------------------------------|--------------------|
| PASS       | exit 0, not in the baseline                          | no                 |
| KNOWN-FAIL | fails and is listed in the baseline                  | no                 |
| FIXED      | passes but is listed: remove its baseline line       | no                 |
| SKIP       | listed in `l0/windows_only.txt`: not run             | no                 |
| FAIL       | fails and is not listed                              | yes                |

The baseline records the failures that exist on beta16, each with a cause comment. The first section holds
tests that were repaired on Windows and have not run in the image since; the second holds tests that fail for environment reasons (Windows paths, the MSVC CRT, PIL,
missing commits) or are stale. SKIP marks a test that can only run on Windows (it needs the MSVC CRT or a Windows LLVM path). The decision comes
only from the explicit list `l0/windows_only.txt` (`<test>[@msvc]  # reason`, passed as `--windows-only`), never from
failure text. A listed test is not run, is not in the baseline and does not stop the pipeline. Run it on Windows.
Add a line only for a test that cannot run on Linux by design.

A KNOWN-FAIL is a debt, not a pass: fix the test or the code and delete the line.

`l0/baseline.txt` is a Linux list: it holds the `test_update_*` tests as known failures, so this pipeline does not
replace the full Windows run before a release.

A gate trace that passes on an assumed figure (for example `CUSA11456_0x13cc00000_cfg_s2_r1`, assumed `flex_avail`) is
listed in `l0/assumed_traces.txt` (or has `"assumed": true` in `real_traces.json`). `pytests.py` prints an
`ASSUMED INPUT` line and the L0 summary note repeats it.

## L1: DM-model slot

`run.sh L1` runs every `tools/tests/dm_model_*.py` and `test_real_traces.py --open-bugs` in the test container.
They are pure Python except the open-bug run, which builds the C trace sim. When the slot is empty, L1 reports
`SKIP` and does not stop the pipeline.

`tools/tests/dm_model.py` is a small Python model of the DirectMemory pool and the plugin's DM decisions. It
follows the C sim in `test_real_traces.py`:

- the kernel places first fit, at the lowest aligned address;
- plugin_load places the low pre-occupied block, the display reserve at the top, and the GPU and work blocks;
- game allocations go through the valve steps: yield, relocate, shrink 32 -> 8 MB, arena shave (real or
  tail-only), release, and the shave_mode 2 late 8 MB claim;
- RegisterBuffers places the display buffers top first, with the CUSA11456 family early-reg deferral.

The model leaves out FlexibleMemory limits, the pcopy second buffer, the audio_fix pre-shave and the frame-120 late
path. The model file is a library, not a test.

- `dm_model_calibrate.py` replays every trace in `real_traces.json` and `real_traces_open_bugs.json` and compares
  the model with the field. It prints three match rates:
  - result: success or ENOMEM, in a free run;
  - address: a one-step prediction, where the model is reset to the field layout after each step;
  - boot layout: free-run addresses of the flips == 0 allocs. This is the layout-shift check.

  It also lists every mismatch with a reason, the shave tails (a sub-2MB free block next to a real shave) and the
  open-bug allocs. The accepted mismatches are in `dm_model_known_mismatches.json`. The test fails on a new
  result mismatch, or when a trace has more address mismatches than that file allows. If there are fewer, it
  prints `IMPROVED`. After a deliberate model change, run `dm_model_calibrate.py --update` and review the diff.
- `dm_model_rules_test.py` checks layout rules on the model:
  - CUSA13323 s1r1 crashes without the deferral and does not crash with it;
  - the Pro synth trace does not defer.

  Open rules print `XFAIL`. Bug 4b is one: the model does not reproduce the CUSA10237 small runtime ENOMEMs yet.
  Rules with no trace data print `TODO` with the log data they need. Bug 5, shave tails, is one.

A line that starts with `XFAIL` is a known open bug that still fails. A line that starts with `XPASS` is an open
bug that now passes. Both are counted in their own columns and do not gate the level. `run.sh L1` names every XPASS
key in the summary note as `XPASS (...)`. An XPASS means the fix works or the sim does not reproduce the bug. Before
you move a trace, disable the fix and run L1 again: the trace must then XFAIL. Move a fixed open-bug trace into
`real_traces.json` as a normal assertion. Turn a fixed open rule into a gating `check`.

## L2: shadPS4 image

`l2/build.sh` builds `vcfg-l2-shadps4:<commit12>` from a pinned shadPS4 commit (default tag v.0.21.0,
`11557f2eb60b`). Only the Dockerfile and the script live in this repo. The source is cloned at build time into a
cache outside the repo (`VCFG_L2_CACHE`, default `~/.cache/vcfg-pipeline/l2`) and compiled with clang-19 inside a
limited container (`L2_JOBS`, default 2). The runtime image holds only the binary, Xvfb and Mesa lavapipe
(software Vulkan). `build.sh --smoke-only` checks an existing image: it prints the commit, runs
`shadps4 --help` and `vulkaninfo --summary` under Xvfb.

`run.sh L2` runs the L2 jobs (below) when the fork image exists; otherwise it builds the pinned image when it is
missing and runs the smoke check.

`l2/run_game.sh` boots a title with our plugin:

```
l2/run_game.sh --game /path/to/CUSAxxxxx --sys-modules /path/to/sys_modules \
               --prx build/classic/vcfg_classic.prx --title CUSAxxxxx --seconds 300 \
               [--assert-job <job>.json]
```

The game, the sys_modules and the .prx are mounted read-only. The .prx is mounted as
`user/custom_modules/<title>/vcfg.prx`. The emulator log and `/data/bb_probe/*.log` are copied to `--out`.
`--assert-job` applies the rules of a job (`l2/rules.py`) to them.

Several `--prx` may be given; they are deployed in the given order as `custom_modules/<title>/NN-<basename>`
(10, 20, ...), for example `--prx vcfg_classic.prx --prx vcfg.prx`. `--sys-modules` is optional (a homebrew ELF
needs none). The run sets `SHADPS4_GOLDHEN=1` and `SHADPS4_GOLDHEN_TITLE_ID=<title>`; only a GoldHEN-aware emulator
build reads them.

Using a local fork instead of the pinned upstream: `SHADPS4_SRC=<checkout> l2/build.sh` bind-mounts that checkout
read-only, builds it in the same limited container and tags the image `vcfg-l2-shadps4:fork-<HEAD12>[-dirty]` plus
`vcfg-l2-shadps4:fork`. Boot with `run_game.sh --image vcfg-l2-shadps4:fork ...`. The fork stays outside this repo,
only its binary goes into the image, and nothing of it is copied here.

### Fork state and L2 jobs

The jobs need an emulator that behaves like a console with GoldHEN. Upstream shadPS4 does not; the maintainers use a GPL
fork that is not published yet. Without it `run.sh L2` builds the pinned upstream image and runs the smoke check only.

The fork boots homebrew and game dumps with both plugins: it loads every
.prx in `custom_modules/<title>/` in name order and calls `plugin_load`, answers the GoldHEN SDK syscalls
(500/629/630) with the title id, routes guest-imported HLE functions through patchable thunks (our hooks work), and
can create the netpool physhm pool. Frame generation runs only on a real GPU (`--gpu`, AMD/RADV); llvmpipe cannot
give the FG buffers. L2 is not an authority on DirectMemory layout (L1 and a console are).

`run_game.sh` options beyond the above: `--config <ini>` (copied to `user/data/bb_probe/config-<title>.ini`),
`--gpu` (host GPU via `/dev/dri`, Mesa RADV, software present path under Xvfb), `--netpool <MB>` (4/8/16/24/32:
the fork's pool for the plugin's netpool service), `--neo` (PS4 Pro mode: `user/config.json` `General.neo_mode`;
the game sees Pro only when its param.sfo declares Pro support), `--flag NAME[=TEXT]` (repeatable: creates the flag
file `user/data/bb_probe/NAME`, empty or holding TEXT; NAME is a-z, 0-9, `_`). `--prx` may be left out for a run
without plugin. At `plugin_load` the classic plugin writes one `FLAG <name>=<value> read` line to `boot-<title>.txt` for each
of these nine flag files that is present: `np720`, `np_slim`, `avail_need`, `ring_auto`, `ring_prefer`, `classic_lean`,
`gov_depth`, `oom_adapt`, `scan_tail` (value: the file's first line, at most 15 characters, `(empty)` for an empty
file). Other flag files get no `FLAG` line. Eight of the nine are off without their file. `oom_adapt` is on by default:
its boot line is `oom_adapt: ON (default)`, or `oom_adapt: OFF` when the file's first line starts with `0`. `valve_flex` (work block from FlexibleMemory
after the memory valve) is opt-in the same way and has no `FLAG` line.

`run.sh L2` uses the image `$L2_IMAGE` (default `vcfg-l2-shadps4:fork`) and runs `l2/run_jobs.py` on every
`l2/jobs/*.json`. A job has one title, `prx` and `assert` (the rules are evaluated by `l2/rules.py`)
plus an `l2` block (`game`, `sys_modules`, `seconds`, `gpu`, `netpool`, `neo`, `flags`: a list of `NAME[=TEXT]`
passed as `--flag` each, `stop_hang_ok`: true passes `--stop-hang-ok`, `memory`: the container memory the job needs,
default `6g`). Each job ends PASS, FAIL or SKIP;
any FAIL fails the level, and a level where no job ran is SKIP, not PASS. An emulator exit other than 0, 124 (stopped
at `seconds`), 137 with the known `vk_swapchain.cpp:227` stop assert after the full run, or (only for a job with
`stop_hang_ok`) 137 after the full run plus the 15 s kill grace (the emulator hung in its stop; SIGKILL cuts the
unflushed log tail) when the plugin's `boot-<TITLE>.txt` shows the game alive at the stop signal (written within 5 s
of it, and its last `STALL SNAPSHOT` stretch without a flip began at most 5 s before it; else a deadlock earlier in
the run would pass) is a FAIL (`run_game.sh` exit 4, verdict in `<out>/emulator-exit`). The run time is measured inside
the container around `timeout`, without the docker start and teardown. A container the kernel OOM-killed
(`docker inspect` `State.OOMKilled`, read before `run_game.sh` removes the container) is a FAIL whatever the exit
code. `stop_hang_ok` is for a game that is known to hang in its stop.
Inputs stay outside the repo:

- `VCFG_L2_INPUTS` (default `~/.cache/vcfg-l2-fork`): `sample/game`, `gnmdummy/game`, `scanout/game` (homebrew), `dumps/<CUSA>`;
  build `scanout` with `make -C tools/pipeline/l2/homebrew/scanout OO_PS4_TOOLCHAIN=<dir> OUT=$VCFG_L2_INPUTS/scanout`;
- `VCFG_L2_TREE` (default this repo): the plugin tree with `build/vcfg/vcfg.prx`, `build/classic/vcfg_classic.prx`;
- `VCFG_L2_PRX_VCFG`, `VCFG_L2_PRX_CLASSIC`: one .prx file instead.

A job whose game, .prx or GPU is missing is SKIP with the reason. Memory: without `DOCKER_LIMITS` each job runs with
`--cpus=3 --memory=<l2.memory> --memory-swap=<l2.memory>` (default `6g`, as `run_game.sh`); `sample-noprx` sets
`"memory": "8g"` and `gnmdummy-vcfg-fg1` (`--gpu`) `"memory": "10g"` (at 8g the kernel OOM-kills its emulator, about
8 GB shmem, near the stop). With `DOCKER_LIMITS` set (`run.sh L2` passes only the user's own value, not the L0
default), those limits are used for every job, and a job whose `memory` is above its `--memory` (`--memory=X` or
`--memory X`, read the same way by `run.sh`, `run_jobs.py` and `run_game.sh`) is SKIP with the reason. `run_game.sh`
stops (exit 3, the job is BLOCKED) when less RAM is available than the container's `--memory`, at least 4 GB. Example:

```
L2_IMAGE=vcfg-l2-fork:latest VCFG_L2_TREE=$TREE VCFG_L2_PRX_VCFG=$TREE/build-0006/vcfg/vcfg.prx tools/pipeline/run.sh L2
python3 tools/pipeline/l2/run_jobs.py --image vcfg-l2-fork:latest --only gnmdummy-vcfg-fg1   # one job
```

| job                  | title     | checks                                                                   |
|----------------------|-----------|--------------------------------------------------------------------------|
| sample-noprx         | CUSA00000 | no plugin: `SAMPLE frame 120`, no crash                                  |
| scanout-memory       | CUSA00002 | no plugin: the emulator refuses display buffers that a PS4 refuses (pool, direct + flexible: 0x80290013; address and physical address not equal modulo 64 KB: 0x80290015) and takes the others |
| sample-classic-vcfg  | CUSA00000 | both `plugin_load = 0x0`, duplicate skipped, frame 120                   |
| gnmdummy-vcfg-fg1    | CUSA00001 | `--gpu`, framegen=1: `gpu_init: ok`, `FG activated`, 300 clean flips     |

## Dumps and GPL

- Game, firmware and system module dumps never go into a Docker image, this repo or any pipeline artifact.
  `run_game.sh` mounts them read-only from where you keep them, refuses paths inside the repo and
  writes its output outside the repo. Do not attach emulator user directories or core files from such runs to
  issues; share the log lines.
- shadPS4 is GPL-2.0. This MIT repo holds only `l2/shadps4.Dockerfile` and `l2/build.sh`, which clone the source
  at build time. Never copy shadPS4 source or patches into this repo. Emulator patches (loader, thunks,
  syscall trap) are derivative work and live in a separate GPL fork; `build.sh` builds it through
  `SHADPS4_REPO` and `SHADPS4_COMMIT`.

## Calibration loop

The pipeline is only as good as its rules. When a lower level passes but a higher level or a beta fails ("image
OK but the console or the beta failed"):

1. Take the failing log from the console or the beta report (CUSA id, klog or probe log).
2. Find the earliest level that could have seen it:
   - a deterministic decision of the plugin (budget, valve, DM placement): add a trace to the
     `test_real_traces` corpus or a new `dm_model_*` test that prints `XFAIL` until the fix lands (L1);
   - a crash or hang that shows in emulator or console logs: add a rule to an L2 job and run it on the
     logs (`l2/rules.py <job> --check-logs <dir>`).
3. Check that the new rule or trace fails on the bad build and passes on the fixed one.
4. When the fix lands, the `XFAIL` becomes `XPASS`; turn it into a normal assertion.

## Importing field traces

`tools/import_traces.py <log dirs> [--apply] [--report PATH]` turns tester logs into `real_traces.json` entries. It
reuses the `triage_logs.py` extractor but never reads or merges the target file (the `--export-traces` path replaces an
existing key with a longer trace). Default is a dry run. Each trace gets one verdict:

| reason        | meaning                                                                                     |
|---------------|---------------------------------------------------------------------------------------------|
| duplicate     | the exact `trace_key` is in `real_traces.json` or `real_traces_open_bugs.json`; existing entries never change, a richer new trace is only reported |
| passive       | the boot section says `passive state` / `hooks only observe`: the plugin held no memory, so a replay proves nothing (decided per boot section, not per log) |
| held_out      | listed in `HELD_OUT` in `tools/import_traces.py` with an evidence-based cause, so a later run does not import it again |
| thin          | fewer than 3 successful game allocs, or no `reg_buffers` event: passes trivially, listed in the report as needing a better log |
| replay_failed | the single-trace C sim replay fails (the report quotes the assert)                          |
| ok            | appended at the end of the file                                                             |

The `address` entries of `tools/tests/dm_model_known_mismatches.json` are plain counts of a loose one-step metric (a trace passes while its count does not grow); they carry no cause. Only the `result` entries have a one-line cause each, and `dm_model_calibrate.py --update` keeps that text for keys that still mismatch.

A second `--apply` on the same logs adds nothing. The replay needs `config.json` and the clang/lli shim, so run it in
the test container with the repo mounted at the path `config.json` names (`llvm_bin`), the logs read-only:

```
docker run --rm --cpus=2 --memory=4g --memory-swap=4g -u $(id -u):$(id -g) -e HOME=/tmp -v $PWD:$PWD -w $PWD \
  -v <logs>:/logs:ro vcfg-test:l0 python3 -s tools/import_traces.py /logs/server-* --report /tmp/report.md
```

A missing compiler or `config.json` aborts with `replay setup error` instead of counting as a failed replay. After
`--apply`, run `run.sh L0` and `L1`; new `dm_model_calibrate.py` mismatches need a one-line cause each before `--update`.
