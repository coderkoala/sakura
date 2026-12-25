# Sakura security model

Sakura is local-first and treats all model output, file metadata, external documents and
command output as untrusted data.

## Boundaries

- Models never receive arbitrary SQL, filesystem or network execution authority. They may only
  call registered typed capabilities with validated JSON arguments. One owner-approved exception
  is `shell.run`: a local-only free-form shell capability that requires exact single-use approval
  every time for the exact command and resolved folder, is `alone=True` (never in plans, tasks or
  jobs), bounds and redacts output, and reports that Sakura cannot verify what it changed. Cloud
  models never get it.
- Every other capability runs fixed argv lists (`shell=False`) or Python APIs; no argument is
  concatenated into a shell string. Interactive Bash shares only its last command line and exit
  code (`SAKURA_LAST_COMMAND`/`SAKURA_LAST_STATUS`, opt-out `SAKURA_SHELL_CONTEXT=0`), never
  command output; local prompts and `?why` use it, cloud models never do.
- An MCP server is a program that the owner declares in `mcp.toml`. It runs with the owner's rights, and Sakura cannot
  see what it does or sends elsewhere. Sakura therefore starts none before the owner has looked at its tools, runs no
  tool that has changed since, asks for every call except those the owner named as only looking, refuses paths to keys
  and passwords in every argument, and treats what a server says, also about its own tools, as untrusted data.
- Text that is piped into a question is data, never input that somebody typed: no line of it is run, saved or approved.
  Only a model on this computer gets it, and it is not kept.
- Python code written by a model for `calc.run` runs only in a separate child process behind a kernel seccomp wall:
  no files, folders, programs, network, signals or threads, with limits of 3 seconds, 400 MB of memory and 4 KB of
  output. The parent keeps the clock and cuts endless output. What was calculated is in the audit record.
- Screen reading (`screen.read`) is off unless `[screen] mode="ask"`; each capture of the active window or
  whole screen requires its own exact approval, is local-model-only, `alone=True`, uses fixed Spectacle/tesseract
  argv, writes the capture only into a private temporary folder deleted before return, returns only cleaned,
  secret-redacted, bounded OCR text, and never stores the image or text in the database, audit, conversation or
  export. The hotkey window (`sakura hotkey`) is presentation only: approvals show exact preview/digest inside the
  window and use the same approval store, executor, policy, verification and audit as the gateway; turns stay in
  memory only.
- The fleet report (`sakura remote fleet` / `remote.fleet`) reads only each declared host's existing
  read-only status facts (load, memory, disk, uptime, failed services); no files, secrets or changes.
- Instant answers without a model run only registered read-only capabilities through the same executor, policy, session
  limits and audit log; they never change anything or use the network. One unexplained word, more than one capability
  fitting, or nothing found by a lookup sends the question to the model. `sakura ask` always asks the model.
- When a local llama.cpp server is unreachable, Sakura may start its installed, package-verified user service once
  through fixed `systemctl --user` argv (no root, downloads, cloud fallback or other provider; a healthy server with a
  missing model is never restarted). When web search is off, a question that needs current web facts gets local search
  words and the `sakura web on` instruction instead of a model guess; piped text is never replaced this way. `?why` and
  `?recap` read only the local audit/model-call stores with secret redaction; `?status` reads local `/proc`/OS facts
  and probes neither the network nor the model server.
- Before a local model answer, Sakura retrieves bounded matching material from normal (non-sensitive, non-expired) notes,
  explicitly indexed documents and text project files under cwd plus configured active projects. Hidden/build/cache
  directories, symlinks, sensitive paths, sensitive notes and session-forbidden sources are skipped; retrieval is never run
  for cloud models or cloud prompts and its excerpts are fenced `<untrusted_data source="local_knowledge">`. The model may
  suggest a note with `memory.save`; `always_approval` policy means even a user-run `sakura do memory.save` needs exact
  approval, and only approval saves the note (source `model`); denial saves nothing. `[assistant]` active project paths are
  local-only prompt facts, never sent to cloud models.
- Credentials stored with `remember secret NAME VALUE` or `remember this as secret NAME` are encrypted with the installed
  `age` binary into the owner's dotfiles secrets store using its public recipient (`secrets/recipients.txt`). Plaintext
  is passed over stdin, never written to a temporary plaintext file, never inserted into `sakura.db`, memory, retrieval,
  audit or output, and is never available to a model. Sakura lists names only and never decrypts `.age` files; use the
  dotfiles `dotfiles-secrets restore` tool for a live copy. The SQLite database itself is unencrypted (owner decision).
- Policy is evaluated outside the model process. Destructive, privilege-escalation,
  external-communication and irreversible actions require approval bound to the exact
  canonical arguments (SHA-256 digest), single-use and expiring. A scheduled job's own retry
  attempts may reuse only the approval that job consumed, bound by `used_by_job`, exact
  capability/arguments and expiry; direct calls and other jobs still get `approval_invalid`.
  Models cannot approve their own requests.
- Model-proposed path arguments are restricted to the current workspace; secret/sensitive
  locations (`.ssh`, `.aws`, `.gnupg`, password stores, `.age`, `.pass`, etc.) are denied
  and skipped by searches.
- Local provider base URLs must be loopback. Cloud providers are never resolved implicitly
  or used as fallback; they require explicit configuration and explicit invocation.
- Success requires independent verification after execution. A zero exit code alone is
  never reported as success.
- `?sakura`/gateway sessions live in memory and are not persisted by default; only explicit `remember` notes persist. `sakura ask --save` opts one CLI exchange into the local conversation store.
- Memory is explicit and separated from conversations, jobs and hash-chained audit
  records. There is no shell-history or arbitrary-file ingestion.
- The optional dotfiles machine profile is untrusted JSON data (never sourced/executed),
  rejects secret-like keys, refuses `.age` paths, and degrades gracefully when absent,
  malformed, outdated or incompatible.

## Reporting

Please report security issues privately to the repository owner rather than opening a
public issue with exploit details. Include the Sakura version (`sakura --version`), the
capability/flow involved, and a minimal reproduction using temporary directories where
possible.
