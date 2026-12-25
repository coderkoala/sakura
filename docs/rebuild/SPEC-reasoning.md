# Spec: reasoning display, effort and Ctrl+O

## Contract

1. **Display modes.** `[gateway] reasoning` defaults to `"summary"`: the live spinner shows the current
   reasoning sentence. `"off"` hides thought text (spinner still says thinking). `"full"` streams the model's
   reasoning dimmed under a `thinking` heading above the answer/tool output; text is cleaned of terminal control
   sequences, indented, and never saved to conversations or returned in answers. Runtime choice lives in
   `session_state` key `ui.reasoning_display`.
2. **Effort configuration.** `[assistant] reasoning_effort` defaults to `"default"` (keep provider
   `extra_body`, e.g. llama.cpp `reasoning_effort = "low"`). Explicit `none`, `minimal`, `low`, `medium`, `high`
   is sent as a per-request body override (`ChatRequest.extra_body`), overriding provider config for that request
   only. Runtime choice lives in `session_state` key `assistant.reasoning_effort`.
3. **Ctrl+O panel, on by default.** `[gateway] control_o = true` by default binds Ctrl+O in the real terminal
   prompt (`LineEditor`) via a readline macro; typed text is preserved with the pre-input hook. The panel clears
   the prompt line, shows display/effort and waits for one raw key: `d`/Enter cycles display
   `summary -> full -> off`, `e` cycles effort `default -> none -> minimal -> low -> medium -> high`, `r` resets to
   config defaults, `q`/Esc closes. Changes save to SQLite immediately and apply to later model calls. With
   `control_o = false`, Ctrl+O is not bound and the panel cannot open.
4. **Commands.** `?reasoning [show|display ...|effort ...|toggle|reset]` works in gateway/shell (and CLI dispatch);
   `reasoning ...` works as a gateway command; invalid values return an error and change nothing. `reset` removes
   both session overrides so config defaults apply again. `?reasoning` is listed in help/completion.
5. **Tests and break rules.** `tests/test_reasoning.py` covers config defaults/validation, state/commands/routes,
   provider request effort override/order, AskView full/off/summary modes with cleaning, and a pseudo-terminal
   Ctrl+O panel test (display toggle, effort override, typed-text preservation, disabled setting). Break rules
   `reasoning` catch each rule when removed.
