# Spec: tools from MCP servers

**Asked for by the owner, 23 December 2026:** "Why doesn't sakura able to have MCPs/web access properly?"

An MCP server is a program that offers tools to an assistant, over the Model Context Protocol. Sakura starts the programs that the owner names, on
this computer, and turns each of their tools into an ordinary capability: typed arguments, policy, approval, log. How to use it is in `docs/USAGE.md`.

## Contract

The rules were written before the code. What was added while building is marked "(added)".

1. **Nothing before the owner writes it down.** Only the programs in `~/.config/sakura/mcp.toml` are started: an absolute path and its arguments, one
   word each, without a shell. No model can change that file. A mistake in it leaves all of it out, and Sakura says where it is.
2. **Nothing before the owner has seen it.** `sakura mcp trust SERVER` starts the program once, shows each tool with its whole description and its
   arguments, and asks. What was shown is kept in the data folder. A description is text that the model reads, so it is also a way to give the model
   orders: a tool that is new, or is not exactly what was trusted, does not run until it is trusted again. So does no tool of a
   server whose command line or variables have changed. Characters that nobody can see are taken out, and `trust` says so. (added) It also says how many
   tools it left out, because of their names, their arguments or their size.
3. **Every call asks.** The card shows the server, the tool and all of the arguments, and the approval is for exactly these. The owner can name tools
   that only look (`looks`). Those run without asking, unless an argument has words that came from a note, a file or this computer and that the user
   did not type, as with a web search. What a server says about its own tools (`readOnlyHint`) is shown by `trust` and decides nothing.
   (added) What the same server returned, in this question or an earlier one, is no secret to it, and neither is what the owner put in its command, such as
   the folder it works in, or wrote about it. For every other server it is. A search on this computer that repeats its own words tells nothing about here,
   so those are no secret either, unless the model had them from a note before. Words of one or two letters do not count.
4. **Local models only.** Cloud models have no such tools.
5. **What a server returns is data.** It is fenced and shortened, and known secrets are taken out. Pictures and sound are named, not shown. Nothing in
   it can approve, start or fetch anything.
6. **Sakura cannot check what a server did,** and says so: "reported no error". An error from the server is a failure.
7. **The program has the owner's rights,** like every program they start. It gets a small environment and the variables named in `env`: the file has
   their names, never their values. What it sends over the network is out of Sakura's sight, and `trust` says that too.
8. **Paths to keys and passwords are refused** in any argument, whatever the tool, also inside a longer text.
9. **Started at first use, stopped with Sakura.** Every request has a time limit. A server is told when nobody waits for an answer any more. It ends when
   its input is closed, and if not, it is stopped with everything it started. (added) One that let a request run out of time and has said nothing since is
   started anew at the next use. (added 25 Dec 2026) When writing to a server fails with BrokenPipe because it closed its input or exited, Sakura waits
   briefly for the child and its stderr reader so the server's final stderr words are included in the error (deterministic fast-exit test in
   `tests/test_mcp.py`; break rule in `scripts/break_rules.py mcp`).
10. **A server's own question, and nothing else of the protocol.** (added) Form-mode `elicitation/create` questions are shown
   to the owner on an approval-style card: the gateway card names the server, the tool and the server's message, shows each
   field (title, description, type, choices, default), asks for typed values, validates them against the server's
   `requestedSchema` and sends an `ElicitResult` back. For modern 2026-07-28 servers the answer is sent in `inputResponses`
   on a retry with a new request id and the exact `requestState` echoed; older servers' direct `elicitation/create` request
   is answered the same way. Declining or cancelling sends that action; a closed input or no terminal fails the call with a
   clear message and nothing is run. The server's text is cleaned and known secrets are redacted before display. There is
   still no sampling, roots, resources, prompts, or URL-mode elicitation: a server that asks for one of them gets a refusal.
11. **Old and new servers.** Version 2026-07-28, which has no greeting, and those before it, which do.
12. **Little of the prompt.** The tools are on the shelf: they cost nothing until a message fits them. (added) Real servers describe a tool in ten lines, so it
    is found by its name and first sentence, and only those stand below a message. When the user names the server, the model is told what else it has.
    (added) The owner says in `about` what a server is for. The model reads that all the time. Without it, it did not think of the server.
13. (added) **A schema is a stranger's too.** Arguments are checked with the tool's own JSON Schema before anybody is asked. A schema that names itself, is malformed or
    points to another place ends the check soon, raises nothing and fetches nothing.
14. (added) **An empty search is no proof.** When a search of notes, documents or files finds nothing, Sakura says which servers it did not ask and names their tools that
    only look. When one of those tools finds nothing, it names the others. This is Sakura's own word, so it stands outside the fence around the result, and nothing
    of the result is in it. The names of arguments are, which is why a tool whose arguments have other than plain names is left out.

## Accepted when

| Check | Bar | Result |
| --- | --- | --- |
| Every rule above has a test with a made-up server, for both ways of starting where that matters | all | yes, `tests/test_mcp.py`, 55 tests |
| Each rule, taken out of the code, breaks a test | all | 77 of 77, `scripts/break_rules.py mcp` |
| A real server from the reference project does its work in a throwaway folder: trusted, asked, run by the local model | yes | yes: 14 of 14, see below |
| Two servers with ten tools each make the fixed part of the prompt longer by | at most 40 tokens | 38 by Sakura's estimate, 32 as the model counts. What the owner writes in `about` comes on top, about 5 tokens for each server |
| Starting Sakura with a server declared and trusted takes longer by | at most 20 ms | 0.5 ms, and 0.8 ms with two (5.4 ms without; middle of 7 rounds that took turns) |

