# Daily triage

Once a day, or every few hours, this tool reads the new messages, issues and server reports, lets Claude analyse them, updates a plan for
the next beta, and answers the users. It runs on your own computer, on Windows or Linux.

One run does this:

1. **Collect.** Discord (all text and forum channels of the server that the bot can read) and GitHub issues of the
   public repository. When there is nothing new, the run stops here: no reports, no analysis.
2. **Pick reports.** A small model (`claude -p --model haiku`, no tools) reads the new messages. It names the games
   with a crash, lag or other defect, as CUSA ids, and the log ids that users quote. The tool downloads by SFTP the
   quoted logs, the 2 newest beta archives of each known user who wrote (see `users.json` below) and the 3 newest
   crash reports of each named game. Other reports stay on the server.
3. **Group.** Crashes are grouped by signal, thread, place in the module and Title ID (CUSAxxxxx).
4. **Analyse.** `claude -p` reads the collected data and this repository. It writes only into the folder of the run.
5. **Plan.** The next-beta plan is updated: new, still open, fixed.
6. **Post.** A normal Python script checks every answer and posts it. Claude itself cannot post.

## What it never does

- It never changes code, commits, pushes, merges or makes a release. Bugs only go into the plan.
- It never writes to the server and never opens a shell there. It only lists and downloads files.
- It never runs a downloaded file.
- It never pings anybody.
- It never writes twice in one thread before the user has answered.

## Install

### 1. Programs

You need:

