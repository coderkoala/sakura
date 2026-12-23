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
   started anew at the next use.
10. **Nothing else of the protocol.** No sampling, elicitation, roots, resources or prompts. A server that asks for one of them gets a refusal.
11. **Old and new servers.** Version 2026-07-28, which has no greeting, and those before it, which do.
12. **Little of the prompt.** The tools are on the shelf: they cost nothing until a message fits them. (added) Real servers describe a tool in ten lines, so it
    is found by its name and first sentence, and only those stand below a message. When the user names the server, the model is told what else it has.
    (added) The owner says in `about` what a server is for. The model reads that all the time. Without it, it did not think of the server.
13. (added) **A schema is a stranger's too.** Arguments are checked with the tool's own JSON Schema before anybody is asked. A schema that names itself, is malformed or
    points to another place ends the check soon, raises nothing and fetches nothing.

## Accepted when

| Check | Bar | Result |
| --- | --- | --- |
| Every rule above has a test with a made-up server, for both ways of starting where that matters | all | RESULT1 |
| Each rule, taken out of the code, breaks a test | all | RESULT2 |
| A real server from the reference project does its work in a throwaway folder: trusted, asked, run by the local model | yes | RESULT3 |
| Two servers with ten tools each make the fixed part of the prompt longer by | at most 40 tokens | RESULT4 |
| Starting Sakura with a server declared and trusted takes longer by | at most 20 ms | RESULT5 |

## Decisions that are the owner's

- Which servers, and which of their tools only look.
- Servers that are reached over the network instead of started here. Not built: it would send the owner's words to somebody else's computer.
- A server may want to ask the user something before it goes on, such as "really delete this?". Sakura refuses that today, so such a tool does not work. The
  approval card could show the server's question instead.
