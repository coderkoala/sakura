# Owner decisions (asked interactively, 25 December 2026)

The owner answered the remaining decisions from `docs/rebuild/PLAN.md` and the step 8 bigger wishes in the
conversation. This file records them; code and tests that follow them are in the same change.

| # | Decision | Answer | Status |
| --- | --- | --- | --- |
| 6 | May Sakura start the local model server by itself? | Yes, once per ask | Already implemented (`Planner` starts an installed, verified llama.cpp user service once when unreachable). |
| 7 | May the shell tell Sakura the last command and exit code (never output)? | Yes, on by default locally | Interactive Bash chains one `PROMPT_COMMAND` hook that exports `SAKURA_LAST_COMMAND` and `SAKURA_LAST_STATUS` only (opt out with `SAKURA_SHELL_CONTEXT=0`); local planner prompt and `?why` use it; cloud models never see it; non-interactive shells untouched. |
| 8 | How long does an approval for later count? | One run, ending 24 hours after its scheduled time | Scheduled capability approvals get TTL `due + 24h` (+ small rounding slack), one run; approvals expiring before due or before due+24h are refused; an expired run ends `approval_invalid`. |
| 9 | Web search: always on, or ask each time? | Ask each time | Mode `ask`: each conversation's search approval is explicit (`sakura web ask`); default remains off until enabled. |
| 9b | Words/sites that may always be sent? | None — ask for each | No standing allowlist; private words from notes/files/computer still require approval. |
| 10a | Browser looking | One approval per conversation | Existing conversation-scoped looking approval; every press and typed text still asks. |
| 10b | Which sign-ins to copy? | Pull specific sites on demand, e.g. `reddit.com` | `sakura browser sync reddit.com` now accepts sites (or full URLs) directly as shorthand for `--only`; it still shows counts and asks first. `--only` / `--except` remain. |
| 11 | Which MCP servers/folders/tools? | Go deep and thorough; build a real personal assistant | No specific server/folder was named; keep the declared `mcp.toml` trust flow and expand capabilities steadily. Form-mode server questions are already supported. |
| 12a | Which remote hosts? | Keep current `remote.toml` | No change made to declared hosts. |
| 12b | Deploy script location | On the remote host | Declare it as a remote command in `remote.toml` with `check`/`expect`. |
| 12c | Remote approvals | One approval per plan; type production host name | Existing `plan.run` and `remote.*` behaviour. |
| 13a | Old Sakura/Open Interpreter leftovers? | None needed | No deletions made; old files are ignored. |
| 13b | Systemd user unit readable by every user? | Owner-only (0600) | `models service install` writes units 0600 and tightens an existing unit of the same content. |
| 14 | Should the model ever run free-form shell commands again? | Yes, with exact approval every time | New `shell.run` capability on the local model's tool shelf: local models only, `always_approval=True`, `alone=True` (never in plans/tasks/jobs), preview shows exact command and folder; 1–600s timeout, output bounded and secret-redacted; approval is exact arguments digest and single-use. |
| Step 8 | Reading the screen | Design first, then answered follow-up: KDE Plasma Wayland Spectacle + tesseract; ask active window vs whole screen each time; approval every capture; OCR text only, no image kept | Built: `screen.read`, `[screen] mode=off|ask`, `sakura screen on|ask|off`, exact approval every time, `alone=True`, local-only, private temp image deleted, OCR text redacted/bounded; `SPEC-screen.md`, `tests/test_screen.py`. |
| Step 8 | Report on all computers | Read-only status only | `sakura remote fleet [HOST] [--json]`, gateway `remote fleet`, and model tool `remote.fleet`; verdict first, per-host facts/findings (memory, disk, load, uptime, failed services), no files or secrets. |
| Step 8 | Hotkey window | Design first, then answered follow-up: KDE Plasma Wayland, Ctrl+Alt+Space, quick prompt + one-line status, PyQt6 with kdialog fallback, approve/deny inside window with exact preview | Built: `sakura hotkey` (`src/sakura/hotkey.py`, `hotkey_cli.py`): streaming quick prompt, one-line status with pending approvals, exact approval dialog (production typed confirm), kdialog fallback, KDE shortcut instructions; `SPEC-hotkey.md`, `tests/test_hotkey.py`. |
| Step 8 follow-up | Persistent local embedding server in the real home | Yes; "80XX are left alone" — use loopback port `5656` | Installed persistent `bge-small-en-v1.5` Q8_0 model under `~/.local/share/sakura/models/bge-small-en-v1.5/` and owner-only `0600` `sakura-embedding.service` enabled/active on `127.0.0.1:5656`; owner config `[models.providers.embed-local]` + catalog override + `embeddings = "qwen3-embedding-local"`; verified real-home `docs add --embeddings`, vector-only hybrid search (`feline pet care`, `personal finance`, `growing vegetables at home`), and temporary test root removal. |

