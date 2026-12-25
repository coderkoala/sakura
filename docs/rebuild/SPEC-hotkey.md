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

## Live smoke check (25 December 2026, KDE Plasma Wayland)

`QT_QPA_PLATFORM=wayland` was verified to create and show a PyQt6 widget (`platform wayland`, `visible True`, exit 0).
`bin/sakura hotkey --toolkit qt` with a throwaway `SAKURA_HOME` and unreachable test model stayed alive for 4 seconds
(exit 124 under `timeout`), wrote no stdout/stderr and opened on the Wayland platform without a traceback. The
in-window input/approval/question dialogs were exercised by the offscreen PyQt6 and kdialog tests.
