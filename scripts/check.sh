#!/bin/bash
# Every test, the evals, the browser driver's own tests and lint, side by side. Prints only results and failures,
# and exits with 1 when something failed. JOBS says how many tests run at the same time.
cd "$(dirname "$0")/.." || exit 1
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:tests
unset SAKURA_HOME
L=$(mktemp -d); trap 'rm -rf "$L"' EXIT
export L
start=$SECONDS

part() {  # one module, or one class of a slow one
  local started=$EPOCHREALTIME code
  python3 -m unittest "$1" >"$L/$1.log" 2>&1; code=$?
  [ "$code" = 0 ] || touch "$L/failed"
  echo "$code $1 $(grep '^Ran ' "$L/$1.log")" >>"$L/summary"
  echo "$(((${EPOCHREALTIME/./} - ${started/./}) / 1000000)) $1" >>"$L/times"
}
export -f part

lint() {
  bash -n shell/sakura.bash && bash -n scripts/install.sh && shellcheck shell/sakura.bash scripts/*.sh && git diff --check && git diff --cached --check
}

# Two halves of the evals. Which categories there are is asked, so that a new one cannot be forgotten here.
halves=$(python3 -c '
from sakura.evals import CATEGORIES
slow = ("egress", "offline")
for half in (slow, [name for name in CATEGORIES if name not in slow]):
    print(*[f"--category {name}" for name in half])')
number=0
while read -r -a half; do
  number=$((number + 1))
  ( python3 -m sakura eval --strict "${half[@]}" >"$L/eval$number.log" 2>&1; code=$?; [ "$code" = 0 ] || touch "$L/failed"
    echo "eval exit=$code $(tail -1 "$L/eval$number.log")"; grep -A 1 -E '^FAILED' "$L/eval$number.log" ) &
done <<<"$halves"

( lint >"$L/lint.log" 2>&1; code=$?; [ "$code" = 0 ] || touch "$L/failed"; echo "lint exit=$code"; cat "$L/lint.log" ) &

if [ -d browser/node_modules/patchright ]; then
  for file in browser/tests/*.test.js; do
    ( node --test "$file" >"$L/$(basename "$file").log" 2>&1; code=$?
      echo "driver $(basename "$file") exit=$code $(grep -E '^ℹ (pass|fail)' "$L/$(basename "$file").log" | tr '\n' ' ')"
      [ "$code" = 0 ] || { touch "$L/failed"; grep -E '^✖|AssertionError|Error:' "$L/$(basename "$file").log" | head -20; } ) &
  done
else
  echo "driver not tested: npm ci --ignore-scripts in browser/ installs what it needs"
fi

# Longest first, so nothing slow starts last. The classes of test_eval and the tests of test_instant go one by one,
# because each of the two takes longer as a whole than all the rest.
python3 -c '
import glob, unittest
names = [path[len("tests/"):-3].replace("/", ".") for path in sorted(glob.glob("tests/test_*.py") + glob.glob("tests/library/test_*.py"))]
def classes(suite):
    for each in suite:
        yield from classes(each) if isinstance(each, unittest.TestSuite) else [f"{type(each).__module__}.{type(each).__qualname__}"]
def methods(suite):
    for each in suite:
        yield from methods(each) if isinstance(each, unittest.TestSuite) else [each.id()]
load = unittest.defaultTestLoader.loadTestsFromName
split = [*dict.fromkeys(classes(load("test_eval"))), *methods(load("test_instant"))]
first = [*sorted(split), "test_remote", "test_terminal", "test_privacy_data", "test_offline_ux", "test_streaming", "test_model_service"]
print(*first, *[name for name in names if name not in first and name not in ("test_eval", "test_instant")], sep="\n")' |
  xargs -P "${JOBS:-7}" -I{} bash -c "part {}" || touch "$L/failed"
wait
awk '{t+=$4; if($1!=0){bad=bad" "$2}} END{print NR" parts, "t" tests, failed:"(bad?bad:" none")}' "$L/summary"
awk '$1!=0{print $2}' "$L/summary" | while read -r name; do
  echo "=== $name"
  grep -E "^(FAIL|ERROR|AssertionError|[A-Za-z.]*Error)" "$L/$name.log" | cut -c 1-600 | head -20
done
echo "$((SECONDS - start)) s, slowest: $(sort -rn "$L/times" | head -4 | awk '{printf "%s %s s, ", $2, $1}' | sed 's/, $//')"
[ ! -e "$L/failed" ]
