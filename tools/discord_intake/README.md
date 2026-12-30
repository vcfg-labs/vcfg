# Discord intake

Copies new threads of a Discord forum channel into GitHub issues in this repo.
This is the older intake; `tools/daily_triage/` is the current tool. **The repository is public, so `--apply` publishes
the copied text.** A state file from before (`~/.local/state/vcfg-intake/state.json`) holds issue numbers of another
repository: move it away before the first `--apply` or `--react`.
Dry-run by default. Issue text never contains author names or ids; Discord @mentions are removed, `@word` is defanged,
helper-bot attribution (`... by <name>.`), IPv4 addresses and likely console/network/user ids are masked.
Titles are neutral: `[Discord] CUSAxxxxx[,CUSAyyyyy] or no-CUSA, first type tag or 'report', (thread id)`;
the scrubbed thread name goes in the body under "Thread title".
Labels: `source:discord`, `needs-triage`, plus `crash`, `visual-artifacts`, `overlay`, `launcher` from type tags.
Status tags are ignored; threads tagged `Read first` are skipped.
Copied text is also defanged so it cannot create GitHub cross-references (`#12`, `owner/repo#12`, `GH-12`) or pass for
the generated "Console lookup" section (see below).

**Linux/macOS only.** The temporary body file handed to `gh` does not work on Windows. `tools/daily_triage/` reuses the Discord part of this module on Windows; there the permission check of the config file is skipped.

## Setup

1. Create a Discord bot and invite it with View Channel + Read Message History
   (plus Send Messages in Threads if you use `--ack`).
   Enable the Message Content intent in the developer portal.
2. Create `~/.config/vcfg-intake/env`, then `chmod 600` it (the script refuses group/world-readable files):

   ```
   DISCORD_BOT_TOKEN=...
   DISCORD_FORUM_CHANNEL_ID=...
   DISCORD_GUILD_ID=...
   GH_REPO=vcfg-labs/vcfg         # optional, this is the default
   DISCORD_GENERAL_CHANNEL_ID=... # only needed for --general
   ```

   Process environment variables override the file.
3. `gh auth login` with an account that can create issues and labels.

## Usage

```
uv run tools/discord_intake/intake.py                 # dry-run: print the plan
uv run tools/discord_intake/intake.py --apply         # create issues, comments, labels
uv run tools/discord_intake/intake.py --apply --ack   # also reply in each new thread
uv run tools/discord_intake/intake.py --since-days 7 --json
uv run tools/discord_intake/intake.py --react         # dry-run: print planned status reactions
uv run tools/discord_intake/intake.py --apply --react # also set status reactions
```

`--since-days N` only limits discovery of NEW threads (by creation time). Threads that already have an issue in
state are always fetched and synced (new replies become comments), whatever their age.
A failure on one thread is logged with its thread id and the run continues; the exit code is 1 if any thread failed.
`GH_REPO` other than `vcfg-labs/vcfg` is refused.

### Status reactions

`--react` (off by default, it is a public action) sets one bot reaction on the starter message of every thread in
state, after the normal sync and regardless of `--since-days`. Without `--apply` it only prints the planned changes.

| Reaction | Meaning |
| --- | --- |
| 🛠️ | in progress (issue is open) |
| ✅ | done (issue is closed, or skipped with status `done`) |
| 💬 | not a bug or a question (skipped with status `not_bug`) |

Issue states come from one `gh issue list` call. `--skip-status done|not_bug` (default `not_bug`) is stored as `status`
in the skip entries created by `--skip` / `--skip-file`; skip entries without `status` count as `not_bug`.
The bot's current reaction is kept in state as `reaction`; when the wanted one differs, the old reaction is removed
and the new one added. A deleted starter message or an archived thread (the thread is not unarchived) is logged as a
warning and skipped without failing the run.

### Linking duplicate threads

`--link-file PATH` (JSON `{"<thread_id>": target}`) tracks several threads under one issue. `target` is either an
issue number (an existing issue, JSON int > 0) or the id of a primary thread (a digit string) whose issue is created in
the same run or is already in state. A primary must not itself be in the link file. Invalid files abort the run before
any change.

