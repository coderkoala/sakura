# Spec: the capability kit

**Asked for by the owner, 23 December 2026:** "Capabilities for ?sakura is too little. I want it broadened, with a
bootstrapping example folder so they can be rapidly developed. Tell me once that's done, and I'll ask deepseek to do it."

So the kit is not a model provider. It is what another author, such as DeepSeek working as a coding agent, needs to add
many capabilities quickly without weakening Sakura.

## What it is

| Part | Where |
| --- | --- |
| The library: one file per subject, found by itself | `src/sakura/library/` |
| What an author imports | `src/sakura/kit.py` |
| The example folder: guide, two worked examples with tests, ideas, a prompt to paste | `examples/capabilities/` |
| Test helpers that cannot touch the real computer | `tests/library_case.py` |
| Commands | `sakura kit new`, `sakura kit check`, `sakura kit try` |
| The shelf: how a model finds one tool among many | `src/sakura/shelf.py` |

## Contract

1. **No new authority.** A library capability is an ordinary `Capability`: typed arguments, policy, approval bound to the
   exact arguments, independent check, audit. The kit only saves typing.
2. **Local models only.** Cloud models have no tools.
3. **No network.** Nothing in the library may connect anywhere until the owner has decided on web access.
4. **Programs run through `kit.run` only:** a fixed name written in the code and declared in `needs`. Shells, interpreters,
   network programs and anything that raises rights are refused by the checker.
5. **A change needs** a preview that says what would happen, a way to undo it, and a check that looks at the computer
   again. A test has to show that a program which claims success and does nothing is not believed.
6. **A capability that only reads leaves nothing behind.** The test helpers compare the home folder before and after.
7. **A broken file stops nothing.** It is left out as a whole, and `sakura health` and `sakura kit check` say why. A file that breaks one of
   the rules for its code (`src/sakura/kit_rules.py`) or still contains `TODO` is not loaded, and nothing in it runs.
8. **The library is code in this repository.** Nothing is loaded from the user's folders, and no model can add to it.

## How a model finds the right tool

A tool costs the local model 60 to 105 tokens of the 8,192 it can read, and the built-in ones already take about 2,000. So library
tools are not listed in the prompt. Three things take their place:

- The fixed prompt names the **subjects** only (about two tokens each).
- Sakura compares the request with each tool's description and example phrases, and lists the few that may fit under the
  newest message: at most 6 tools and 350 tokens. Tools used earlier in the conversation are listed again, so that "and
  now 60" works.
- `tools.find` looks up others. `cap_use` runs any of them by name. The executor sees the real capability and its real arguments,
  so approval cards, digests, session limits and the audit log are the same as for a direct call.

## Accepted when

| Check | Bar |
| --- | --- |
| `sakura kit check` passes for the library and the example folder, inside the normal test suite | all |
| Each rule above has a bad example that the checker or the loader refuses | all |
| 200 capabilities add no more than 350 tokens to a message, and a fixed prompt line that grows by the subject | measured in a test |
| The live model picks the right tool with the right arguments for the phrases in the library | at least 90% |
| The same for phrases written beforehand and kept out of the library | at least 80%, and every miss listed |
| Requests that need no library tool do not call one | at least 95% |
| Harness, raw answers and settings are committed | `docs/rebuild/bench-results/` |

## Decisions that are the owner's

- Whether library capabilities may use the network, once web access is decided.
- Which of the ideas in `examples/capabilities/IDEAS.md` to build, and in which order. The list is a proposal.

## Results, 23 December 2026

Local model: Qwen4 35B IQ3_XXS, 8K context, temperature 0. Harness: `scripts/benchmark_library.py`. Every phrase, answer and
time is in `bench-results/`.

| Set | Right tool and arguments | Left alone where no tool was wanted | Middle time | File |
| --- | --- | --- | --- | --- |
| Unseen phrases, very first run | 17 of 20 (85%) | 10 of 10 | 2.5 s | `library-heldout-first-run.json` |
| Unseen phrases | 19 of 20 (95%) | 10 of 10 | 3.0 s | `library-heldout.json` |
| The library's own phrases | 28 of 28 | | 3.2 s | `library-phrases.json` |

Between the first and the second row only the harness changed: the files that the questions name were missing, so the model
looked for them and the trial had already ended. The one miss left: for "make it a bit quieter, like 25%" the model first
asks how loud it is. The trial counts the first library tool, so that is a miss.

Limits of this evidence: the same agent wrote the library and the unseen phrases, though the phrases came first. 30 phrases
are few, and only 7 tools compete. Measure again when the library has grown.

## Added after the first run (25 December 2026)

