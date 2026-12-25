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
