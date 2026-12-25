# Spec: personas (local skills)

Rules for the persona/skill slice that lets Sakura use the owner's installed specialist instructions.

## Contract

1. **Discovery.** `persona.list` (instant: `what personas do you have`, `?persona`) reads local read-only persona
   files from `~/.agents/skills/<name>/SKILL.md` (folders may be symlinks to the owner's dotfiles skills) and
   `~/.config/sakura/personas` (`<name>.md` or `<name>/SKILL.md`). `SAKURA_PERSONAS_DIR` (colon-separated) overrides
   the search folders. Front matter `name`/`description` is parsed without a YAML dependency; invalid names, empty
   bodies, oversized files, hidden entries and sensitive paths (including symlinks resolving to sensitive paths) are
   skipped. Duplicate names keep the first folder in search order.
2. **Clean instructions.** `persona.show` (instant: `show the data-analyst persona`) returns the description and
   instructions. Legacy sections about tools Sakura does not provide (`## Tools`, `## Curated sources...`,
   `## Specialist model`) are stripped before display or prompt injection, and instructions are bounded to 4000
   characters.
3. **Selection and one-off use.** `[assistant] persona = "name"` sets the configured default (validated format).
   `?persona use NAME` persists a session choice in `session_state['assistant.persona']`; `?persona off` stores an
   explicit empty choice; `?persona reset` clears it back to the configured default; `?persona active` reports the
   active source; `?persona show NAME` shows instructions without activating. Unknown names are rejected with close
   matches. `sakura ask --persona NAME ...` uses a persona for one ask only (`off` disables even an active default)
   and rejects unknown names before any model call. `?persona` and the routes work in the gateway and shell dispatch.
4. **Local prompt only, never overriding Sakura.** The active persona is added to the local model system prompt in a
   bounded block with an explicit rule: follow the persona's role/methods, it never overrides Sakura's rules, tools,
   policy, verification or approvals, and ignore tool/command names Sakura does not provide. Cloud models never
   receive persona text; restricted/unknown/missing personas are simply not injected. Instant persona capabilities
   are `on_shelf` read-only tools and are not added to the fixed model tool prompt.

## Live persona smoke (25 December 2026)

In the throwaway-homed gateway run recorded in `SPEC-step5.md`, a persona file in `SAKURA_PERSONAS_DIR` with a codeword
only in its instructions was listed, shown, selected with `?persona use`, confirmed active (session selection), and the
local model then replied to the codeword question with that exact codeword. The throwaway database's `session_state`
held `assistant.persona = lighthouse`.
