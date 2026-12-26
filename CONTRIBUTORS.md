# Contributors

VCFG is built by its maintainers and by people who send pull requests. Thank you all!

## Maintainers

- [@Melnikoff07](https://github.com/Melnikoff07)
- [@pavivin](https://github.com/pavivin)

## Code contributors

### [@cicerolp](https://github.com/cicerolp)

Shipped in [v2.36](https://github.com/vcfg-labs/vcfg/releases/tag/v2.36):

- Cheaper mode 8 GPU, motion and warp8 passes ([#15](https://github.com/vcfg-labs/vcfg/pull/15), [#17](https://github.com/vcfg-labs/vcfg/pull/17), [#27](https://github.com/vcfg-labs/vcfg/pull/27))
- Benchmark reference matched to the warp8 shader ([#14](https://github.com/vcfg-labs/vcfg/pull/14))
- Motion history cleared after a scene change ([#18](https://github.com/vcfg-labs/vcfg/pull/18))
- Exact refresh period, shallow flip queue, FPS lock 60 kept, frame trace log ([#19](https://github.com/vcfg-labs/vcfg/pull/19))
- Optional below-30 mode with two generated frames ([#20](https://github.com/vcfg-labs/vcfg/pull/20))
- Optional cuts of the plugin's own CPU work ([#21](https://github.com/vcfg-labs/vcfg/pull/21))
- Docker build for Linux and macOS ([#22](https://github.com/vcfg-labs/vcfg/pull/22))
- Advisor: a recovered memory retry is no longer reported as out of memory ([#23](https://github.com/vcfg-labs/vcfg/pull/23))
- Sound on base PS4 for the CUSA04529 family ([#24](https://github.com/vcfg-labs/vcfg/pull/24))
- CUSA02299 starts with frame generation, without flicker ([#25](https://github.com/vcfg-labs/vcfg/pull/25))
- FG Fast: buffer order, optional pacing file, second generated-frame buffer ([#28](https://github.com/vcfg-labs/vcfg/pull/28), [#30](https://github.com/vcfg-labs/vcfg/pull/30))
- Menu and app show only the options that apply ([#29](https://github.com/vcfg-labs/vcfg/pull/29))

In the [v2.38-beta2](https://github.com/vcfg-labs/vcfg/releases/tag/v2.38-beta2) test version:

- Advisor reads the settled session and reports NO GPU HEADROOM ([#32](https://github.com/vcfg-labs/vcfg/pull/32))
- Sharpness and Enhance AA step down while real frames are late ([#33](https://github.com/vcfg-labs/vcfg/pull/33))
- The generated frame is shown on time when the real frame's work runs long ([#34](https://github.com/vcfg-labs/vcfg/pull/34))
- Big brightness changes are treated as fades ([#35](https://github.com/vcfg-labs/vcfg/pull/35))
- Found the starved frame-pacing monitor on CUSA02299, which led to the general rule ([#31](https://github.com/vcfg-labs/vcfg/pull/31))

### [@dsxmello](https://github.com/dsxmello)

In the v2.38-beta2 test version:

- GPU-synchronized flips for CUSA06381 ([#36](https://github.com/vcfg-labs/vcfg/pull/36))

### [@hug0cruise](https://github.com/hug0cruise)

In the v2.38-beta2 test version:

- CUSA01967 stability: memory given back when it runs out, submit guard, kept boot log, triage tools ([#38](https://github.com/vcfg-labs/vcfg/pull/38))

## How to join

See [how to contribute](docs/CONTRIBUTING.md). When we port a pull request by hand, we credit its author in the release notes and list the work here.