Linked threads never get their own issue. After the normal sync, each linked thread that is not in state yet gets ONE
comment on the target issue: a "Linked Discord thread" header and the same scrubbed report as an issue body (with the
`<!-- discord-thread:ID -->` marker). Then `{"issue": N, "last_message_id": <thread id>}` is saved and the replies are
posted as separate comments by the normal reply sync, advancing `last_message_id` after each one, so a failure resumes
where it stopped. If the target issue already contains the thread's marker (body or comment), the report is not posted
again and replies are re-synced from the start (a rare duplicate reply is accepted). `<!--` and `-->` in Discord text are
defanged, so pasted text cannot fake a marker. A thread already tracked with a different issue (or skipped)
fails without re-linking; an unknown primary fails only that thread.

```
uv run tools/discord_intake/intake.py --link-file links.json          # dry-run: prints "link: thread X -> #N"
uv run tools/discord_intake/intake.py --link-file links.json --apply
```

### Recommended flow

1. Dry-run and write candidates: `uv run tools/discord_intake/intake.py --candidates candidates.json`.
2. Review `candidates.json` (human or LLM): `title_scrubbed`, `starter_scrubbed`, tags, CUSA, reply count.
3. Put false positives in a skip file `{"<thread_id>": "<reason>"}`, or use `--skip ID1,ID2 --reason TEXT`.
   Skips are written to state only with `--apply`; in dry-run they are only printed (and honoured for that run).
   Skipped threads never create issues and their replies are ignored.
4. Apply: `uv run tools/discord_intake/intake.py --skip-file skip.json --apply`.

State (thread -> issue and last message, or `{"skipped": reason}`; plus the `general` cursor entry) lives in `~/.local/state/vcfg-intake/state.json`.
A thread missing from state is first searched in existing issues by the hidden
`<!-- discord-thread:ID -->` marker, so a lost state file does not create duplicates
(history of such a thread is not re-posted).

## #general mode (`--general`)

**Privacy: `--general` sends the whole text of every new #general message (plus replied-to context messages and
attachment file names) to the Claude account of whoever runs it, through the local `claude` CLI. This happens in
dry-run too.** Only bug summaries reach GitHub, but the full chat goes to the model provider. Run it only from an
account and machine meant for this, from a clean directory and a clean Claude config (no personal `~/.claude`
instructions, memory, MCP servers or hooks), because the classification session is fed untrusted chat text.

Reads the plain text channel `DISCORD_GENERAL_CHANNEL_ID` (not a forum) and turns bug reports into issues or comments.
It never posts or reacts in #general, and cannot be combined with `--ack`, `--skip*`, `--link-file`, `--react` or
`--candidates`.

```
uv run tools/discord_intake/intake.py --general                       # dry-run: classify and print the plan
uv run tools/discord_intake/intake.py --general --apply               # write issues, comments, labels, state
uv run tools/discord_intake/intake.py --general --json --claude-model opus
uv run tools/discord_intake/intake.py --general --apply --max-issues 5 --max-comments 10 --max-per-author 2
```

1. Messages after the cursor `general.last_message_id` in the state file are fetched (paginated). The first run (no
   cursor) starts `--since-days` ago. Bot and system messages are skipped.
2. Messages are grouped: reply chains, plus consecutive messages of one author with gaps of 10 minutes or less.
   A message that a group replies to is fetched as context even if it is older than the cursor.
   Attachments are passed as file names only.
3. Groups are classified by the local Claude CLI only, in batches of up to 30 groups:
   `claude -p --output-format json --model <--claude-model, default sonnet> --tools "" --no-session-persistence
   --json-schema <schema>`, prompt on stdin, run in an empty temp dir. Authors are anonymized as U1, U2 in the prompt.
   Each group gets a category (`chat`, `question`, `bug`, `beta_regression`, `feedback`), the games named, and a 1-3
   sentence English summary with games written as GAME1, GAME2 (names are filled in afterwards). Missing or invalid output aborts the run with the
   batch's group ids; nothing is defaulted.