## 26 December 2026

| Decision | Answer |
| --- | --- |
| The Discord worker | Removed entirely, with its plan. |
| How pi may work | Free inside the project folder, with access to memory; outside it with the owner's say-so (`SPEC-code.md`). This stands beside decision 14: everywhere else a shell command still needs an exact approval. |
| Context of 8,192 tokens | "Paltry": raise it for everything, not only coding, as far as it measures well. |
| Live data (weather, air, exchange rates and the like) | Feeds that the owner switches on one by one. Each has one fixed address, is off at first and sends nothing personal. Web search still asks each time. |
| Reminders | The new Sakura sends them (`sakura-jobs.timer`, installed 2026-12-26 after a test reminder arrived). The old `sakura-pa.timer` is off; its files stay. |
| Always on | A tray icon and a clipboard watcher. The watcher is off until the owner switches it on, skips what password managers mark as secret, and stores nothing. |
| Finished groups of features | Merge into `sakura-next` and push to `coderkoala/sakura` when `scripts/check.sh` is green. |

## 27 December 2026

| Decision | Answer |
| --- | --- |
| How Sakura reaches the phone | KDE Connect. The owner pairs it. |
| Security advisories for the packages of projects | Allowed: package names and versions go to a public vulnerability database. |
| Unsubscribing from mailing lists | Allowed; Sakura asks before each one, because it confirms the address to the sender. |
| Nepali speech and text recognition | May be downloaded once; it runs locally afterwards. |
| Home Assistant (9.8), load-shedding times (15.6) | Declined. |
| Yes in the terminal | One, on the exact card, for a change that can be undone. Two for what cannot be undone, deletes or leaves the computer. |
| Speech recognition | English only; Nepali speech is no priority. Nepali text stays. |
| Phone pairing, a first mailing list to leave | The owner does both later. Finished on Sakura's side; not to be raised again. |

## 27 December 2026, afternoon

- **Faces in photos (9.10): "Build it, local only".** A model is downloaded once. Face data never leaves this computer, is kept so that only the owner can read it, and one command deletes all of it.
- **Weather abroad (11.5): "Ask each time (Recommended)".** Only after the owner approved that exact city, each time.
- **Automatic pruning (14.10): "Opt-in schedule".** Off at first. Technical logs older than a time the owner sets; notes, records and the audit log are never touched. This is the exception to "only explicit prune/delete" in `AGENTS.md`.
- **The terminal:** thinking looks different from the answer (muted, slanted, behind a bar), and what a tool found is a short list and not a dump.
- **Approvals: "One key, always (Recommended)".** Replaces the two yeses of this morning: the short card comes at once and one `y` runs it, also for what cannot be undone, which is marked in red. Production still needs its name typed.
- **Voice (evening): "Making sakura truly a voice controlled, optionally voice replying TTS complete package PA that can do whatever one needs to do."** This replaces "Sakura does not listen". The answers are read out only when the owner switches that on, and so is "Hey Sakura". What was chosen and measured: `SPEC-voice-control.md`. Her name is said **"Saa-ku-ra. Not say-ku-ra"**, and her **"voice should be female"**.
- **"Undoable and web only (Recommended)":** `a` stops asking for that tool until the conversation ends. Never for deletes, shell commands, mail, other computers or production. A web search that carries new words from notes or files is still asked about.

## 29 December 2026

- **`sakura chat`:** "build the harness for core sakura interactive as a pi fork as well", sharing nothing with `sakura code`, with all tools. "approve, deny, and steer should be q w e." "It needs fallback. Local lookups can be done without approval."
- **Without internet:** "Improve the way the AI can reach more info, esp for documentations, all local. Think if the internet went down". First answer: `sakura reference` and `code.try`. Second: whole libraries from Kiwix (`books.py`, `zim.py`).
- **Pictures:** the owner asked for image generation and training LoRAs for consistency. Pictures: `pictures.make` (`paint.py`). LoRAs: not yet tried.
- **Voice calibration:** a session with real voices, the owner's or anybody's, comes later and when the owner says so. The tests with synthetic voices prove nothing about real ones; nothing more is built on them.
