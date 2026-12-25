# Local Discord draft / auto-send worker scaffold (`mewa`)

Implemented 26 December 2026 as the next local companion slice: a separate Discord worker
process/service scaffold that uses only the **official Discord bot REST API** (never a
personal user token/self-bot), is fully testable against a mock loopback API without
credentials, and supports two explicit modes:

- **`mode = "draft"` (default):** never sends anything to Discord; eligible messages
  become local drafts in Sakura's draft outbox for review/approval.
- **`mode = "send"`:** replies automatically in the allowed channels through the official
  bot API (`POST /channels/{id}/messages` with `message_reference` and no mentions parsed).

The outward-facing identity defaults to **`mewa`**; Sakura is only the internal cowl/worker
and is not named in replies unless the owner puts it in `reply_template`. The default
persona is `"highly disdained, completely disappointed, uninterested"` and the default
reply template is a short disappointed away reply signed `— {identity}` (i.e. `— mewa`).
No schema/migration is added to the data bundle (stays `sakura.data-export/v11`); migration
20 adds operational Discord tables, and drafts created in draft mode use the existing
draft outbox included in bundle v11.

## Configuration (`discord.toml`)

Path: `~/.config/sakura/discord.toml` (override `SAKURA_DISCORD`), owner-edited; unknown
keys/types fail closed with a clear `problem`. `sakura discord template` prints:

```toml
[discord]
enabled = false
mode = "draft"                         # "draft" (outbox only) or "send" (official bot auto-replies)
api_base = "https://discord.com/api/v10"
token_env = "SAKURA_DISCORD_TOKEN"
# token_file = "~/.config/sakura/discord.token"   # optional 0600 file; takes precedence
allowed_channels = []                  # Discord channel IDs (digit strings, non-empty when enabled)
allowed_authors = []                   # Discord user IDs allowed to get replies (non-empty when enabled)
bot_user_id = ""                       # required for trigger = "mention"; used for self-loop skip
trigger = "mention"                    # "mention" or "all"
poll_limit = 50                        # 1-100 messages fetched per channel per poll
poll_interval_seconds = 15             # 1-300 continuous worker sleep
max_drafts_per_window = 3              # 0-100 drafts/replies per rolling window (0 disables replies)
window_seconds = 3600                  # 60-86400
author_cooldown_seconds = 86400        # 0-2592000, one reply per author per cooldown
identity = "mewa"                      # outward-facing identity used in {identity}
persona = "highly disdained, completely disappointed, uninterested"
reply_template = "I'm away, {author}. I'm completely disappointed this needed my attention, and I'm not interested in discussing it right now. I'll respond when I can be bothered. — {identity}"
request_timeout_s = 15.0               # 1-60
```

- **API boundary:** `api_base` must be `https://discord.com/api/v10` (https only) or a
  loopback mock URL (`127.0.0.1`/`localhost`/`::1`); credentials/query/fragment and other
  hosts are refused. Only `GET /channels/{id}/messages?limit=N` and (in send mode)
  `POST /channels/{id}/messages` are called; no WebSocket gateway, no user-token endpoint,
  no self-bot support.
- **Token:** `token_file` (owner-only `0600`; mode checked) takes precedence over
  `token_env` environment variable. Missing/empty/loose token files and missing env vars
  fail with clear messages; token values never appear in status, errors, logs or the
  systemd unit. Docs/owner setup require an official Discord bot token; personal Discord
  account tokens are explicitly unsupported and refused by policy.
- **Readiness:** enabled worker requires non-empty `allowed_channels` and
  `allowed_authors`, `bot_user_id` when `trigger = "mention"`, and a configured token.
  Disabled config never contacts Discord (worker exits 0 as disabled).
- **Template/persona:** `reply_template` supports only `{author}`, `{persona}` and
  `{identity}` placeholders, must contain literal text even with an empty persona, and is
  capped at 2000 chars; `identity` <=80 chars required; `persona` <=500 chars. Status
  shows identity/persona but never the template/token; no Sakura/engineer names are added
  to outgoing messages.

## Policy, audit and modes

Migration 20 adds operational tables (excluded from data export):

- `discord_seen`: unique `message_id`, channel/author id/name, `content_preview` (<=200,
  redacted), message timestamp, `processed_at` UTC, `action` (`draft|sent|skip`), `reason`,
  `detail`, `draft_id`, `external_id`; indexes on action/time and author/time.
- `discord_worker_state`: `last_poll_at`, `last_error`, `last_summary` JSON.

`run_worker_cycle` fetches each allowed channel once, processes unseen messages oldest
first by ID, and applies this deterministic order:

1. Message already in `discord_seen` -> unchanged (`seen` count, no new audit row).
2. `channel_id` not allowed -> skip `channel_not_allowed`.
3. `webhook_id` -> skip `webhook_message`; `author.bot` true -> skip `bot_author`; author
   equals `bot_user_id` -> skip `self_message`.
