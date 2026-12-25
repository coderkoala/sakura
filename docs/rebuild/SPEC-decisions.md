# Spec: owner decisions and step 8 follow-ups (25 December 2026)

## Shell command capability (`shell.run`, decision 14)

- The owner allowed free-form shell commands **only with exact approval every time**.
- `shell.run` is local-model-only, has risk `modify`, `always_approval=True` and `alone=True`.
  It is never placed in a plan, task or job (all three are refused before execution).
- Arguments: `command` (multi-line text, up to 4000 chars), `cwd` (resolved absolute path via
  `path_args`, default current folder), `timeout_s` (1–600, default 120).
- Preview says it is a free-form shell command, and shows the exact command, folder, shell name,
  timeout and that Sakura cannot undo or verify what it changed. Approval digest binds the exact
  command and resolved folder; approval is single-use and required even for owner CLI calls.
- Runs `/bin/bash -c <command>` (or `/bin/sh -c` if bash is absent) through `proc.run_process`
  (`shell=False`, fixed argv, process group, timeout, cancellation). Stdout/stderr are bounded
  (12,000 chars head + 4,000 tail) and passed through `redact_secrets`. Non-zero exit, timeout,
  start error and cancellation are failures with the output attached. Verification reports the
  exit code 0 and explicitly says Sakura cannot check what changed.
- Tests: `tests/test_decisions.py`; `scripts/break_rules.py decisions` covers approval, alone,
  local-only, redaction and exit handling.

## Shell context (decision 7)

- Interactive Bash sources `shell/sakura.bash`; it prepends one guarded
  `__sakura_remember_last_command` function to `PROMPT_COMMAND` (string or array), preserving any
  existing value and its exit status. It exports `SAKURA_LAST_COMMAND` (max 2000 chars) and
  `SAKURA_LAST_STATUS`, never command output. Opt out with `SAKURA_SHELL_CONTEXT=0/off/false/no`.
- Non-interactive Bash (`bash -c`, scripts) is untouched; history variables, history file,
  preexec/precmd arrays and keybindings remain untouched.
- `src/sakura/shell_context.py` reads those variables, cleans and redacts secrets, caps at 500
  chars, and exposes `prompt_note()` / `why_line()`. The local planner adds the note to the user
  prompt for new, non-piped questions; cloud models never get it. `?why` shows the last shell
  command/exit code even when no Sakura error is on record. Saved conversations do not store the
  note (it is in the prompt, not the stored user text).

## Scheduled approvals (decision 8)

- A capability job scheduled for later gets a new approval with TTL `due + 24 hours` (plus 10 s
  rounding slack). Already-approved approvals are accepted only if they expire after `due + 24h`;
  the error names the reason. An approval that expires before execution still ends
  `approval_invalid` without running. One run only.

## Browser sign-in sync (decision 10b)

- `sakura browser sync reddit.com [SITE...]` accepts sites or URLs as positional shorthand for
  `--only`; sites are reduced to hostnames (`www.` removed, paths ignored), deduplicated, and still
  go through the count-and-ask flow. `--only`/`--except` remain.

## Service unit mode (decision 13b)

- `models service install` writes the user unit with mode 0600 (owner-only). Installing the same
  content over a broader-mode file tightens it to 0600 and reports `permissions_changed`.

## Fleet report (step 8 owner choice)

- `sakura remote fleet [HOST] [--json]`, gateway `remote fleet`, and model capability
  `remote.fleet` (read-only, no approval for read-only; local models only by normal cloud-tool
  policy). It uses each declared host's existing read-only `remote.<host>.status` facts only:
  load, memory, disk, uptime and failed services; no files, commands, secrets or changes.
- Per-host verdict (`ok`, `warning`, `unreachable`) with at most five findings; summary line first:
  `Fleet report (N computers): X ok, Y warning, Z unreachable.` One unreachable host never hides
  the others; `remote.fleet` verification passes only when every host answered.
- `src/sakura/fleet.py` holds evaluation/report formatting; CLI report records one audit entry per
  host via the executor.

## Screen reading and hotkey window

- Built after the owner's follow-up choices: `SPEC-screen.md` (`screen.read`, off by default, exact approval every
  capture, OCR text only, no image kept) and `SPEC-hotkey.md` (`sakura hotkey`, PyQt6 with kdialog fallback, exact
  in-window approvals and MCP server questions). The design history is in `PROPOSAL-screen-reading.md` and
  `PROPOSAL-hotkey-window.md`; live KDE Plasma Wayland checks are recorded in the two specs.