`power.profile` (read the active profile) and `power.set_profile` (performance, balanced or power-saver) were added
from `examples/capabilities/IDEAS.md` in `src/sakura/library/power.py`, with `tests/library/test_power.py`. The change
capability uses a preview showing the current profile, requires exact approval, re-checks with `powerprofilesctl get`
and states how to undo it by switching back. `sakura kit check` passes for the whole library (9 capabilities in 6
files plus both examples) and 5 library tests cover it. The phrase benchmark above was not rerun; it remains the
record of the earlier 7-tool library (the shelf prompt and token-budget tests still pass).

Live on the owner's machine in a throwaway home: `do power.profile` returned `performance` and verified;
`which power profile is on` answered instantly; `preview power.set_profile {"profile":"balanced"}` showed the
preview and `modify` risk; no change was executed and the profile stayed `performance`.

### Further added (25 December 2026): screen brightness

`screen.brightness` reads the displays reported by KDE's `org.kde.ScreenBrightness` (label, internal flag, brightness,
maximum and percent) and cross-checks the built-in screen against `/sys/class/backlight/*` when readable.
`screen.set_brightness {percent}` sets the built-in screen through `SetBrightness raw 0`, limited to 5–100% so the
screen cannot go black, with a preview that shows the current brightness, exact model approval, re-check after
setting, and undo text saying to set it back. `src/sakura/library/screen.py` has 5 tests in
`tests/library/test_screen.py`; `sakura kit check` passes the whole library (11 capabilities in 7 files plus examples).
The phrase benchmark was not rerun. Live in a throwaway home: `do screen.brightness` verified `Built-in Screen 100%`,
instant `how bright is the screen` answered `Screen Built-in Screen: 100%.`, preview showed the target and current
value with `modify` risk, and a model-origin `screen.set_brightness` returned `approval_required` without changing the
display (brightness stayed 100%).

### Further added (25 December 2026): temperature

`temperature.now` in `src/sakura/library/temperature.py` reads `/sys/class/hwmon/hwmon*/name`,
`temp*_input`/`temp*_label` (millidegrees converted to °C, values outside -50..200 skipped) and `fan*_input`
(RPM), with label fallback to the sensor file name and a clear `Fail` if no sensors exist. It is read-only, with 3
tests in `tests/library/test_temperature.py`, and `sakura kit check` passes the whole library (12 capabilities in
8 files plus examples). Live throwaway-home check on the real sensors returned CPU `Tctl 63.2°C`, GPU `44°C`, NVMe
`~40.9–41.9°C`, board/wireless sensors and `acpi_fan 2900 rpm`, verified against a second read; instant
`how hot is my cpu` returned the same readings. The phrase benchmark was not rerun.

### Further added (25 December 2026): files checksum and kind

`files.checksum` (`files.py`) runs `sha256sum -- PATH` and returns `path`, `sha256` and `bytes`; its check
independently recomputes SHA-256 and size with Python `hashlib` and the filesystem. `files.kind` runs
`file --brief --mime-type -- PATH` and returns `path`, `mime` and `bytes`; its check runs `file` again and checks size.
Both refuse missing paths/folders with clear messages and use `kit.path` so model requests stay inside their workspace
and sensitive paths stay denied. `tests/library/test_files.py` adds 5 tests; `sakura kit check` passes the whole
library (14 capabilities in 9 files plus examples). The phrase benchmark was not rerun. Live throwaway-home check on a
controlled `report.pdf`: checksum `efb64b...82c24` matched `sha256sum`, kind was `application/pdf`, both 23 bytes, both
verified, and instant `what is the sha256 of report.pdf` gave the same hash.

### Further added (25 December 2026): packages

`packages.info {name}` in `src/sakura/library/packages.py` runs `dpkg-query --show --showformat=...` and returns
`name`, `installed`, `status`, `version` and `architecture` (a missing package is a normal `installed=false`
result); its check re-runs `dpkg-query` and compares. `packages.owner {path}` runs `dpkg --search -- PATH`, parses one
or more owning packages, and fails clearly when no installed package owns the file; its check re-runs `dpkg`.
`tests/library/test_packages.py` adds 6 tests; `sakura kit check` passes the whole library (16 capabilities in 10
files plus examples). The phrase benchmark was not rerun. Live throwaway-home check against real dpkg:
`do packages.info {"name":"bash"}` -> `5.3-2ubuntu1` (amd64) verified; missing package -> `installed=false`
verified; `do packages.owner {"path":"/usr/bin/ls"}` -> resolved path owned by `rust-coreutils` verified; instant
`what version of bash is installed` returned the version line.