4. Author not in `allowed_authors` (or missing) -> skip `author_not_allowed`.
5. `trigger = "mention"` and bot not mentioned in content/mentions -> skip `not_mentioned`.
6. Empty visible content after removing bot mentions -> skip `empty_message`.
7. `max_drafts_per_window = 0` -> skip `replies_disabled`; rolling window count of
   `draft`+`sent` rows >= max -> skip `rate_limited`; author last `draft`/`sent` within
   cooldown -> skip `author_cooldown`.
8. Otherwise reply body is rendered from template/persona/identity (light horizontal
   whitespace cleanup) and:
   - **draft mode:** `DraftStore.add` with `to=["AUTHOR_ID@discord.invalid"]`,
     `subject="Discord reply to AUTHOR in #CHANNEL"`, `in_reply_to="discord:CHANNEL:MSG"`,
     state `draft`; audit row action `draft`, reason `drafted`, `draft_id`. No POST is
     made. Draft failures skip `draft_failed` with redacted detail.
   - **send mode:** `send_channel_message` posts `{"content": body, "message_reference":
     {"message_id": msg, "channel_id": channel, "fail_if_not_exists": false},
     "allowed_mentions": {"parse": []}}` with `Authorization: Bot TOKEN`; success audited
     as action `sent`, reason `sent`, `external_id` = returned message id; no local draft
     is created. Send failures are audited as skip `send_failed` with redacted HTTP/error
     detail and no retry in this slice.
9. Fetch errors (401/403/429/HTTP/unreachable/invalid JSON) fail the cycle with redacted
   error (token never leaked), record `last_error` and `last_poll_at`, and are cleared by
   the next successful cycle.

## CLI, gateway, capability and service

```text
sakura discord template
sakura discord status [--json]
sakura discord log [--limit N] [--action draft|sent|skip] [--json]
sakura discord worker [--once] [--poll SECONDS] [--json]
sakura discord systemd render
sakura discord systemd install [--dir DIR] [--dry-run] [--force] [--json]
```

- `worker --once` polls once and prints a summary (human or JSON) with counts
  `polls/fetched/new/seen/drafted/sent/skipped` and per-message decisions. Continuous mode
  (used by the separate systemd service) loops until SIGINT/SIGTERM, catches Discord
  errors per cycle, and waits `--poll`/`poll_interval_seconds` (1–300s); disabled config
  exits 0 without requests.
- Read-only local-only shelf capability **`discord.status {}`** (verified by re-collecting
  and comparing) reports configured/valid/enabled/ready/problems/issues, mode, API base,
  token availability/source (no token), counts of channels/authors, trigger, bot id
  configured, identity, persona, limits, log counts + recent decisions (no previews),
  drafts waiting, worker last poll/error/summary. Human `discord_lines` starts
  `Discord worker status — draft-only (never sends to Discord)` or `— auto-send (official
  bot API)` and prints `Identity:`/`Persona:` lines when configured.
- Gateway read-only `discord [status|log [LIMIT]]`; instant examples `discord status`,
  `discord worker status`, `is my discord worker on`, `show discord worker status`.
- `systemd render` creates a **separate** unit `sakura-discord.service` with
  `ExecStart=<repo>/bin/sakura discord worker`, working directory repo root, restart on
  failure, no token inline, no `systemctl` calls; `install` writes owner-only `0600`
  atomically (refuses a different existing unit unless `--force`; dry-run writes nothing).
  Enabling the real unit remains explicit owner setup and separate from `sakura-jobs.timer`.

## Tests and live smoke

`tests/test_discord.py` adds **4 tests**:

- `test_config_template_token_validation_and_systemd_unit`: missing config/status;
  parseable template defaults (`mewa`/persona/draft); invalid modes, API bases, IDs,
  limits, persona/template placeholders/keys; env vs owner-only `0600` token file
  precedence/errors and no token leak; unit render/install/dry-run/unchanged/refuse
  overwrite/`--force`.
- `test_draft_worker_policy_limits_cooldown_dedupe_and_persona`: mock Discord API with
  unsorted messages covering drafted, not_mentioned, author_not_allowed, bot_author,
  webhook_message, author_cooldown, rate_limited, persona+identity draft bodies in the
  local outbox, GET-only requests, no token in status, audit rows/previews, dedupe on
  rerun, cooldown/window expiry new draft, disabled no requests.
- `test_send_mode_auto_replies_and_failures_are_audited`: mock API send mode across two
  channels, POST payload `content`/`message_reference`/`allowed_mentions`, bot auth header,
  external ids, no local drafts, sent audit counts; HTTP 500 send failure audited
  `send_failed` with detail; 401 fetch error redacted in exception and worker state;
  recovery clears error.
