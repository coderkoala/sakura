# `sakura chat`: the conversation in pi

The owner asked for this on 29 December 2026: "can we build the harness for core sakura interactive as a pi fork as well? It must share nothing,
the harness really works, instead, I need you to blow up the tools it can call. Also, approve, deny, and steer should be q w e", then "It needs
fallback. Local lookups can be done without approval."

## Rules

1. **It shares nothing with `sakura code`.** Its own pi (`chat/package-lock.json`), state (`chat/` in the data folder), port, sandbox and broker. A test
   looks for an import of the other. Pi is used as it is published, with one extension of ours, so that a new version of it can be taken over.
2. **Nothing that the model writes runs beside the keys.** Pi's own tools, extensions, skills and MCP are off, `!` is answered with a sentence, and
   neither the project nor the home folder is in the sandbox. This is why a yes may come from pi's interface here, and never in `sakura code`.
3. **Every tool.** The model sees `look_up`, the tools that are always in a prompt, and `cap_use`, which runs any other one by name. Below a message Sakura lists what may
   fit, as in `ask`. The list of tools stays the same through a conversation, because the model server reads its beginning only once.
4. **Looking is free, everything else waits for a key.** This is `policy.py`, not the interface. A model may name paths in the opened folder. Elsewhere in the home folder
   it may look too, except in private places, and a change there shows the whole path on the card.
5. **q approves, w denies, e steers.** `a` and `d` as in the built-in conversation. A key counts when it comes alone, 0.4 seconds after the card or later:
   somebody who writes a word that begins with q has approved nothing. What is typed after e goes to the model instead of a result.
6. **An approval is for what was shown here:** the id and the digest of the card, once. What nobody answered is refused when the conversation ends.
7. **Words from this computer do not leave it.** Which words the owner typed is kept for the whole conversation, also for one that is opened again (`chat.Words`).

## Fallbacks

| When | Then |
| --- | --- |
| pi, Node or bubblewrap is missing, or the model does not start | the built-in conversation opens |
| the model is busy with something else | she says so; quick answers and `/look` work at once |
| the model gives no answer | what this computer has about the question is shown |
| the documentation has nothing | files, notes, papers and history are searched by the same call |

## `code.try`

A program in python, bash or node, in an empty sandbox: no network, no home folder, 2 GB, 30 seconds, and one named file, read-only. It needs no yes because it
changes nothing. The best evidence that we found for small models says that running a candidate answer helps more than asking the model several times.

## Tried for real, 29 December 2026

With the local model at 32K. "How do I exclude a folder called node_modules with rsync?" was looked up in the manual page and tried on a made-up folder (41 s, of which most is
reading the prompt for the first time). A question about `str.removeprefix` was looked up and run (23 s). Before there was a rule for it, the model added up a CSV file by itself and answered another question than the one asked.

## Limits

- One model, one slot, as with `sakura code`.
- `code.try` does not exist where bubblewrap may not make a sandbox.
- Pi's files are 170 MB, a second time.
