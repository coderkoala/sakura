# Spec: hotkey window (`sakura hotkey`, owner choices 25 December 2026)

The owner chose: KDE Plasma Wayland, shortcut `Ctrl+Alt+Space`, quick prompt + one-line status, PyQt6 with kdialog
fallback, and approve/deny inside the window with the exact preview (production still requires typing the host name).

## Contract

1. **Command and shortcut instructions.** `sakura hotkey` opens the small window; `sakura hotkey --instructions` prints
   KDE System Settings steps (and Hyprland/X11 examples) for adding `sakura hotkey` to `Ctrl+Alt+Space`. Sakura never
   edits KDE shortcut settings or the user's desktop config.
2. **One line of status.** The status line shows host/RAM/disk/load, model role/provider/locality, web mode, and
   `pending approvals N` (from `reports.status_line` + pending count).
3. **Quick prompt, local and in memory.** Input box focused on open; Enter asks; Esc/close cancels. Answers stream into
   the transcript. `HotkeySession` keeps one in-memory conversation (`MemoryConversationStore`, no saved turns), uses the
   same `route_remote`, instant-answer and `Planner.ask`/`carry_on` paths as the gateway, and keeps the same rules:
   policy, exact approvals, verification, audit, personas, reasoning display and local-only defaults.
4. **Approvals inside the window.** When the planner returns `approval_required`, the window shows the capability, actor,
   risk, approval id/expiry, digest, reasons, full arguments and preview in a read-only dialog with Deny and Approve.
   Approve is enabled only when a required `confirm` (production host name) matches exactly; Deny is the default.
   Approving calls `ApprovalStore.approve` with the exact digest (and typed confirm), runs through the executor using the
   approval id, and carries on with the planner. Denying denies the request, runs nothing and says
   `Declined. Nothing was run.`. A changed request is withdrawn and never shown as approvable.
5. **PyQt6 window, kdialog fallback.** `--toolkit auto|qt|kdialog` (default auto: PyQt6 when installed and a display is
   present, otherwise kdialog). PyQt6 runs the `SakuraApp` in a worker thread (SQLite stays on the thread that opened it),
   streams cleaned text to the main window, and marshals approval dialogs back to the UI thread. `kdialog` uses fixed
   argv: `--inputbox` for the prompt (with the status line in the title), `--yesno` or confirm `--inputbox` for approvals,
   and `--msgbox` for the answer. No display -> clear error and exit 1.
6. **MCP server questions are shown too.** When an MCP tool asks a form question (`elicitation/create`), the hotkey
   window shows a dialog with the server's message and typed fields (boolean/choice/text, required/optional,
   secret-looking warning), validates answers with `answer_question_fields`, and returns `accept`/`decline`/`cancel`
   to the server. PyQt6 uses combo/text widgets; kdialog asks each field with `--inputbox`, shows a message box on an
   invalid answer and retries; answering goes through the same `ask_user` path in `HotkeySession` and approved calls.
7. **No extra authority.** The window is presentation only; it never bypasses policy, approval, session limits or audit.

Tests: `tests/test_hotkey.py` (core session instant/approval/deny/production confirm/ask_user through planner and
approved calls, kdialog argv/approval/question/loop, PyQt6 approval/question dialogs offscreen, status line,
instructions, toolkit choice); `scripts/break_rules.py hotkey`.

## Live smoke checks (25 December 2026, KDE Plasma Wayland)

`QT_QPA_PLATFORM=wayland` was verified to create and show a PyQt6 widget (`platform wayland`, `visible True`, exit 0).
`bin/sakura hotkey --toolkit qt` with a throwaway `SAKURA_HOME` and unreachable test model stayed alive for 4 seconds
(exit 124 under `timeout`), wrote no stdout/stderr and opened on the Wayland platform without a traceback.

### Live end-to-end flow with the local model

A throwaway `SAKURA_HOME` with config `[web] mode = "ask"`, `models verify primary` run inside that home and one
declared MCP server (`notes`, tool `input`, form question `Really delete this test item?` with boolean `confirm` and
text `reason`) was driven through the real `sakura hotkey` window on `QT_QPA_PLATFORM=wayland` against the running
local llama.cpp model:

1. Status line: `ElDayn: RAM 19.0 GiB free of 30.7 GiB, ...; model primary huihui_ai/Qwen4-abliterated:35b-a3b-UD-IQ3_XXS (llama-cpp-local, local); web ask; pending approvals 0`.
2. Typed quick prompt (`What is 17 + 25? Reply with just the number.`) streamed `42` into the transcript.
3. The model called `memory.save` with `Sakura hotkey live approval smoke 7801`. The approval dialog showed
   `Approval required: memory.save` with exact arguments, preview, risk, approval id, expiry and digest
   (`c31cc9af...c22`). Clicking **Approve** marked that approval `used`, ran the save once and the transcript said
   `Saved — note 1: "Sakura hotkey live approval smoke 7801".`
4. The model called `mcp.notes.input`. The question dialog `MCP server question: notes` showed the message and fields
   `confirm` (boolean, required, default true) and `reason` (text, optional). Clicking **Accept** with
   `confirm=true`, `reason="live smoke"` returned `{"inputResponses": {"a": {"action": "accept", "content": {"confirm": true, "reason": "live smoke"}}}, "requestState": "live-state-7801"}`
   to the server and the transcript showed the result.
5. Closing the window exited 0. The throwaway database had one `used` approval, one model-sourced memory note, one
   `succeeded` MCP record and `conversations` count `0` (the hotkey conversation stayed in memory only).

A fresh throwaway home without `models verify primary` refused the model call with the clear message
`[model_verification_failed: model package is not verified; run: sakura models verify primary]`; verification in the
home is required (and is what the owner's real home already has).

## Used off-screen with everyday requests (27 December 2026)

Asking, approving, declining and undoing worked. The approval dialog had its one important line in the middle of JSON and the expiry in UTC. It now begins with what would happen in plain words and how to undo it;
the exact request stays below it in full. A declined request is said once.
