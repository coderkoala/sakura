#!/bin/bash
# Every test module, the evals and lint, side by side. Prints only results and failures.
cd "$(dirname "$0")/.." || exit 1
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:tests
unset SAKURA_HOME
L=$(mktemp -d); trap 'rm -rf "$L"' EXIT
start=$SECONDS
( python3 -m sakura eval --strict >"$L/eval.log" 2>&1; echo "eval exit=$? $(tail -1 "$L/eval.log")" ) &
( { bash -n shell/sakura.bash && bash -n scripts/install.sh && shellcheck shell/sakura.bash scripts/*.sh && git diff --check && git diff --cached --check; } >"$L/lint.log" 2>&1; echo "lint exit=$?"; cat "$L/lint.log" ) &
# longest first, so nothing slow starts last
ls tests/test_*.py tests/library/test_*.py | sed 's|tests/||;s|\.py||;s|/|.|' | awk '{print ($0=="test_eval"?0:$0=="test_streaming"?1:$0=="test_model_service"?2:3), $0}' | sort -n | cut -d' ' -f2 \
 | xargs -P 5 -I{} sh -c 'python3 -m unittest {} >'"$L"'/{}.log 2>&1; code=$?; echo "$code {} $(grep ^Ran '"$L"'/{}.log)"' >"$L/summary"
wait
awk '{t+=$4; if($1!=0){bad=bad" "$2}} END{print NR" modules, "t" tests, failed:"(bad?bad:" none")}' "$L/summary"
for m in $(awk '$1!=0{print $2}' "$L/summary"); do echo "=== $m"; grep -E "^(FAIL|ERROR|AssertionError|[A-Za-z.]*Error)" "$L/$m.log" | head -20; done
echo "$((SECONDS-start)) s"