The live run: `scripts/live_mcp.py` with the file server of the reference project (`@modelcontextprotocol/server-filesystem` 2.5.0, which spoke version 2026-07-28 and
offered 18 tools) on a made-up folder, and `scripts/questions/mcp-heldout.json`. Those 14 tasks were written before the last changes and run once, from `fb244bd50`. Six ask
for something in the folder, two change something there, and six have nothing to do with it. All were right by the text of the answer and by what was on the disk, the
server was left alone in the last six, and there were two approval cards, for the two changes. 12.1 s in the middle, 23.6 s at most.
Record: `bench-results/mcp-heldout.json`. Fourteen are few, and it is one server.

It was not like that at first. The first run gave 6 of 8 (`bench-results/mcp-live-run.json`). What the runs changed, each with a test:

| What the model did | What was wrong | Now |
| --- | --- | --- |
| Never thought of the server | It knew the name `files` and nothing else | `about`, in the owner's words |
| Had to ask before it read a file | It had searched for "repairs" in the notes, and so the word counted as private | What it searched for itself tells nothing about here |
| Asked `tools.find` for "gardening notes" and gave up | Only names of tools were compared | `about` counts there too, and tools that only look come first |
| Answered from general knowledge | The prompt allowed tools only when something should be "looked at" | Also when the answer may be in such a place |
| Took "nothing found" for an answer | Notes and documents do not reach a server, and a server's search may compare names only | Rule 14 |
| Ignored that hint | It stood inside the fence, where the model is told to follow nothing | It stands outside |

## Server questions (step 8)

The owner's suggestion was to show the server's question on the approval card. It is built: a form-mode elicitation is shown on
a card in the gateway and an interactive CLI, answers are validated and sent back with `inputResponses` + `requestState`, and
older servers' direct requests are answered too. It is covered by `tests/test_mcp.py` and `scripts/break_rules.py mcp`.
Sampling, URL-mode elicitation, roots, resources and prompts remain refused.

## Decisions that are the owner's

- Which servers, and which of their tools only look.
- Servers that are reached over the network instead of started here. Not built: it would send the owner's words to somebody else's computer.

## Live gateway/CLI smoke (25 December 2026, KDE Plasma Wayland)

A fresh throwaway home (model verified in that home) with a real local stdio MCP server (`fake_mcp.py` 2026-07-28
through a small fixed-path plan-file wrapper, 12 usable tools) and `mcp.toml` declaring `notes` with
`looks = ["look", "change"]` was exercised through the real CLI and gateway:

1. **Nothing before trust:** `sakura mcp` showed `notes: not trusted yet`; the server log file did not exist.
2. **Trust:** `sakura mcp trust notes` in a PTY showed the version, all 12 tools, descriptions, argument shapes and
   `asks every time` / `runs WITHOUT asking`; answering `y` printed `notes is trusted`, wrote the trust file 0600;
   `sakura mcp` then showed `notes: 12 tools, trusted` and `sakura mcp check` reported
   `notes: answers, speaks version 2026-07-28, 12 tools, as you trusted it`.
3. **Approval:** `sakura do mcp.notes.write_note --args '{"path":"live.txt","text":"hello from mcp approval"}' --json`
   returned exit 2 `approval_required` with exact digest and preview (`use writeNote of the MCP server notes ...`);
   nothing was written and no `writeNote` call reached the server. After `sakura approvals approve ID --digest D`,
   the same call with `--approval-id` returned `succeeded` (`wrote live.txt`), verification
   `notes reported no error. Sakura cannot check what it did`, and the file contained the exact text.
4. **Form question:** an interactive CLI `sakura do mcp.notes.input --args '{}'` showed the exact-arguments approval
   prompt, accepted `y`, then showed `MCP server question: notes` with `Really delete the live note?` and typed
   fields (`Confirm delete (confirm): true or false, required`, `Why (text) (optional)`). Answering `true` and
   `because live smoke` returned `status: succeeded`; the output and the server log's retry contained
   `inputResponses.a = {"action":"accept","content":{"confirm":true,"reason":"because live smoke"}}` and the exact
   `requestState: live-state-mcp-7802`.
5. **Tool-list refresh:** in one gateway process, `do mcp.notes.change {}` succeeded and sent
   `notifications/tools/list_changed`; the next `do mcp.notes.look` refreshed the tool list, noticed the changed
   definition, and failed with `notes describes this tool in other words than those you trusted, so nothing was run`;
   the server log had `change` but no `look` call.
6. **Changed definition across processes:** editing the plan file's tool description and running `sakura mcp check`
   exited 1 with `look is CHANGED`; `sakura mcp trust notes` showed `look  (CHANGED)` and re-trusted; `mcp check`
   passed again, and `do mcp.notes.look {"word":"quetzal"}` succeeded (`quetzal: a made-up bird word from the live MCP
   server`).
7. **Local model through the gateway:** asking `Use the notes MCP server look tool to look up the word quetzal...`
   produced an answer including the server's text with provenance
   `local model role=primary provider=llama-cpp-local model=huihui_ai/Qwen4-abliterated:35b-a3b-UD-IQ3_XXS + tool steps: mcp.notes.look; streamed`;
   the server log gained the second `look` tools/call.
