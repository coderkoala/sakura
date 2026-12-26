# R50: this computer over time

Requirement `R50`. Code: `src/sakura/machine.py`, `src/sakura/machine_cli.py`. Tests: `tests/test_machine.py`.

Every capability reads. Nothing is restarted, killed, updated or deleted: where something can be cleared, the command is shown.

- A reading (disk use, highest temperature, failed services) is kept by `sakura machine`, at most one an hour and 500 in all, in
  `session_state` (`machine.readings`). It is not exported. Asking in words does not keep one.
- The forecast is a straight line through the last two weeks. It needs three readings over two days and speaks up below 60 days.
- "Since yesterday" compares with the newest reading that is at least 20 hours old.
- `network.trouble` goes from near to far and names the first thing that fails. It pings the router and reads the last check that
  NetworkManager made; nothing goes further, so it is a read. Only the owner's command `sakura machine network` also asks the configured
  name server for `example.org` and has NetworkManager check again.
- `system.keys` looks at the public files and at what `gpg` lists. The age of an SSH key is the age of its file.
- `sakura machine cert` connects to the named site. It is a command of the owner only; the model has no tool for it.
- `programs.servers` lists only programs of this user that were started from a folder at home. It ends none of them.
- The state can move between two readings, so verification checks that every part was read, not that a second reading is equal.

Not here: sending files to other devices, Home Assistant, and other computers (see `remote.fleet`, R16).
