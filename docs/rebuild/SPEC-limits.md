# R69: limits of the owner, sealed notes, the free computer, offline

Requirement `R69`. Code: `src/sakura/limits.py`, `capabilities.py`, `jobs.py`, `remote.py`, `fleet.py`, `journeys.py`. Tests: `tests/test_limits.py`.

- **Limits** (`never.txt`) add to the fixed list of sensitive paths and never take away from it. A path closes everything in it, also through a link. Words match whole words
  in any case. They keep a document out of the index, block the check before sending, and leave entries out of the brief. They do not hide what the owner looks up by
  himself, and a program that the owner approves in `shell.run` is not held by them.
- **Sealed notes** are age files for the key of the dotfiles secrets store, in `sealed/` in the data folder. `unseal` lets `age` write to the terminal; the text never passes through
  Sakura, so no search finds it and the model cannot read it. The title and the time can be read by anybody with the files. `sakura data export` does not hold them.
- **The free computer:** `status` now also reads the graphics cards (nvidia-smi, amdgpu). `remote pick` runs only what `remote.toml` declares there, with the usual approval.
- **Offline:** a due job that needs a network stays queued with "waits for the network" and does not use up an attempt. An approval that ends meanwhile is not stretched.
- **A question asked by a job** (`--every`) brings its answer in the message and not only "succeeded", if it only reads.
- **Trip sheet:** what is not known stays a line to fill in. Nothing from the mail and no spending is in it.
