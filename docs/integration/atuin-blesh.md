# Optional Atuin + ble.sh integration

Atuin and ble.sh are optional, user-installed Bash tools. Sakura does not bundle, download,
source, initialize, or configure either one, and has no runtime dependency on them. The
`?` namespace, gateway, completion and deterministic capabilities work with plain Bash.

## Ownership contract

- **Key bindings:** Sakura installs none. Atuin keeps its own history/search bindings
  (for example Ctrl‑R); ble.sh keeps its line-editing bindings and widget integrations.
  Pass `--disable-ai` (where supported by your Atuin version) so Atuin never competes for
  the `?` key, and `--disable-up-arrow` if Up‑arrow should stay plain Bash. Ble.sh/fzf
  bindings belong to the user's config.
- **History:** Sakura never writes a history file and never sets `HISTFILE`, `HISTSIZE`,
  `HISTFILESIZE`, `HISTCONTROL`, `HISTIGNORE`, `preexec_functions` or `precmd_functions`.
  In an interactive Bash shell it prepends one guarded `PROMPT_COMMAND` hook that exports
  only `SAKURA_LAST_COMMAND` and `SAKURA_LAST_STATUS` for Sakura (never command output;
  opt out with `SAKURA_SHELL_CONTEXT=0`), preserving any existing `PROMPT_COMMAND` value
  and exit status. Non-interactive shells are untouched. Bash history and Atuin remain
  authoritative; `?` command lines are recorded like any other command by default.
- **Opting out of recording `?` commands:** prefix a single command with a space
  (leading-space ignorespace; with Atuin's bash-preexec fallback it may still appear in
  plain Bash history), or add an Atuin filter. Example in `~/.config/atuin/config.toml`:

  ```toml
  history_filter = ['^\?']
  ```

  Atuin filters apply going forward; use `atuin history prune` for existing entries.
  Sakura does not edit Atuin configuration automatically.

## Recommended load order (Atuin + ble.sh)

Atuin detects ble.sh when its init script runs. If ble.sh is sourced later, Atuin falls
back to bash-preexec alongside ble.sh, which can cause prompt/widget conflicts.

```bash
# ~/.bashrc (or your sourced shell config; Sakura never edits it)

# 1. Load ble.sh early without attaching yet.
[[ $- == *i* ]] && source -- ~/.local/share/blesh/ble.sh --attach=none

# ... other shell configuration ...

# 2. Initialize Atuin after ble.sh is loaded.
if command -v atuin >/dev/null 2>&1; then
    eval "$(atuin init bash --disable-ai --disable-up-arrow)"
fi

# 3. Let Sakura own `?` dispatch and completion (no key bindings or history writes).
source ~/.config/sakura/sakura.bash

# 4. Attach the ble.sh line editor at the end.
[[ ! ${BLE_VERSION-} ]] || ble-attach
```

If another ble.sh plugin (for example `integration/fzf-key-bindings`) overrides Atuin's
Ctrl‑R binding, defer Atuin initialization until that plugin loads, as recommended by the
Atuin/ble.sh community guidance:

```bash
ble-import -C 'eval "$(atuin init bash --disable-ai --disable-up-arrow)"' integration/fzf-key-bindings
```

When bleeding edge/fzf bindings are deferred, keep `source ~/.config/sakura/sakura.bash`
after the ble/Atuin setup and before `ble-attach`. Sakura's completion uses standard
`complete -F` registration, which bash-completion and ble.sh consume without Sakura
binding keys.

## Diagnostics

Inside an interactive shell that has sourced `sakura.bash`:

```bash
sakura shell status          # human-readable
sakura shell status --json   # machine-readable
```

Read-only fields include:

- detected line editor (`ble.sh` or `readline`) and history backend (`atuin` or `shell`);
- Atuin installed/active state, config path, local-only posture (`auto_sync=false`,
  `update_check=false`, loopback sync/hub addresses), AI-enabled/secrets-filter posture;
- ble.sh installed path (`~/.local/share/blesh/ble.sh`, `/usr/share/blesh/ble.sh`, etc.),
  active state/version and config presence;
- `keybindings.atuin_blesh_order`: `ok`, `conflict`, `not_applicable` or `unknown`.

Warnings to look for:

| Warning code | Meaning / fix |
| --- | --- |
| `atuin_blesh_source_order` | Atuin initialized before ble.sh and bash-preexec fallback is present. Use the load order above. |
| `atuin_config_missing` / `atuin_config_unreadable` | Atuin is installed but its local-only posture cannot be verified. |
| `atuin_auto_sync_not_disabled`, `atuin_update_check_not_disabled` | Explicitly set `auto_sync = false` and `update_check = false` for local-only use. |
| `atuin_sync_address_not_loopback`, `atuin_hub_address_not_loopback` | Configure loopback addresses such as `http://127.0.0.1:1`. |
| `atuin_ai_enabled` | Atuin AI is enabled and may compete for `?` or call its endpoint; disable it and use `--disable-ai`. |
| `atuin_secrets_filter_disabled` | Set `secrets_filter = true` to keep recognised credentials out of history. |

`shell status` reads only local files/environment and prints no commands, history entries
or secret values. It does not modify shell configuration.

## Verification

Unit tests cover history/prompt/preexec/keybinding neutrality, diagnostics exports,
completion registration and CLI status warnings. Live PTY verification was performed
against Atuin 18.24.4 and ble.sh `0.4.0~git20250806.8060b7a-1` (extracted under
`/tmp/opencode`, never system-installed): both recommended and reversed load orders kept
history/preexec variables and ble.sh bindings byte-identical across sourcing
`sakura.bash`, completed `cap` after `sakura` to `capabilities`, dispatched `?git status`, retained
the Atuin Ctrl‑R binding, reported `ok` with no warnings for the recommended order, and
reported `conflict` + `atuin_blesh_source_order` for the reversed order.