4. Game names map to CUSA ids through `~/.config/vcfg-intake/games.json` (local, never in the repo):

   ```json
   {"some game": "CUSA12345", "sg": "CUSA12345"}
   ```

   Keys are matched after lowercasing and removing spaces and punctuation; a game written as a CUSA id maps to itself.
   A known game is shown as `Name (CUSAxxxxx)`, the name being as the model listed it; a game written as a CUSA id
   shows just the id. An unknown game shows its name alone (CUSA is `no-CUSA` if no game is known) and a warning
   naming it is printed to stderr. GAMEn placeholders are replaced with these labels. As a backstop, a listed name the
   model wrote out directly, and any name from `games.json` it wrote but did not list (whole name, case-insensitive),
   gets ` (CUSAxxxxx)` appended unless one already follows. Author names are replaced with `a user`. The summary is
   scrubbed like issue text.
5. Only `bug` and `beta_regression` groups act on GitHub. For each CUSA with an open issue that has the CUSA in its
   title and label `source:discord` or `source:discord-general`, a comment is added (oldest such issue). The remaining
   CUSAs (or `no-CUSA`) get one new issue: `[Discord #general] <CUSA list or no-CUSA> <bug|beta-regression> (<first
   message id>)`, labels `source:discord-general`, `needs-triage`, plus `beta-regression`. Body and comment hold only
   the summary, category, CUSA, the Discord message link and the marker `<!-- discord-msg:<first message id> -->`;
   raw message text and nicknames are never copied (game names appear only with their CUSA id when known). Other categories are only counted.
6. Dedupe: processed message ids are stored in `general.messages` (`{message id: issue}`) and skipped; before
   creating, issues are searched for the marker (found = adopted), and a comment is skipped if the issue already
   holds the marker.
7. Caps per run: `--max-issues` (default 10 new issues), `--max-comments` (default 30 comments) and
   `--max-per-author` (default 3 issues+comments for groups started by one author). A group that would pass a cap is
   skipped whole (nothing written) and printed as `skipped (cap)`; after a run-wide cap is hit, all later bug groups
   are skipped. A cap only skips a group when something was already counted against it in this run: a group that
   alone needs more comments than `--max-comments` or `--max-per-author` allows is cut to the cap when it comes
   first, the extra comments are dropped for good (`dropped (cap)`) and the cursor moves past it, so no group waits
   forever. A cap of 0 skips everything it covers. Dry-run applies the same caps, so the plan shows what would be
   skipped.
8. With `--apply` the cursor advances to the newest fetched message. If a group fails or is skipped by a cap, the
   cursor stops just before the oldest such group, so the next run picks it up (done messages are not repeated); a
   failure makes the exit code 1, a cap skip does not. Dry-run still calls Claude but writes nothing to GitHub or state.

`--json` prints every group with `category`, `cusa`, `summary` and `action`, plus `counts` per category.

Console ids: the launcher shows `VCFG ID: A1B2C3D4` (8 hex, case and spacing flexible, a 9-hex string does not match). Ids are extracted locally from the raw text of forum threads (title, starter, replies) and of `--general` groups, upper-cased and deduped. When found, the issue body gets a `### Console lookup` section with one `python3 tools/telemetry_server/lookup.py --cid <ID> --cusa <CUSA>` line per id and CUSA (`--cusa` is left out for no-CUSA) and the note "Run on the telemetry VPS". A later reply or group that brings a new id adds the same section in a comment; ids already posted (tracked as `console_ids` in the state file) are not repeated. The section is built outside `scrub()`, so the ids stay. A command line is written only for an id that fully matches 8 hex digits and a CUSA that fully matches `CUSA` + 5 digits; otherwise the section only says the id was not valid. In copied Discord text and LLM summaries, lines that look like the lookup command or its "telemetry VPS" note are replaced by `[line removed: looked like a console lookup command]`, and code fences and headings are shown literally, so only the generated section is a command block. `--json` shows `console_ids` per created thread and per group.

Tests: `uv run --with pytest pytest tools/discord_intake -q`
