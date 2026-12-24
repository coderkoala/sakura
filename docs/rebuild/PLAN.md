# Plan: Sakura calculates, answers at once and looks after this computer

The owner had this put here on 24 December 2026 so that DeepSeek can begin. DeepSeek owns all of it, this plan included, and asks the owner directly. "I" is the Claude Code session that wrote it and has stepped down. It covers the reviewer's ideas, your note of 21 December and the open backlog.

## For the agent who builds: start here
1. Read `AGENTS.md`, `SECURITY.md` and `~/dotfiles/HANDOFF-sakura.md` (boundaries and traps).
2. `git -C ~/sakura worktree add ~/sakura-calc -b calc sakura-next`, and work only there. The owner runs `~/sakura`.
3. Do step 1, then stop and report to the owner. Step 2 does not depend on it and may follow on a branch of its own. Steps 3 to 8 wait for the owner's answers below.

- **The owner has not answered the numbered decisions one by one.** Building steps 1 and 2 on branches is fine. Every merge, every push, the private repository and any change to old commits need their word. DeepSeek initiates these when needed, by asking the owner.
- **Never push `~/sakura`:** its only remote is the public Open Interpreter repo. Commits carry the owner's git identity only, no co-author lines.
- Never use the owner's database or run `sakura browser sync`. Leave `claude.remarks` and other agents' processes alone.
- Before a merge: `scripts/check.sh` is green, and `scripts/break_rules.py` has the new rules. A missed bar is reported as it is.
- Measure in a throwaway home: `SAKURA_HOME=$(mktemp -d) python3 bin/sakura models verify primary`, then the same `SAKURA_HOME`. The model server has one slot, so one measurement at a time.

### Notes for step 1 (`calc.run`)
- Trial code: `prototypes/child.py` is the wall, `prototypes/try.py` runs examples and ways out. Neither is part of Sakura. Tried on x86-64 only, with Python 3.12 and 3.14.
- 18 ways out were refused: files, folders, commands, fork, exec, writing, output 2, sockets, signals, libc and raw calls, io_uring, ptrace, x32 calls, threads, taking the wall down. Not all are in `try.py`; make each a test. Not tried: 32-bit calls through `int 0x80`.
- The parent has to cut the output and keep its own clock. The limit on processor time alone let endless output run for 18 s, and would not end a wait that uses no processor time.
- It is a built-in with risk `read` and `model_local_only`. The rule against interpreters in `kit_rules.py` stays. `ArgSpec` refuses line breaks in a `str` (`capabilities.py`), so the code needs a text argument with several lines.
- Allow imports of modules that are loaded anyway: the model wrote one in 6 of 19 programs. Pass `today` in, and fix the random seed.
- The line about numbers that were not calculated is like `doubts` in `web.py`, which does it for pages.
- 8 questions without a calculation called it once needlessly (free disk space).
- Used up as final questions: strawberry, interdependence, possessiveness, antidisestablishmentarianism, words in a sentence, 48271 x 9137, 17.5 % of 23,480, days between dates, weekday of a date, loan payment, monthly savings, sums of bills, standard deviation, mod, days until, weekdays in a period, committee of 5 from 23, 3987 to the power of 3.

### Notes for step 2 (instant answers)
- The full rules, the trial results and the used-up questions are in `~/.slag.workflow`, entry "R23 count fixed, revised rule for instant answers".
- It goes between `route_remote` and the model, in `_run_dispatch` (`cli.py`) and `_ask` (`gateway.py`).
- `says` already takes `(phrase, args)`, but `build()` in `kit.py` drops the arguments.

## How every step goes
- Rules and practice questions first, then the code, on its own branch and never inside `~/sakura`.
- Whoever builds a step does not write its final test questions. DeepSeek decides with the owner who writes them. They run once, after the code is committed.
- Every rule gets a test, and I take each rule out once to see that a test notices.
- You decide on every merge and every push.
- Piped text took two hours from the written rules to the merge. I expect steps 1 and 2 to take about that each. I have no basis yet for the later ones.

## Step 0: a safe place for the code
- Create a private GitHub repository `sakura-next` and push `~/sakura` there. It has no copy on GitHub today.
- First take the co-author lines out of three commits of 22 December, and keep the old ones under a local tag.

## Step 1: a calculator for the model
- The model writes a few lines of Python. Sakura runs them and hands back the exact result.
- I tried it today with a throwaway version, on 19 questions: 16 right without it, 19 with it.
- Of the three misses, one was a miscounted letter and two were a few rupees off. Answers over 15 seconds went from 6 to 1.
- It can't reach files, the network or other programs. The Linux kernel enforces that. I tried 18 ways out, and all were refused.
- Limits: 3 seconds, 400 MB, 4 KB of output. Without that wall there is no calculator, and cloud models never get it.
- What ran is in the audit log, and `SECURITY.md` says that this exists.
- A number that is neither in the question nor calculated gets named in one line below the answer.
- Done when 18 of 20 unseen questions are right, more than without it, and it is rarely used needlessly (at most 1 in 10).