- Python 3.11 or newer. On Windows use the installer from [python.org](https://www.python.org/downloads/), not the
  Microsoft Store version: the timer needs `pythonw.exe` next to `python.exe`.
- git, and a **separate clone** of this repository only for this tool. Leave it on `main` and do not work in it:
  Claude reads the files that are there, so half-finished work would give wrong answers.
- [GitHub CLI](https://cli.github.com/) (`gh`)
- [Claude Code](https://claude.com/claude-code)
- OpenSSH `sftp`. Windows 10 and 11 have it: Settings, Optional features, OpenSSH Client.

No Python packages are needed. On Linux write `python3` where this page says `python`.

### 2. Log in

```
gh auth login
claude
```

Use your own accounts. Start `claude` once, log in, and close it.

### 3. Discord bot

1. Open the Discord developer portal and create your own application with a bot.
2. Switch on **Message Content Intent** on the Bot page. Without it all messages are empty.
3. Invite the bot to our server. It needs: View Channels, Read Message History, Send Messages,
   Send Messages in Threads, Add Reactions. Give it nothing else.
4. Keep the bot token for step 5.

### 4. SFTP key

1. Make your own key: `ssh-keygen -t ed25519 -f <path of the new key>`.
2. Send only the `.pub` file to the maintainer. Ask for the server address and the user name. Never put them in this repository.
3. Connect once by hand: `sftp -P <port> -i <path of the key> <user>@<address>`. Compare the host key with the one
   the maintainer gives you, answer `yes`, then type `bye`. The tool refuses a server that it does not know.

A timer cannot type a passphrase. Use a key without one, or run an ssh-agent.

### 5. Config

The config folder is outside the repository:

- Linux: `~/.config/vcfg-daily-triage/`
- Windows: `%APPDATA%\vcfg-daily-triage\`

Create it first: it does not exist yet. Save all files in it as UTF-8. On Windows switch on "File name extensions"
in the Explorer. Otherwise a file can get a hidden second ending such as `config.env.txt`. The tool then says so.

1. Copy `tools/daily_triage/config.example` to `config.env` in that folder. Fill in the values.
   All secrets live only in this file. Put the ids of channels that must not be read or answered (rules,
   releases, off-topic) in `DISCORD_EXCLUDE_CHANNEL_IDS`. Announcement channels are always left out, and so
   are the rules and community updates channels that the server settings name. `doctor` lists these two.
2. On Linux run `chmod 600 config.env`. The tool refuses a file that others can read.
3. Put the Discord ids of all maintainers **and of our other bots** in `MAINTAINER_DISCORD_IDS`.
   The tool does not answer when one of them wrote last. Put the GitHub logins in `MAINTAINER_GITHUB_LOGINS`.
   Nothing is posted while one of the two lists is empty.
4. Create `blocklist.txt` in the same folder. Write one name per line. A reply with such a name is not posted.
   Put real names there, and other names that must not appear in public. Nothing is posted while this file is missing.

### 6. Check

```
python tools/daily_triage/daily.py doctor
```

It checks the config, the repository, Discord, SFTP, gh and claude. It prints no secrets. Fix every line that starts
with `FAIL`. When git says "dubious ownership", the clone belongs to another user: clone it again as yourself.

### 7. First dry run

```
python tools/daily_triage/daily.py run --dry-run
```

This posts nothing. Then run `python tools/daily_triage/daily.py status` to see the data folder. Read there:

- `report.md`: what was found, and every answer that would be posted
- `plan.md`: the plan for the next beta

The first run is always a dry run, even when posting is on. The dry runs do not move the read positions, so the first
real run would read back to `FIRST_RUN_DAYS`. To start it at the last day instead:

```
python tools/daily_triage/daily.py run --since-hours 24
```

Every later run reads from where the last finished run stopped.

### 8. Switch posting on

Set `POSTING=on` in `config.env`. From the next run on, answers are posted **without asking you**.

### 9. Timer

```
python tools/daily_triage/daily.py install --time 09:30
python tools/daily_triage/daily.py install --every-hours 3
```

The first line runs once a day, the second one every 3 hours. Use one of them; a new `install` replaces the old timer.

- `--every-hours N` takes 1 to 23. On Linux the runs are at minute 30 of the hours 0, N, 2N and so on (plus up to
  5 minutes), so when 24 is not a multiple of N the gap over midnight is shorter. On Windows the task repeats every N
  hours, counted from 00:30.
- Two runs never overlap: a run holds a lock file in the data folder, and a second one stops at once. The timers also
  do not start a task that is still running.
- Every run with new messages calls `claude -p` with your subscription login and uses part of its usage limits.
  More runs use more.
- `install --print` shows what would be installed and changes nothing.
- The computer must be on and awake. When it was off or asleep at that time, the run starts later. Do not let it go to
  sleep during a run, which can take more than an hour.
- Windows: the task runs only while you are logged in and the network is up. It shows no window. When Windows
  reports the task as failed, it tries again after 15 minutes, three times at most.
- `install` stops when git, gh, claude or sftp is not found. It saves `PATH`, `CLAUDE_CONFIG_DIR` and `VCFG_DAILY_*`
  for the timer.
- Linux: the timer is a systemd user timer and runs only while you are logged in. A missed run starts after the next
  login. With an encrypted home folder do not use lingering: the files are not there before login.
- Run `install` again after you move the repository, update Python, change `PATH` or change `CLAUDE_TIMEOUT_MIN`.

Run `git pull` from time to time. The tool does not update the repository. The report shows which commit was read.

## Stop it

| You want to | Do this |
|---|---|
| Stop posting now, also in the middle of a run | `python tools/daily_triage/daily.py stop` |
| Continue after that | `python tools/daily_triage/daily.py resume` |
| Post nothing, but keep the reports and the plan | `POSTING=off` |
| Stop the timer | `python tools/daily_triage/daily.py uninstall` |

`stop` creates an empty file named `STOP` in the config folder. You can also create it by hand. `stop`, `STOP.txt` and
so on work too.

## When something failed

`report.md` then starts with `FAILED` or `FAILED IN PART` and the reasons, and the command ends with an exit code that
is not 0 (3 when only a part failed). What worked is kept. The next run continues with the rest and does not post an
answer twice.

## Rules for posts

The script checks these rules. Claude cannot change them.

- Only threads, issues and channels of this run. One answer in each. One combined message for each channel.
- No second answer until the author of the thread or issue has written again.
- No answer in a locked thread. When somebody wrote after the collection, the answer waits for the next run.
- At most `MAX_REPLIES` answers in a run. Discord answers have at most 1500 characters, GitHub answers 3000.
- An answer is not posted when it holds a mention, an e-mail or IP address, a token, the server address, a local path,
  a source file name, a console id, a name from the blocklist, a code block or a link outside our public pages.
  Use `ALLOWED_LINKS` to allow more links.
- A blocked answer is written again on the next run, three times at most. The report shows the reason.
- Only threads of the bug-reports forum get marks.
- A check mark on a thread needs proof: the author wrote that it works, or the notes of a **full release** name the fix.
  A beta is no proof. Everything else gets the "in progress" mark.
- An issue is closed with "feel free to reopen if it happens again" when all of this is true: it has a waiting label such
  as `needs-info`, the last comment is a question that this tool posted, and 14 days have passed. Issues that we
  confirmed stay open. When the user answers, `needs-info` is removed.
- After three failed posts in a run the posting stops. The next run continues.

If the computer crashes in the middle of a post, the next run first looks whether the message is there.

## Files

`status` shows the data folder. It is `~/.local/share/vcfg-daily-triage/` on Linux and
`%LOCALAPPDATA%\vcfg-daily-triage\` on Windows.

| File | What it is |
|---|---|
| `report.md`, `plan.md` | The newest report and plan |
| `daily.log` | Log of all runs, without secrets |
| `runs/<time>/` | Everything of one run. Deleted after `KEEP_DAYS` days |
| `state.json`, `sftp.json` | What was read and posted. Do not delete them |
| `users.json` | What the tool knows of each person, by Discord id or GitHub login: VCFG ids, log ids and games from the logs they quoted, and their setup answers (loader, GoldHEN version, browser or Blu-ray). On Linux only you can read it |

The run folders hold chat texts and user logs. Do not share them and do not commit them.

`users.json` grows like this: when a user quotes a log id and the tool reads that report, it links the user to the
VCFG ids, the log id and the game of the report. When that user writes again, the run also downloads the newest beta
archives of those VCFG ids. Claude sees this memory only under the labels of the run (U1, U2, ...), with log ids,
games and setup answers, never with a Discord id or a VCFG id, so it does not ask twice for the same setup. It writes
the setup answers that people gave into `output/users.json`; a live run keeps them, after a strict check. Setup answers
are forgotten after 30 days, a person after 180 days without a message.

## Limits

- One run reads at most `MAX_CHANNELS` text channels with new messages, `MAX_CHANNEL_MESSAGES` messages in each of
  them, and `MAX_THREADS` threads. The rest waits for the next run.
- In text channels only **active** public threads are read; archived and private threads there are not.
- A thread where a maintainer (a person of `MAINTAINER_DISCORD_IDS`, not a bot) wrote in the last 7 days gets no
  answer: the maintainer is handling it. In a channel, Claude leaves out every question that a maintainer replied to.
- A channel that the bot can read but cannot write in gets no answer: the reply is `skipped` in the report and is tried
  again only after new messages. Put such a channel in `DISCORD_EXCLUDE_CHANNEL_IDS` to save the work.

A run downloads only the reports that the new messages need: first the logs quoted in a thread, channel or issue,
then the 2 newest beta archives of each known user who wrote, then the 3 newest crash reports of each game that the first pass names (at most 10 games). It downloads at most
`MAX_REPORT_FILES` files and `MAX_REPORT_MB` megabytes, and no file over `MAX_FILE_MB`. A run without new messages
downloads nothing and does not call the analysis. When the first pass fails or gives a wrong answer, the tool uses
only the log ids and CUSA ids that it finds in the text itself. A run lists only the server folders that changed. On
the first run it leaves out folders older than `FIRST_RUN_DAYS` days. All archives of a run together may unpack to
500 MB. A damaged file is named in the report and does not stop the run.

The tool reads `.txt`, `.log` and `.zip` files attached to Discord messages. It does not read:

- pictures, videos and other files on Discord
- files linked in GitHub issues
- pull requests, Discussions and private security reports on GitHub

The tool never uses an API key: `ANTHROPIC_API_KEY` is not passed to Claude, and `doctor` fails while it is set.
`CLAUDE_MAX_USD` is a size limit, compared with Claude Code's own cost estimate; nothing is charged. Claude stops at
that limit or after `CLAUDE_TIMEOUT_MIN` minutes. Then nothing is posted, and the next run reads
the same data again.

## Single steps

```
python tools/daily_triage/daily.py collect
python tools/daily_triage/daily.py analyse --run <time>
python tools/daily_triage/daily.py post --run <time> --dry-run
```

A run can be posted for 24 hours. After that it is too old.

You can also open Claude Code in this repository and type `/daily-triage <run folder>`. That session has your normal
permissions, so the limits of the automatic run do not protect you there.

## Tests

```
uv run --with pytest pytest tools/daily_triage tools/discord_intake
```
