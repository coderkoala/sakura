# R55: on the desktop

Requirement `R55`. Code: `src/sakura/desk.py`, `tray.py`, `desk_cli.py`, `JobManager._ask_apart` in `jobs.py`. Tests: `tests/test_desk.py`. Kind: `parcel`.

- **Buttons.** When the timer's worker gives a reminder, `systemd-run --user` starts `sakura remind --ask JOB` in a unit of its own, for systemd ends all
  that the worker started. The pop-up stays until it is answered, for 12 hours at most. Without systemd it is a plain pop-up.
  It speaks to the desktop over D-Bus with the system's `python3-gi`; without it there are no buttons. `notify-send` cannot do it: Ubuntu's AppArmor profile
  keeps it from seeing that there can be buttons. Plasma takes a pop-up away when its sender disconnects, so the sender waits.
- **Asking again.** `--nag TIME` makes a follow-up job each time the reminder fires, five at most. Done, `--done ID` and a snooze cancel it.
- **Clipboard.** `sakura clip` reads what is copied, once. `sakura clip on` starts a user service that is told of each copy. In both the types are looked at
  first: a text that a password manager marked is not read. A text that looks like a secret or is longer than 500 characters is dropped. The pop-up says
  what sort of thing was copied, not the text, and asks the desktop not to keep it. Nothing is stored unless a button is pressed. While it is quiet nothing is read.
  A password from a program that does not mark it, and that looks like no known secret, is read; it is not offered for anything and not kept.
- **Tray.** The only code that needs PyQt6, from the system. It asks the database once a minute. After an update it runs the old code until the next login
  or `sakura tray on`. It uses no network.
