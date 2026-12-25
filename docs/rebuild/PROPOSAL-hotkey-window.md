# Proposal: a hotkey window (design first)

**Status:** accepted after the owner answered the open questions on 25 December 2026; the implemented contract is in `SPEC-screen.md` / `SPEC-hotkey.md` respectively. This file remains the design rationale and open-question record.

## Goal

One desktop shortcut brings up a small Sakura input window from anywhere, asks the local assistant, and shows the
answer without opening a terminal or the full browser.

## Recommended design

1. **A single explicit shortcut owned by the desktop.** Ship a documented command `sakura hotkey` and a per-desktop
   setup instruction/snippet (GNOME custom shortcut, KDE custom shortcut, Hyprland bind, X11 `xbindkeys`). The
   installer never edits the owner's shortcut config automatically; Sakura prints the exact entry to add.
2. **Small window, quick prompt only (first version).**
   - An input box with focus on open, Enter asks, Esc closes.
   - Shows streaming answer and a one-line status (model role, web mode, whether approvals are pending).
   - Sends the text to the same local `Planner.ask` path as the gateway; does not bypass policy.
   - Actions still need approval. If a model requests an approval, the window shows a clear "open Sakura to approve"
     message with the capability and the short preview; it does not auto-approve. Routines/commands may show approval
     controls later if the owner wants that.
   - Cloud models are never selected automatically; explicit cloud selection would be a visible choice.
3. **Toolkit choice: prefer what is already installed.** Python's `tkinter` if present, otherwise GTK/Qt via a helper
   only if already installed, otherwise open the existing gateway in a terminal emulator with a fixed argv. No new
   runtime dependency by default; no hidden browser window.
4. **No persistence by default.** The window keeps only this session's turns in memory; `remember this` would need an
   explicit button/command; no history file is written by Sakura. Pipe text never enters the window.
5. **Safety.** Text from a model/page is cleaned before display; the input box is never treated as shell; the window
   closes cleanly and cancels a running ask on Esc/Ctrl-C. The shortcut only runs the fixed `sakura hotkey` command.

## Open questions for the owner

- Which desktop/session and shortcut key (for example Super+Space or Ctrl+Alt+Space)?
- Should it be the quick prompt only, or also show a one-line checkup/status summary?
- Is a simple input-and-answer window enough, or do you want approvals and buttons (e.g. "hand off to gateway")?
- Do you have `tkinter`/GTK/Qt available, or should Sakura use a terminal emulator for the window?
