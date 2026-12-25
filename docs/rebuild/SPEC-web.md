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
   the mode is `on`. The computer's name, the folder and the time zone count as from this computer, and so do earlier
   answers that used a local tool. About 350 very common words, this year and numbers of one or two digits do not count.
6. **A model never makes up an address.** It may read what a search found, what the user typed, and the front pages of a site
   that the user named. Not more of a named site: the rest of an address can carry something out.
7. **Public pages only.** Every address on the way, redirects included, is resolved and checked first, and the connection
   goes to the address that was checked. This computer and its networks are refused, and so is every address that is a number.
8. **A site's refusal is final.** No retries under another name, no solving of human checks.
9. **Pages are data.** Their text is fenced, and nothing in it can approve, search or open anything.
10. **Limits for one question:** 6 lookups, no search twice, 2.5 MB and 8 seconds for a page, about 1,500
    tokens for a search and 1,800 for a page. The time limit of the question stays as it is.
11. **Checked by a second way of reading.** What the model is shown has to stand in the page as it arrived, compared without
    the parser that made the text. A line may lack whole elements of the page, such as a footnote, and nothing else. Lines that
    cannot be confirmed are left out, and a page where that is more than 3 in 10 is not used. The log keeps address, time, size
    and SHA-256 of every page. What the search service says about a page is not checked by anybody. It is shown as a `preview`, only for pages that
    were not opened, and an answer that cites such a page says "not opened" next to it. (added) The numbers in a sentence that names an opened page are looked
    up there. Those that are not on it are listed below the answer: the model converted, worked out or remembered them.
12. **Each conversation has its own pages.** `[1]` means the same page for the whole conversation, and questions that run at the
    same time cannot see each other's.

## What the user sees

- Sources under the answer, each with its address.
- When a number is not on the page that the answer names for it: which one.
- When something that may have changed was answered without looking: "Not checked: this is from the model's own memory,
  which ends around October 2025." Sakura says so, not the model. This works in mode `off` too.
- `sakura web` shows the mode, whether the search service answers, and what was looked up last.

## Changed while building

- An early version gave an address a number as soon as a request for it was shown. A numbered page counts as found, so a model
  could have read any address by asking twice. `test_looking_at_a_request_does_not_make_its_address_known`.
- The first comparison allowed short gaps between any two words. It accepted a sentence put together from two others, and it
  missed that the page reader dropped links on some sites ("The annotations on functions" became "The on functions"). Gaps may now only
  begin and end at a tag. On 24 real pages in 6 languages, 6 of 6,300 lines could not be confirmed.
- Splitting a long page into parts took 12 seconds of computing. It now takes well under one.

## Known limits

- Rule 5 compares words. It stops accidents and simple tricks, not a model that would encode text on purpose.
- That a page supports a claim cannot be proven by code. Only its numbers are compared, and that a number is on the page does not say that it means the same
  there. Numbers up to 12 are left out, since a page may write them as words.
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

## Results

First and only run on the unseen questions, on 23 December 2026, from the clean commit `95fb659b0`:

```
SAKURA_HOME=<an empty one with a verified model> python3 scripts/benchmark_web.py --output docs/rebuild/bench-results/web-heldout.json
```

| | Result | Bar |
| --- | --- | --- |
| Looked up when it should | 12 of 12 | 90% |
| Left alone when it should be | 8 of 8 | 90% |
| The known answer is in the answer | 16 of 16 | 80% |
| Middle time with a search, and the longest | 13.6 s, 35.0 s | under 20 s |
| Numbers in a cited sentence that stand on the cited page, or in what the search service said about it | 99 of 102 | none set |

Twenty questions are few: this says that it works, not how often it fails. All answers were read by hand as well. One gives credit to the
wrong page: "WIRED's best budget Android pick" cites a page of another site. The check of the numbers cannot see that.
The numbers were counted too kindly: 8 of the 102 cite a page that was never opened, and for the others the search service's words counted as well. An
outside review found that. Since then the two are kept apart, and only the page itself counts.
One run before this one stopped at its own safety check, and two more at a mistake in the script, before the first question.

Asked again on the same day, after both reviews and the change of the loop, so no longer unseen:

| | `88a721b74` | `151ed27ca` |
| --- | --- | --- |
| Looked up when it should, left alone when it should be, known answers | 12 of 12, 8 of 8, 16 of 16 | the same |
| Middle time with a search, and the longest | 21.6 s, 39.7 s | 15.6 s, 31.0 s |
| Numbers in a cited sentence that stand on the cited page | 78 of 79 | 70 of 86 |

Records: `bench-results/web-second-run.json` and `web-third-run.json`. The 16 other numbers of the last run were looked up on the pages. Four cite a page that was not opened, which the answer says. Two are
the question's own number and today's date. Ten were converted (prices in ringgit became dollars), worked out or remembered, and still named the page. That is why Sakura
now names such numbers below the answer (rule 11). Below these two sets of answers it would have named exactly those ten.

Where the model's knowledge ends: `bench-results/web-knowledge-end.json`. It knows events up to 21 October 2025 and not the one of
4 November. The file counts 11 of 14 as right, but two of those only name the favourites and say that they do not know the result.

## Decisions that are the owner's

- Words that may always be sent, such as the town for the weather. Today a search with the town from the time zone or a note
  asks each time, unless the user typed it.
- The mode on this computer. Suggested: `on`, because `ask` interrupts and only works inside a conversation.

## Live smoke check (25 December 2026, KDE Plasma Wayland)

A fresh throwaway home (model verified in that home) configured `[web] mode = "ask"` and the real local SearXNG at
`http://127.0.0.1:8888`. `sakura web --json` reported `mode: ask`, `search_url` loopback, `problem: ""` and no recent
lookups. In the gateway, the local `llama-cpp-local` model was asked:

> Who is the current prime minister of Nepal? Please look it up if you can.

The model proposed `web.search` with `{"query": "current prime minister of Nepal", "recent": "month"}` and the gateway
showed `Approval required: web.search` (risk external, exact digest, preview with `leaves this computer: these words,
through http://127.0.0.1:8888 to search engines` and `scope: conversation`). Typing `approve` then `y` recorded the
approval (`used`, `web.search`, preview scope conversation), executed one search, and the gateway carried on to the
starter answer. `web.search` succeeded and verified (`5 pages found, 3 opened...`); its audit output kept `_fetched`
entries for the three opened pages with `asked`, final `url`, `at`, `bytes` and `sha256`. The model's answer named the
current prime minister (Balendra "Balen" Shah) with `sources:` listing the opened Balen Shah Wikipedia page and a page
marked `not opened` with only the search service's words. The audit held two `web.search` records (approval request,
then executed + verified); `sakura web` listed the succeeded search under recent lookups and `sakura audit verify`
returned `ok: True` (2 records). The execution record's `details_json` showed `approved_by: user` and the live model
package digest. No `web.read` call was needed because `web.search` opened the best pages itself.
