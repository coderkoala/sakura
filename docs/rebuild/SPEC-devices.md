# R58: phone, other computers, backups, after a start

Requirement `R58`. Code: `src/sakura/devices.py`, `devices_cli.py`. Tests: `tests/test_devices.py`. Kind: `backup`.

- **Phone.** KDE Connect speaks to a paired phone in the same network, encrypted between the two, with no service in between. Nothing goes there until the
  owner chose a phone. Then: rules with `phone = true`, reminders with `--phone`, and reminders with `--nag` from the second time of asking again. While it is
  quiet or asleep a rule stays off the phone too. Known secrets are taken out. When the phone is out of reach the log of the reminder or rule says so; nothing is
  sent later.
- **Sending.** To the phone, or to a host of `remote.toml` by `scp` into its home folder. There a file of that name is not overwritten, and the copy is compared
  by its SHA-256. A production host needs `--yes`. Keys and secrets are not sent. The model has no tool for it.
- **Backups.** A `backup` record names a folder or file. Its age is that of the newest file; for a restic repository that of its newest snapshot file, for which no
  password is needed. `prove` opens the newest file and reads it through. That is due every 30 days. It does not restore anything.
- **`sakura up`** asks for the timer, the model, mounts of `/etc/fstab`, failed services and backups. Failed crash reports do not count.

## Tried with KDE Connect itself (27 December 2026)

Two copies of `kdeconnectd` in separate network namespaces, one playing the phone: pairing, alerts, a file each way, the shared list, the three buttons. What came of it:

- A device that is only seen is not taken for a paired one. `sakura phone` names the command that pairs it, `sakura phone use` refuses it.
- An alert that did not reach the phone is kept (at most 20, one for each reminder) and told once it is back, with the time it was meant for. After 12 hours, or when the reminder is done, it is dropped.
- `done` after `snooze` also ends the one that was put off, and orders wait for each other. A cancelled reminder is never "the last one".

Not covered by this: the phone's own app, such as sharing from its menu, its permission for notifications and its battery saving.
