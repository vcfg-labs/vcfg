# Releasing

A push to one of two branches makes a release. The version comes from the `VERSION` file, the tag is `v<version>`.

| Branch | `VERSION` | Result |
|---|---|---|
| `stable` | `X.Y[.Z]-betaN` or `-rcN` | GitHub pre-release and a Discord post |
| `main` | `X.Y[.Z]` | latest GitHub release and a Discord post |

Nothing is released when the tag already exists (a docs-only merge) or when `main` has a test version. The run is green
and its summary says why. A plain version on `stable` without a tag is an error.

## Prepare a version

1. Set `VERSION`.
2. Add the changelog files to `docs/releases/v<version>/`:
   - beta: `CHANGELOG.en.md`. Other languages are optional.
   - stable: `CHANGELOG.<lang>.md` for `ar bn en es fr hi id pt-BR ru zh-CN`. A copy of the English text is refused.
3. Optional: `RELEASE.md` in the same directory, for a better title and a shorter text on the release page:

   ```markdown
   # VCFG v2.39-beta1 (test version): what is new in a few words

   The text of the release page. SHA-256: `{{PKG_SHA256}}`
   ```

   Only the title line: the text is `CHANGELOG.en.md`. No file: the title is `VCFG v<version>`, with `(test version)`
   for a beta. The links to the languages are added on top. `{{PKG_SHA256}}` becomes the hash of the built PKG. Use full
   `https://` links. Discord shows the first 3300 characters, and the language links count.
4. If `launcher/pkg_versions.txt` exists, add a line with the next number.
5. Add the version to the table in `CHANGELOG.md`. The pipeline does not check this.
6. Open a pull request to `stable` or `main`. "Release check" runs the same gate and says what the merge will do.

The merge builds the PKG, runs the tests, makes a draft with the PKG, compares its SHA-256, publishes it and posts to
Discord. The author of the release is `github-actions[bot]`. The pipeline makes no commits and changes no branch: the tag
points to the merged commit. Write contributor lists yourself in `RELEASE.md`.

Keep the workflow files the same on `stable` and `main`: a push runs the files of its own branch.

## Dry run

Actions, Release, Run workflow, keep `dry_run` on. It works on any branch and publishes nothing. The artifacts are `pkg`
and `preview` (`title.txt`, `body.md`, `discord.json`; the release id in it is 0 and the time is absent).
With `dry_run` off, on `stable` or `main`, it does the same as a push.

## When something fails

- **Before the release is public** (gate, build, upload): there is no tag. Fix and push, or use "Re-run failed jobs".
  A draft left by the pipeline is replaced.
- **"There is a draft release made by hand"**: publish or delete that draft, then re-run.
- **Released, but not on Discord**: re-run the failed jobs of that same run. A new push does not announce an old version.
- **Two quick pushes**: GitHub keeps one waiting run per branch and drops the older one. The newest push still releases its
  `VERSION`. A version that existed only in the dropped push is not released.

### The announcement has an unknown result

The commit status `discord/<tag>` allows one post per release. It stays `pending` when the connection broke during the
post, and later runs refuse to post. Look in the Discord channel, then set the status by hand:

```sh
tag=v2.39
sha=$(gh api repos/vcfg-labs/vcfg/commits/$tag -q .sha)
# The post is there: success. The post is not there: failure, then re-run the failed job.
gh api -X POST repos/vcfg-labs/vcfg/statuses/$sha -f context=discord/$tag -f state=failure
```

## Release by hand

Still possible: publish a release in the GitHub web interface and "Announce release on Discord" posts it. The same status
prevents a second post, also when a release is unpublished and published again. If the tag is on an older commit
without `tools/release/`, the workflow of that commit runs instead.

## Tests

`python3 tools/release/test_release.py` (standard library only, no network).
