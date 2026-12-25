# Proposal: reading the screen (design first)

**Status:** accepted after the owner answered the open questions on 25 December 2026; the implemented contract is in `SPEC-screen.md` / `SPEC-hotkey.md` respectively. This file remains the design rationale and open-question record.

## Goal

Let the local model answer "what is on my screen?" or help with what is visible, without turning Sakura into a
background recorder or sending the owner's screen to a cloud model.

## Recommended design

1. **Off by default, explicit mode.** New `[screen] mode = "off" | "ask"` (default `off`). The capability
   `screen.read` exists only when the mode is not `off` and a capture backend is available.
2. **One capture, through the desktop's own permission UI where possible.**
   - Wayland: use the XDG Desktop Portal Screenshot (`org.freedesktop.portal.Screenshot`) so the compositor shows
     its own confirmation and picker. No hidden screenshot tools.
   - X11: use a standard tool already present (`gnome-screenshot`, `spectacle`, `maim`, `scrot`, `import`) with fixed
     argv; ask first in Sakura's approval card.
3. **Approval card first.** Preview says "capture the whole screen / active window and read it". The card names the
   backend, the mode, and that no image is kept. Each capture needs exact approval (or one per conversation if the
   owner later asks for that); there is no silent capture.
4. **Local only and short-lived.** The capture goes to a private temporary folder (`0700`), is read locally
   (text via OCR if `tesseract` is installed, plus image dimensions/basic facts), and is deleted immediately after
   the result is returned. The local model gets extracted text only; cloud models never see screen data or images.
   A screenshot itself is never stored in the database, conversation, audit or export.
5. **No secrets and no recording.** OCR text is cleaned and known secrets redacted. The domain/path and a hash of
   what was captured may be logged; pixels and text are not. Continuous capture, video, clipboard reading, input
   injection and background timers are out of scope.
6. **Visible indicator and stop.** While capture/read runs, Sakura prints `reading the screen` and supports Ctrl-C;
   `screen.read` is `alone=True`, local-only, and cannot be put in a job, task or plan.

## Open questions for the owner

- Which desktop/session do you use most (GNOME/KDE/Hyprland/X11)? That decides portal vs. tool backend.
- Do you want each capture approved separately, or one approval per conversation?
- Is OCR enough for your use (what is on screen becomes text), or do you also want a local vision model to describe
  an image? (A vision model adds model-role configuration and image handling.)
- Should reading be limited to the active window first, or the full screen?

## Risks

- A screen can contain passwords, messages, tokens or other people's data; OCR can therefore pull secrets into the
  local prompt. Redaction and "no storage" reduce the risk but cannot make a screen safe.
- Wayland portals vary by desktop; without a portal, do not fall back to hidden capture.
- A screenshot is a snapshot; a fast-moving screen can change between capture and answer.
