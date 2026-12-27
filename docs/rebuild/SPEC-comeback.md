# R64: tasks that come back, a release on this computer

Requirement `R64`. Code: `src/sakura/comeback.py`, `focus.py`, `focus_cli.py`, `repos_cli.py`. Tests: `tests/test_comeback.py`.

- **Place:** a task with `only` is hidden from what can be done, the plan and the dashboard unless this computer has that name or is on that network. The worker tells
  once on arriving. `sakura todo all` shows it always. The network is asked for only when a task needs it.
- **Answer:** a task with `waiting` comes back when a mail arrived, after the task was last changed, from an address of that contact, or from the address itself. The
  name has to be the whole name or alias; a first name alone counts only as an alias.
- **Release:** version in `pyproject.toml`, `package.json`, `Cargo.toml` or `VERSION`, one commit of those files, one annotated tag with the notes. It is refused off the main
  branch, with uncommitted changes, without new commits or when the tag exists. When it fails, the files are put back. It pushes only with `--push` in the command: branch and tag together or neither,
  never with force, to the branch's own server, and then asks the server whether both are there. The model has no tool for it.
