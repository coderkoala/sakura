# Spec: step 3 — never a dead end

Rules and practice questions for PLAN step 3. They were written before the code that implements them.

## Contract

1. **The split changes nothing.** `cli.py` and `gateway.py` keep their public entry points (`main`, `build_parser`,
   `Gateway`, `ask_on_screen`, `clean`) as re-exports of focused modules. Every existing test, eval and rule-break check
   must pass against the split before any new behavior is added.
2. **A model that is off is never a dead end.**
   - An ask that reaches a local `llama_cpp` provider whose health check fails tries the installed user service once
     through `ModelServiceManager.start()` (fixed `systemctl --user` argv, installed unit, verified package; no downloads,
     no root, no cloud fallback). It never starts a cloud provider, an OpenAI-compatible provider, or a service whose
     configured model is merely absent from a healthy server.
   - The reply says at once that the model is off and what happened to the start: started, could not start (with the
     reason), or not installed/verified with the next command. It also shows three examples that fit this computer and
     folder, through the same chooser as a bare `?`.
   - A health failure is recorded as a `model_calls` error row (with the provider/model/locality and why) so `?why`
     can explain it later.
   - Verification failures keep their explicit `sakura models verify` instruction and never attempt a start.
3. **Web search off gives search words, not a guess.**
   - When `[web] mode = "off"`, a question that the existing changing-world detector says needs current web facts is
     answered without calling a model. The answer contains `Search words: <words>` and `sakura web on`; provenance says
     this was a search handoff and no model answer was produced.
   - Stable questions still go to the model. Web modes `ask` and `on` keep their existing behavior. Text piped in with
     the question is not replaced by a handoff, because the answer may be in the text.
   - The search words are the question with surrounding whitespace, quotes, a trailing question mark and leading polite
     phrasing removed; they are deterministic and never include anything not in the question.
4. **A bare `?` shows three examples that fit this computer and folder.**
   - Always exactly three distinct `?` examples: one folder example (git status in a git checkout; converting a media
     file when the folder has one; otherwise a bounded file search), one machine storage example, and one one-line
     status/clock example.
   - The examples appear at the top of the gateway (interactive and plain).
   - A new user (empty home: no memories, conversations, audit records, and no tour marker) gets a short tour of `?`,
     `?why`, `?recap`, `?status`, `?sakura` and `sakura ask`. The marker is stored in `session_state` as
     `ui.tour_seen`; the tour is shown once.
5. **`?why`, `?recap`, `?status`.**
   - `?why` explains the latest failure from either the audit log (any status except `succeeded`, `preview`,
     `approval_required`) or `model_calls` (any status except `ok`, `tool_calls`), whichever is newer. It names when,
     what, the error, and a next step or command. With no failure on record it says `No error is on record.`
   - `?recap` summarises what Sakura did today by the computer's local date: actions and successes/failures from audit
     records, grouped by capability, the newest actions, and model call counts. With nothing today it says
     `Nothing recorded today.`
   - `?status` prints exactly one line: host, free/total memory, free/total root disk, load average, configured default
     role/model and locality, and web mode. It probes neither the network nor the model server and writes no audit record.
   - All three work from the shell through `?why`, `?recap`, `?status`, and in the gateway; unknown arguments show usage.
6. **`? and tomorrow?` waits for the owner.** Nothing is saved by default since `3b82e1574`; where a last exchange may
   be kept across processes is an owner decision. No implicit transcript or new persistence is added in this step.

## Practice questions (not a held-out set)

`scripts/questions/step3-practice.json` contains examples used while building: questions that need the web with web off,
stable questions that must still reach the model, and examples of a dead-end machine with no model service installed.

## Live model service status and auto-start smoke (25 December 2026, KDE Plasma Wayland)

A fresh throwaway home (`SAKURA_HOME`, `SAKURA_SYSTEMD_DIR` temp folder) defined a local `llama_cpp` provider/model
package on loopback port `18083`, with a tiny fake model file verified by the real `sakura models verify primary`
(`status: verified ok=yes`). To protect the owner's real systemd user service, a logging fake `systemctl` and a tiny
local OpenAI-compatible model server were put first on `PATH`/started by that fake service manager; the real CLI,
service manager, package verification, unit rendering/install, status probing, planner auto-start/error handling and
model-call audit ran unchanged.

- `sakura models service install --json` wrote the throwaway unit (mode `0600`, real `ExecStart` containing the
  configured binary/model, `next_steps` printed) without invoking systemctl.
- `sakura models service status --json` before starting reported `installed=true`, `unit_matches_config=true`,
  systemd `available=true`, `active=false`/`inactive`, and endpoint `reachable=false`, `health_ok=false` with
  `Connection refused`.
- The first `sakura ask hello --no-stream --json` exited 3 with `model_unavailable`, called `model_start =
  {attempted: true, ok: true, unit: sakura-llama-server.service}`, said `the local model server was not running;
  Sakura started it. Ask again in a moment`, returned three examples, and the fake systemctl log showed
  `systemctl --user daemon-reload` then `systemctl --user start sakura-llama-server.service`. The throwaway local model
  server came up on `127.0.0.1:18083`.
- `sakura models service status --json` then reported systemd `active=true`, `active_state=active`,
  `sub_state=running`, endpoint `reachable=true`, `health_ok=true`, `model_present=true` (`1 models`). The next
  `sakura ask "Say hello in one short sentence." --no-stream --json` succeeded with the local answer
  `hello from the started local model`, model `test-model`, locality `local`, and the throwaway server received
  `POST /v1/chat/completions` with `stream: false`.
- After `sakura models service stop --json`, a `sakura ask` with `systemctl start` forced to fail exited 3 with
  `model_unavailable`, `model_start = {attempted: true, ok: false, error: "systemctl failed (exit 5): ..."}`,
  `could not start the service` in the error and three examples retained. `model_calls` recorded the first error
  ("Sakura started it"), the successful call, and the start-failure error.
- The owner's real `~/.config/systemd/user/sakura-llama-server.service` hash and running `llama-server --port 8080`
  process ids were identical before and after; no real `systemctl` was called.