- `test_cli_status_log_worker_gateway_instant_errors`: CLI template/status/worker/log
  JSON+human, gateway status/log/usage, instant `discord status`, disabled worker no
  requests, missing token/invalid config errors, invalid log limit, systemd CLI
  render/install/dry-run.

Live throwaway-home smoke (`/tmp/opencode/run_discord_smoke.py`; temp HOME/`SAKURA_HOME`,
`TZ=Asia/Kathmandu`, controlled loopback mock Discord API requiring
`Authorization: Bot smoke-bot-token`; **no live Discord network/token used**; removed
afterward) on 26 December 2026:

```text
template -> [discord], mode = "draft", never a user token
status before -> succeeded verified: configured/valid/enabled/ready True, mode draft,
  token_configured True, channels 1, authors 2, identity mewa,
  persona "highly disdained, completely disappointed, uninterested"; token absent
draft worker --once --json: polls 1 fetched 8 new 8 drafted 2 sent 0 skipped 6 seen 0
  decisions: 1 draft/drafted, 2 skip/not_mentioned, 3 skip/author_not_allowed,
  4 skip/bot_author, 5 skip/webhook_message, 6 skip/author_cooldown,
  7 draft/drafted, 8 skip/rate_limited
  single GET /api/v10/channels/111/messages?limit=10 with Bot auth; no POST
drafts (local outbox): #1 to 101@discord.invalid subject "Discord reply to alice in #111"
  in_reply_to discord:111:1 body "I'm away, alice. I'm completely disappointed this needed
  my attention, and I'm not interested in discussing it right now. I'll respond when I can
  be bothered. — mewa"; #2 bob version; rerun new 0 seen 8 drafted 0, drafts still 2
log -> 8 rows with reasons; sent filter empty; human log shows [draft/drafted]
status after -> log total 8 drafted 2 skipped 6, drafts_waiting 2, last_error "",
  last_poll_at present; instant "discord worker status" -> draft-only status
data export v11 -> drafts 2; verify FILE/live ok
systemd render/install -> separate unit ExecStart=<repo>/bin/sakura discord worker, mode
  0600, dry-run Would keep, no token
send mode (mock API): mode send polled 2 channels, new 2, drafted 0, sent 2, skipped 0,
  decisions 10/11 sent with external ids 9001/9002; POST bodies content with disappointed
  persona, message_reference {message_id,channel_id,fail_if_not_exists:false},
  allowed_mentions {parse:[]}; bot auth header on both; drafts still 2 (none added);
  sent log 2 rows with external ids
errors: missing token -> no Discord bot token; wrong token -> HTTP 401 with token redacted
  in stderr/status last_error; disabled config -> exit 0, zero API requests;
  api_base https://example.com -> config error; log limit 0 -> error
server stopped, temp home removed; smoke_cleanup=ok
```

## Owner-only live enablement (blocked on owner credentials/choices)

Nothing was connected to live Discord, no bot token was read/created, and no service was
installed in the owner's real home. To enable live automation:

1. Create/choose an **official Discord bot application** whose displayed identity/avatar
   is **mewa** (the outward-facing bot; it carries the `BOT` tag, not the owner's personal
   account). Enable **Message Content Intent**; invite it only to the chosen server(s) with
   Read Messages/Read Message History/Send Messages permissions. Do not use a personal
   Discord user token/self-bot; that violates Discord terms and risks account termination.
2. Put the bot token in `~/.config/sakura/discord.token` (`chmod 600`, owner-only) or set
   `SAKURA_DISCORD_TOKEN` in the service environment; never paste the token into chat or
   commit it.
3. Copy `sakura discord template` to `~/.config/sakura/discord.toml`; set `enabled = true`,
   `allowed_channels`, `allowed_authors` ("everyone I need to answer to" user IDs),
   `bot_user_id`, `trigger` (`mention`/`all`), `identity = "mewa"`, persona/template (the
   default is the highly disdainful/disappointed/uninterested voice; Sakura/engineer are
   not mentioned), `mode = "draft"` for first review or `"send"` for unattended replies.
   For owner DMs, only DMs sent to the bot can be read; a bot cannot read or send from the
   owner's existing personal-account DMs.
4. Run `sakura discord worker --once` in draft mode first, inspect `sakura discord log` and
   `sakura drafts`, then switch to `mode = "send"` when satisfied. For always-on operation,
   install `sakura-discord.service` into the user systemd directory and enable it only with
   explicit owner approval; the machine must be on, awake and online. This is separate
   from the still-pending `sakura-jobs.timer` approval.

## Not in this slice

No personal user account/self-bot automation, no live Discord connection or token, no
mailbox send/receive or general absence workflow, no model-generated contextual replies
(deterministic persona/template only), no attachments/embeds/threads/slash commands/DMs
to existing personal conversations, no WebSocket gateway, no retry/backoff beyond the next
poll interval, no quiet hours/scheduling, and no real-home service enablement.
