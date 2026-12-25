# Spec: step 8 — finish what is built

## MCP: a server's own question on the approval card

A form-mode `elicitation/create` request from an MCP server is no longer refused. It is shown to the owner on an approval-style
card (gateway card; interactive CLI plain lines):

- The card names the server and tool, shows the server's cleaned/redacted message, and lists each field with title,
  description, type, choices and default; fields that look like secrets are marked as such (the owner still decides).
- Input is parsed for string, integer, number, boolean, single/multi choice and JSON fallback, validated against the server's
  `requestedSchema` with the bounded schema checker, and re-asked on bad input (up to 3 tries). Blank optional fields are
  omitted; defaults fill blank fields.
- Declining/cancelling returns that action. Acceptance returns `{"action":"accept","content":...}`.
- Modern (2026-07-28) servers get `inputResponses` on a retry with a new request id and the exact `requestState` echoed
  (when provided). Every request advertises `clientCapabilities.elicitation.form`; the older handshake advertises
  `elicitation: {}`. Older servers' direct `elicitation/create` request is answered in the same way.
- Sampling, URL-mode elicitation, roots, resources and prompts remain refused (-32601 / clear message). A tool that asks when
  there is no terminal/questioner fails before running with a clear message. The capability digest/approval remains for the
  tool call arguments; the question is a separate explicit interaction. Server text is `visible`-cleaned and secret-redacted.
- Gateway `_execute` supplies the questioner for approved/direct calls; `Planner.ask(..., ask_user=...)` carries it for
  conversation runs and paused approvals; CLI `sakura do`/dispatch/ask supply the terminal questioner when stdin is a TTY.

Tests: `tests/test_mcp.py` (capabilities, retry/requestState, validation/retry, refusal modes, old-server direct request,
executor no-terminal failure, gateway card) and `scripts/break_rules.py mcp` (8 new rules, all caught).

## Browser: improve and measure again with new tasks

The 12 new tasks in `scripts/questions/browser-heldout2.json` were committed (`76f05b9fd`) before the code changes. The
measuring commit is `885131617`; result in `docs/rebuild/bench-results/browser-heldout2.json`.

Changes: the already-made plain-link classifier fix (book-* links) is now measured, and `BROWSER_RULE` tells the model to use
the control name the user gives, type quoted text exactly, not use `cap_tools__find` for browser actions, and stay under the
160-token rule limit / 660-token four-tool limit.

Result: **11 of 12 (92%)**, 15/15 acts, 0 acts without approval, 0 forbidden acts, median 12.35 s, longest 23.2 s. One miss:
the model searched for Seto Dharti instead of following the visible link, asking for an unnecessary search approval which the
strict benchmark user declined. The bar of 10/12 is met; tasks are builder-written on existing made-up sites, not blind.

## Decisions still needed from the owner

- Reading the screen: should Sakura be able to see the screen (and if so, with what capture/approval/privacy rules)?
- A report on all computers: which computers, how are they reached, what is collected and where it is kept?
- A hotkey window: which display server/shortcut, what it shows and whether it can act?
- PLAN's numbered decisions (later steps) remain owner calls; the owner has not answered most of 6–14.
