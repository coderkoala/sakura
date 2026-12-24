# Writing capabilities for Sakura

A capability is one thing Sakura can do on this computer, such as `sound.set_volume`. This folder has what you need to
write many of them quickly: two worked examples to copy, a list of ideas, and commands that check your work.

| File | What it is |
| --- | --- |
| `bluetooth.py`, `test_bluetooth.py` | the example that only looks |
| `theme.py`, `test_theme.py` | the example that changes something |
| [`IDEAS.md`](IDEAS.md) | what to build, with commands that were tried on this computer |
| [`PROMPT.md`](PROMPT.md) | what to paste to an agent that writes them |

The files here are examples and are not loaded. The real ones are in `src/sakura/library/`, one file per subject.

## The loop

```bash
export SAKURA_HOME=$(mktemp -d)                    # never work in the owner's own database
./bin/sakura kit new lamp.status --like look       # or --like change: copies an example and its test
$EDITOR src/sakura/library/lamp.py tests/library/test_lamp.py   # make them yours, then delete the TODO line
./bin/sakura kit check lamp                        # every rule, and your tests. Half a second
./bin/sakura do lamp.status                        # only for one that looks: does it work for real?
./bin/sakura preview lamp.switch --args '{"on": true}'          # one that changes something: only the preview
```

A subject that has a file already gets its new capability in that file, next to the others.

Run the real program yourself before you write the code, and copy what it prints into the test. Most mistakes are made by
guessing that output.

## The rules

`kit check` tests these, and so does the test suite. Do not work around them. If a rule is in your way, say so.

1. **One file, one subject.** `lamp.py` holds `lamp.status` and `lamp.switch`. The only import from Sakura is
   `from sakura import kit`. Of Python itself, only modules that cannot start programs or use the network.
2. **Programs run through `kit.run`.** The name stands in the code and in `needs`. No shells, no interpreters, nothing
   that gets more rights, nothing that uses the network, nothing that deletes for good.
3. **Only programs change things.** Python may read files, but never write, move or delete them. `mkdir`, `cp
   --no-clobber` and `gio trash` do that, so a test can show what happens when a program only claims success.
4. **Never trust a program's word.** `check` looks at the computer again, in another way where there is one. It gets the
   output and must notice when that is wrong.
5. **A change needs three more things:** a `risk`, an `undo`, and a `preview` that says what will happen and how it is
   now. The preview must not change anything.
6. **Limits on everything.** Numbers have a smallest and a largest value, words come from a list where possible, and
   text is short. Paths are called `path`, `input`, `output` or `root`: only under these names does Sakura keep a model out
   of private folders.
7. **Say what went wrong** with `raise kit.Fail("this computer has no battery")`. The user reads that sentence.
8. **Nothing private.** No passwords, keys or tokens in what you return. It goes to the local model and into Sakura's
   log.

Which `risk`? `read` looks. `modify` can be undone. `destructive` loses data, `irreversible` cannot be taken back,
`privileged` needs special rights. A model needs the user's approval for all but `read`.

## What `kit` has

| | |
| --- | --- |
| `kit.capability(id, does, says=, args=, risk=, undo=, needs=, words=, timeout_s=)` | defines one. `does` is one line for the user and the model; `words` maps other words for the same thing (`{"ram": "memory"}`) |
| `@look.answer` | for a read-only capability: a short plain answer for instant answers, or `None` to fall back to the model (must be present on every read-only capability) |
| `kit.number(about, low, high, default)` | a whole number |
| `kit.choice(about, "a", "b", default=)` | one of a few words |
| `kit.yes_no(about, default)`, `kit.text(about, longest)`, `kit.path(about)` | the other arguments |
| `kit.run(ctx, "program", ...)` | runs it and returns what it printed, in English. Fails by itself when the program does |
| `kit.read("/sys/...")`, `kit.find("/sys/.../BAT*")` | system files |
| `kit.wait(ctx, lambda: ..., seconds)` | looks again until it is so |
| `kit.Fail("why")` | what went wrong |
| `kit.missing(Path(path))` | "there is no ...", with what is there under nearly the same name: `raise kit.Fail(kit.missing(Path(path)))` |

An argument with a default may be left out. Your function gets `ctx` and then the arguments by name, `check` gets `ctx`,
the output and the arguments, and `preview` gets `ctx` and the arguments.

## Tests

`LibraryCase` is a made-up computer, so a test can never touch the real one. Fill `self.computer` with what your programs
remember, and give each program a function in `self.programs`. System files are written with `self.file(name, text)`, and
the user's files go into `self.home`.

| | |
| --- | --- |
| `self.looks("lamp.status")` | runs it and returns the output. Also makes sure that nothing changed and that `check` notices a wrong output |
| `self.changes("lamp.switch", on=True)` | also makes sure that a model has to ask first, and that a program which only claims success is not believed |
| `self.preview("lamp.switch", on=True)` | the sentence on the approval card |
| `self.fails("lamp.status")` | the sentence that the user reads when it does not work |

Every capability needs one `looks` or `changes`, and a test for what usually goes wrong: the program is missing, nothing is
connected, the output is in an unexpected form.

## Phrases

The model sees a tool only when Sakura lists it below a message, and Sakura finds it by words. So `says` decides whether
a capability is ever used.

- Write what a person types, in their words: "why is there no sound", not "query audio state".
- Give three to six that differ from each other. Name the thing in several ways: ram and memory, processor and cpu.
- For arguments, give the values that should come out: `("volume 75%", {"percent": 75})`.
- Every phrase is also an example for instant answers without a model: `kit check` makes sure each example reaches its own capability with the declared arguments and no other capability. Write natural questions, and add other words for the same thing with `words={"ram": "memory"}`. A read-only capability needs `@capability.answer` with a short plain answer; return `None` when there is nothing to say so the model gets the question.
- `kit try lamp` says your phrases to the local model and shows what it picks. Nothing is run. It takes about three
  seconds each, and needs `./bin/sakura models verify primary` once.
- Never copy phrases from `scripts/questions/`. They test whether the library works for words it has not seen.

## Before you commit

- [ ] `./bin/sakura kit check` says "all fine"
- [ ] `PYTHONPATH=src python3 -m unittest discover -s tests` and `./bin/sakura eval --strict` pass
- [ ] You ran every capability that only looks for real, and compared it with what you see on the computer
- [ ] The commit names what a user can now do, and lists what you could not try
