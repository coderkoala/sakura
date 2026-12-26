# R48: the owner's repositories

Requirement `R48`. Code: `src/sakura/repos.py`, `src/sakura/repos_cli.py`. Tests: `tests/test_repos.py`.

A repository is named once, as a record of the kind `repo`. Everything else reads git with fixed arguments, without hooks, file monitor,
external diff programs or the network. So "behind" means behind what was fetched last.

- `repos.overview`, `repos.week` (commits by the repository's own `user.email`), `repos.release`, `repos.review`, `repos.handover`.
- `repos.review` names changed code files that no changed test names, new TODO marks and likely leftovers. That is a hint, not a review.
  It also names security risks in the new lines: for Python with the security rules of `ruff`, for JavaScript, shell and Dockerfiles with a few patterns. Nothing is asked over the network, a
  project's own settings cannot switch it off, and without `ruff` it says that Python was not looked at. Go, Rust, Java and PHP have no such rules here.
- `repos.tidy` is the only one that changes something. It always asks, also the owner. The approval holds for exactly those branches at
  exactly those commits; a branch that moved stays. The current branch, the main branch, names like `main`, `develop` or `production`, and branches open in a worktree are never listed.
  A deleted branch comes back with `git branch NAME COMMIT`; the commit is in the preview and the result.
- `repos.fixes` compares an error with those written down, without its numbers, paths and addresses.
- Records of the kind `benchmark` say how a run compares with the one before; more than 5% in the wrong direction is called worse.

Limits: a branch that was merged by squashing is not seen as finished. Nothing is tagged, pushed or asked from GitHub. No migration.