## Step 2: instant answers without the model
- Under a second, also when the model is off or not set up.
- This computer: disk, memory and GPU together, ports, services, installed programs, running programs, battery, network, sound, git.
- Your things: "where is my cv" and "find notes about deploy" show paths and lines from files, notes and documents.
- Numbers: counting letters and words, sums, percentages, units, days between dates, times in other zones.
- The clock too: asked for the time today, the model got the time right and the year wrong (2024).
- "Convert this file" shows the command and runs nothing.
- One word that doesn't fit sends the question to the model. "How many rs are in a dollar" may mean rupees, and "what is 9/11" isn't a sum.
- `sakura ask` always asks the model, as the way out of a wrong instant answer.
- Done when 32 of 40 unseen questions are answered right, and at most 1 of 40 look-alikes is caught by mistake.

## Step 3: never a dead end
- First split the two biggest files, `cli.py` and `gateway.py`, without changing what they do.
- If the model is off, Sakura says so at once, shows what it knows without it, and starts it.
- If an answer needs the web and the web is off, you get the search words instead of a guess.
- A bare `?` shows three examples that fit this computer and folder. New users get a short tour.
- `?why` explains the last error, `?recap` says what Sakura did today, `?status` is one line.
- `? and tomorrow?` goes on with the last conversation. Since 3b82e1574 nothing is saved by default, so ask the owner first where the last exchange may be kept.

## Step 4: your own knowledge first
- Before the model answers, Sakura searches notes, documents and project files, and shows path, line and date.
- "What did we decide about X" gets an answer with its source. Today the model sometimes answers from general knowledge although your notes have it.
- The model may suggest a note. It is saved only after you approve it.
- Answers come in your style and language, English or Nepali, and know your active projects.

## Step 5: check-ups that only look
- "Is this computer all right": disk, memory, temperature, failed services, log errors. Verdict first, then up to five findings and the next step.
- What fills the disk, whether the last backup can be read, what is going on in this project, what an app's log says.
- Comparing two documents or two spreadsheets.

## Step 6: tidying up, with a way back
- Cleaning the disk, sorting files, converting many files, merging and splitting PDFs.
- Always a preview, your approval and a check afterwards. Deleting only goes to the trash.
- `?undo` takes back the last thing Sakura did, where that is possible.

## Step 7: work that runs by itself
- Schedules with retries, pause and a notification, such as "deploy at 22:00".
- Commands on this computer, declared like the remote ones, and what happens when one fails.
- Named routines: morning, full disk, preparing a share.

## Step 8: finish what is built, and the bigger wishes
- Browser: improve it and measure again with new tasks. It got 9 of 12, and 10 were wanted.
- MCP: show a server's own question on the approval card.
- Reading the screen, a report on all your computers and a hotkey window each need their own decision first.

## Left out on purpose
- Separate tools for percentages, loans, statistics or prime factors. The calculator does all of these.
- Judging code by forbidden words, as the reviewer suggested. Five of their ten "safe" modules lead straight back to the system.
- Forcing the model to calculate in a second round. It used the calculator by itself in all 19 questions.
- Running every calculation twice. That doesn't find a misread question.

## Decisions before I start
1. Is the order right, or should something come earlier?
2. May Sakura run calculations that the model wrote, inside that wall? I suggest yes.
3. Create the private repository, and clean the three commits first? I suggest yes to both.
4. Instant answers as described? I suggest yes.
5. Commit the three dotfiles changes that aren't mine (Antigravity's lines and `claude/settings.json`), or leave them?

## Decisions for later steps
6. May Sakura start the model server by itself? I suggest yes.
7. May your shell tell Sakura the last command and its exit code, never its output? I suggest yes, off until you turn it on.
8. How long does an approval for later count? I suggest one run, ending a day after its time.
9. Web search: always on, or ask each time? I suggest asking. Are there words that may always be sent?
10. Browser: may it look without asking, and which sign-ins may it copy? I suggest no, and all but bank and mailbox.
11. MCP: which servers and folders, and which of their tools only look? I suggest yes to showing a server's question.
12. Remote: which computers, and does your deploy script run there or here? Are one approval per plan and typing the host's name for production right?
13. Which leftovers of the old Sakura do you still need? May the service file stay readable for every user? I suggest yes.
14. Should the model ever run free shell commands again? I suggest no.
