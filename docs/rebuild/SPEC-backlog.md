# Spec: remaining backlog items (25 December 2026)

## `sakura ask --conversation ID|last`

- `--conversation ID` continues an existing saved conversation from the CLI: its history is shown to the local
  model, new user/assistant turns are saved in that same conversation (`save=True`), and the normal planner/policy
  path is unchanged.
- `--conversation last` (also `latest`) picks the newest saved conversation; there must be one. An unknown ID or
  no saved conversation fails clearly before any model call. `--no-save` with `--conversation` is an error
  (exit 2) because continuing a saved conversation keeps its new turns there.

## `time.convert` instant capability

- Read-only local capability `time.convert {when, from_zone, to_zone?}`: converts a clock time (`15:00`, `3pm`) or
  date-time (`2026-07-01 15:00`) from `from_zone` to `to_zone` (default this computer's zone; `here`/`local` also mean
  this computer). A clock-only time uses today's date in the source zone. Zone names accept `Area/City` or a city
  name, as `time.now` does.
- Answer: `15:00 on ... in Europe/Berlin is 23:00 on ... in Asia/Tokyo.` Instant matching understands
  `what is 15:00 Berlin here`, `what time is 15:00 in Berlin here`, `what is 15:00 Berlin in Tokyo`,
  `what is 3pm Berlin here`, `what is 09:30 New York in Kathmandu`, and `convert 15:00 Berlin to Tokyo` without a
  model. A bad time or unknown zone returns no instant answer, so the question falls to the model. Verification
  checks both clocks are the same UTC instant with the right offsets (including DST).
- `tokens_of` keeps a clock time (`15:00`) as one token; other number/date tokens are unchanged.

Tests: `tests/test_instant.py`, `tests/test_decisions.py`; new break rules under `decisions`.
