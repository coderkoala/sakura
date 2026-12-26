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
