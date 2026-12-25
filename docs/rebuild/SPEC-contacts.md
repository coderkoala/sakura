# Contacts store, cards and reach-out cadence

Implemented 25 December 2026 as the first foundational piece of the owner's personal-assistant
list (`5.1 Personal CRM card`, `1.9 Contact auto-card`, `5.2 Reach-out cadence`, and the
"things to remember" part of `5.4 Pre-meeting brief`). Contacts are explicit local data,
like memories: only the owner adds, edits or deletes them. Nothing is imported from mail,
calendar, browser history or shell history automatically.

## Data model

SQLite migration 10 adds `contacts` plus the `contacts_fts` FTS5 index and insert/update/
delete triggers. One contact records:

- `name` (required), `aliases` (e.g. a short name used in mail or speech)
- `emails`, `phones`
- `org`, `role`, `how_met`
- `notes` (private things to remember: preferences, family, projects, tastes)
- `timezone` (validated IANA zone such as `Asia/Kathmandu`), `language`
- `reply_latency_hours` (typical reply latency)
- `last_contacted` (`YYYY-MM-DD`), `birthday` (`MM-DD`)
- `cadence_weeks` (0 = no reach-out schedule), `tags`, `vip`
- `created_at`, `updated_at`

Validation rejects empty names, bad emails/phones, unknown time zones, impossible dates or
birthdays, out-of-range latencies/cadences, control characters and oversized fields. Lists
are de-duplicated case-insensitively in order. Card views add derived fields without
storing them: `last_spoke_days_ago`, `reach_out_due` (last contact or creation date plus
cadence) and `reach_out_overdue_days`.

## CLI and gateway

```text
sakura contacts add NAME [--alias A] [--email E] [--phone P] [--org O] [--role R]
  [--how-met TEXT] [--notes TEXT] [--timezone TZ] [--language L]
  [--reply-latency-hours N] [--last-contacted DATE|today|yesterday]
  [--birthday MM-DD] [--cadence-weeks N] [--tag T] [--vip]
sakura contacts list [--limit N]
sakura contacts search QUERY...
sakura contacts show REF                    # REF = id, name, alias, email or phone
sakura contacts edit REF [fields...] [--clear FIELD ...]
sakura contacts due [--within-days N]
sakura contacts delete REF
```

Resolution prefers an exact id, name, alias, email or phone; otherwise unique search
matches are accepted and multiple matches are reported with ids rather than guessing.
`--clear` clears a field; list flags replace the whole list. Deletion uses SQLite
`secure_delete` + `VACUUM`; the FTS index is kept consistent by triggers.

The gateway also supports `contacts [list|search Q|show NAME|due]` (add/edit/delete stay in
the CLI so the owner is explicit).

## Capabilities

Three read-only typed capabilities are registered for deterministic/instant answers and
the local planner (cloud models never receive them). They are on the model shelf
(`on_shelf=True`) rather than in the fixed tool list, so the small-prompt tool budget stays
unchanged; the local planner finds them through the shelf / `tools.find` and `cap_use`.
Instant matching now prefers the candidate that matched more literal words when fits are
otherwise specific (so `who is listening on port 8080` is `ports.port`, not a free-name
contact card); equally specific fits still fall through to the model.

| ID | Arguments | Verification |
| --- | --- | --- |
| `contacts.find` | `query`, `limit` | re-runs search for the same `as_of` date and compares summaries |
| `contacts.card` | `name` (id/name/alias/email/phone) | re-runs `lookup` for the recorded `as_of` date and compares |
| `contacts.due` | `within_days` | re-runs due calculation for the recorded `as_of` date and compares |

`contacts.card` returns a normal successful lookup with `found:false` when nothing matches,
so the instant matcher lets the question fall through to the model instead of claiming a
person does not exist. Ambiguous names return the candidate summaries and ask for an id.
Cards include contact details, last-spoke age, typical reply latency, timezone/language,
birthday, reach-out cadence/overdue state, tags and notes. Instant examples include
`who is Priya`, `what is Priya's email`, `look up contact Priya`, `who do I know at Acme`
and `who should I reach out to`. Phrase examples use lowercase slot arguments (the instant
matcher normalizes tokens to lowercase); contact lookups remain case-insensitive.

## Data lifecycle

- `sakura data export` at this slice wrote `sakura.data-export/v2` with `contacts` added
  alongside memories and conversations (R25 later bumped it to `v3` for drafts; `v1`/`v2`
  backups remain accepted on verify/restore).
- `data restore` merge skips identical contacts; replace requires `--confirm-replace` and
  removes contacts not in the bundle. Invalid contact entries fail validation atomically
  before any writes.
- `data delete --scope contacts|all` previews by default and requires `--apply`; live
  verification includes contacts FTS consistency (`contacts` table vs `contacts_fts`).
- Contacts are private local data stored only in the owner-only `sakura.db`; exports retain
  owner-only `0600` writes. No model-origin write capability for contacts was added in this
  slice.

## Tests and live check

`tests/test_contacts.py` adds 7 tests covering store add/search/edit/delete, validation,
alias resolution, ambiguity, cadence/due calculations, CLI workflows and errors, instant
answers, typed capability verification/preview/model-local flag, v2 bundle export/verify/
restore/replace/delete and legacy v1 restore. `test_privacy_data` expects migration 10.

Live throwaway-home check (`SAKURA_HOME` in `/tmp/opencode`, removed afterwards) on 25
December 2026 with `last_contacted = 21 days ago`, `cadence_weeks = 2`:

```text
contacts add Priya Sharma ... -> id 1 (VIP), timezone Asia/Kathmandu, language Nepali
contacts show Priya -> Last spoke: 2026-12-04 (21 days ago); due 2026-12-18; 7 day(s) overdue
instant "who is Priya" -> Contact #1 ... Email: priya@example.com ... Remember: prefers tea; kids: Maya
instant "who should I reach out to" -> #1 Priya Sharma ... due 2026-12-18 (7 day(s) overdue)
do contacts.find {"query":"Acme"} -> succeeded, verified, count 1, top Priya Sharma
data export --out bundle.json -> sakura.data-export/v2, contacts=1, mode 0600
data verify bundle.json -> ok true, contacts 1
data delete --scope contacts --apply -> applied, contacts 1
data restore bundle.json --apply -> applied, contacts to_add 1, added contacts 1
contacts search Maya -> restored contact id 2; data verify -> ok, contacts FTS 1/1
```
