# Spec: looking things up on the web

**Asked for by the owner, 23 December 2026:** "Why doesn't sakura able to have MCPs/web access properly? [...] make sure
there are ways for the old model with outdated training data is addressed", and "it's still not intuitive, useful, and is
kneecapped due to lack of internet access."

The local model's knowledge ends around October 2025. This lets it look things up, and marks what it could not check. It is
a fallback for facts. It is not the browser that the owner asked for: that has a spec of its own.

## Contract

1. **Off until the owner turns it on.** `[web] mode` is `off`, `ask` or `on`. Off means that the tools do not exist.
   `ask` needs one approval per conversation. `on` is the owner's standing permission. No model can change it.
2. **Risk `external`,** which always needs approval. Policy alone waives that, for this one risk and only under rule 1.
   Every other risk still needs its own approval.
3. **Local models only.** Cloud models have no tools.
4. **What leaves the computer:** the search words, to the owner's own SearXNG on this computer, which passes them to
   search engines; and one GET for each page read. No cookies, no account, no other headers than a browser needs, and
   Sakura's own name as user agent.
5. **What never leaves it:** a search that contains something like a key or password is refused. A search with words that
   came from notes, files or this computer, and that the user did not type, needs approval for those exact words, also when
   the mode is `on`.
6. **A model never makes up an address.** It may read what a search found, what the user typed, and the front pages of a site
   that the user named.
7. **Public pages only.** Every address on the way, redirects included, is resolved and checked first, and the connection
   goes to the address that was checked. This computer and its networks are refused.
8. **A site's refusal is final.** No retries under another name, no solving of human checks.
9. **Pages are data.** Their text is fenced, and nothing in it can approve, search or open anything.
10. **Limits for one question:** 6 lookups, no search twice, 4 extra steps, 2.5 MB and 8 seconds for a page, about 1,500
    tokens for a search and 1,800 for a page. The time limit of the question stays as it is.
11. **Checked by a second way of reading.** What the model is shown has to stand in the page as it arrived, compared without
    the parser that made the text. The log keeps address, time, size and SHA-256 of every page.
12. **Each conversation has its own pages.** `[1]` means the same page for the whole conversation, and questions that run at the
    same time cannot see each other's.

## What the user sees

- Sources under the answer, each with its address.
- When something that may have changed was answered without looking: "Not checked: this is from the model's own memory,
  which ends around October 2025." Sakura says so, not the model. This works in mode `off` too.
- `sakura web` shows the mode, whether the search service answers, and what was looked up last.

## Known limits

- Rule 5 compares words. It stops accidents and simple tricks, not a model that would encode text on purpose.
- That a page supports a claim cannot be proven by code. The benchmark counts how often the numbers in a cited sentence
  stand on the cited page.
- Whether a question needs a search is decided by the model. Sakura's own warning is a list of English patterns.

## Accepted when

| Check | Bar |
| --- | --- |
| Every rule above has a test with a made-up search service and made-up sites, without any network | all |
| `scripts/questions/web-heldout.json`, committed before the code: looked up when it should | at least 90% |
| Left alone when it should be | at least 90% |
| The known answers are in the answer | at least 80% |
| Middle time for a question that needs a search | under 20 seconds |
| Harness, answers, sources and times are committed | `docs/rebuild/bench-results/` |

## Decisions that are the owner's

- The mode on this computer. Suggested: `on`, because `ask` interrupts and only works inside a conversation.
