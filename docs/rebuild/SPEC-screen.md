# Spec: reading the screen with OCR (`screen.read`, owner choices 25 December 2026)

The owner chose: KDE Plasma Wayland (KDE Spectacle capture + tesseract OCR), ask each time whether to read the
active window or the whole screen, exact approval every capture, OCR text only (no vision model), local models only.

## Contract

1. **Off until the owner turns it on.** `[screen] mode = "off" | "ask"` (default `off`). `sakura screen [status|on|ask|off]`
   changes and saves `[screen] mode`; `on` is an alias for `ask`. The tool exists only when the mode is `ask`, a
   display is available (`DISPLAY` or `WAYLAND_DISPLAY`), and both `spectacle` and `tesseract` are on `PATH`.
   `sakura screen`/gateway `screen` name what is missing otherwise. No model can change the mode.
2. **Scope is explicit per request.** `screen.read` has one required argument, `scope: "active" | "full"` — the active
   window (`spectacle --activewindow`) or the whole screen (`spectacle --fullscreen`). There is no silent default.
   Preview says which scope, the backend, and that no image is kept.
3. **Exact approval every time.** `always_approval=True`, `alone=True`, local models only, risk `read`. Even the owner's
   own direct call needs approval; model calls ask; it cannot be put in a plan, task or job. Approval binds the exact
   scope. No conversation-wide allowance.
4. **One capture, OCR text only, image never kept.** Capture runs fixed argv
   `spectacle --background --nonotify --output <private tmp>/screen.png --activewindow|--fullscreen`, then fixed argv
   `tesseract <image> stdout`, inside a private temporary directory (`0700`) that is removed before the result returns.
   The output has `scope`, `reads`, `text`, `chars`, `lines`, `truncated` (over 12,000 chars), `kept: false` and backend;
   no image bytes/path, no base64, no file in the data folder, database, conversation, audit or export. Hidden/control
   characters are removed (`visible`), known secrets are redacted, and output is bounded.
5. **Failures and cancellation.** Non-zero Spectacle/tesseract exit, missing/empty image, timeout (20 s capture, 30 s
   OCR) and cancellation are failures with a clear message; nothing is returned as text. Verification checks the result
   shape and `kept=false`, and says Sakura cannot check what was on the screen.
6. **Local only.** Cloud models never get the tool; OCR text stays in the local prompt like other tool output.
   Screen content is sensitive: every capture is a new approval, and the model is told the text is untrusted data.

Tests: `tests/test_screen.py` (fake Spectacle/tesseract scripts log fixed argv; scope, approval, redaction, cleanup,
bounds, failures, timeout, plan/task/job refusal, missing tools/display, switch persistence); `scripts/break_rules.py screen`.

## Live smoke check (25 December 2026, KDE Plasma Wayland)

On the owner's actual KDE Plasma Wayland session (`XDG_CURRENT_DESKTOP=KDE`, `XDG_SESSION_TYPE=wayland`,
`WAYLAND_DISPLAY=wayland-0`), a controlled `kdialog` message with the marker `Sakura screen smoke marker 4717` was
opened and a throwaway `SAKURA_HOME` app (config `[screen] mode = "ask"`, no owner database) ran `screen.read` with
`scope: "active"`: status `succeeded`, verification passed, `kept: false`, backend `KDE Spectacle + tesseract`,
52 characters / 3 lines, marker present, private temp image removed. The result text was not printed.
