# R57: GitHub and incidents

Requirement `R57`. Code: `src/sakura/forge.py`, `forge_cli.py`. Tests: `tests/test_forge.py`.

- Commands of the owner only; no tool of the model reaches GitHub. They use the `gh` login and only read. The project is the one the branch is
  pushed to, not the one a copy was made from.
- **`sakura ci`** takes the newest finished run of each workflow. For a red one: the first line in the log that looks like an error, the commits between the
  last green run and the first red one, and a `fix` record that fits. A commit that was both red and green, or green on a second try, counts as wavering.
- **`sakura prs`** sorts by what a pull request waits for. "Ready" means approved or no review needed, checks green and no conflict.
- **`sakura incident`** reads the journal (errors, or warnings of the named services), commits in named repositories, Sakura's own notifications and `deploy`
  records. Alike lines are counted. Known secrets are taken out, but logs can still hold private things: the page says to look before sharing. It is
  written with mode 0600 and goes nowhere.
