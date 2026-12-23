"""Break one rule of the browser at a time in a copy, and see whether the tests notice: REPO EMPTY_FOLDER [NAME...]

A change to Sakura's side is tried on tests/test_browser.py, one to the driver on repeats.test.js and links.test.js in browser/tests.
"""
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

root, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
M = {
 "looking covers acts": ("policy.py", 'looks = risks == {"external"} and', 'looks = "external" in risks and'),
 "looking needs no yes": ("policy.py", "ctx.web is not None and ctx.web.window_allowed", "ctx.web is not None"),
 "every link is plain": ("browser.py", 'frozenset() if control(ctx, args)["plain"] else frozenset({"modify"})', "frozenset()"),
 "approval without the print": ("browser.py", '''            normalize_fn=_number,
            binding_fn=lambda args, ctx: control(ctx, args)["print"],
            preview_fn=click_preview''', '''            normalize_fn=_number,
            preview_fn=click_preview'''),
 "looks again before the press": ("browser.py", '        if args["control"] not in ctx.seen:', "        if True:"),
 "any address": ("browser.py", "        if not ctx.web.may_open(url):", "        if False:"),
 "secrets are typed": ("browser.py", '        if wanted["secret"]:', "        if False:"),
 "text not read back": ("browser.py", 'if "holds" in output and not _same_text(output["holds"], args["text"]):', "if False:"),
 "reached control not compared": ("browser.py", 'if output["_print"] != wanted["print"]:', "if False:"),
 "no step limit": ("browser.py", "if ctx.web.browsed > STEPS:", "if False:"),
 "page in the log": ("browser.py", "if key not in NOT_LOGGED}", "}"),
 "query in the log": ("browser.py", 'AFTER_PATH.sub(r"\\1", value) if isinstance(value, str) else value', "value"),
 "quotes in logged errors": ("browser.py", "QUOTED.sub('\"…\"', each) if key == \"error\" and isinstance(each, str) else for_the_log(each)", "for_the_log(each)"),
 "plans may hold it": ("plans.py", "        if capability.alone:", "        if False:"),
 "jobs may hold it": ("policy.py", 'if capability.alone and source in ("job", "task"):', "if False:"),
 "old views stay": ("context.py", '            if older["view"] == view:', "            if False:"),
 "a failure drops the view": ("context.py", 'view = newest_only if newest_only and newest_only in (payload.get("output") or {}) else ""', "view = newest_only"),
 "card for what is gone": ("gateway.py", "        if changed:  # the card", "        if False:  # the card"),
 "stop does not hang up": ("browser.py", '                if cancel is not None and cancel.is_cancelled():\n                    raise BrowserError("cancelled", "stopped")', "                if False:\n                    pass"),
 "tools while missing": ("app.py", "self.browser.usable())", "self.browser.enabled)"),
 "window words may be searched": ("planner.py", "                    lookups.hide([approved.output, approved.error])\n", "                    pass\n"),
 "containers are copied": ("firefox.py", "        if origin:", "        if False:"),
 "sync does not ask": ("browser_cli.py", '    if not asked("Copy them?"):', "    if False:"),
 "driver gets everything": ("browser.py", "env={name: os.environ[name] for name in SESSION if name in os.environ}", "env=dict(os.environ)"),
 "a repeat is not on the card": ("browser.py", '    if not times:\n        return ""', '    if True:\n        return ""'),
 "a repeated text is not known": ("browser.py", 'sent = {"text": args["text"]} if args.get("enter") else {}', "sent = {}"),
 "nothing changed is not said": ("browser.py", 'if reply.get("changed") is False else {}', "if False else {}"),
 "old numbers mean something": ("page.js", "load !== read.load || !node ||", "!node ||"),
 "a frame's old numbers too": ("page.js", " || node.role !== was.role || node.name !== was.name", ""),
 "guessed numbers reach things": ("page.js", "        if (!CONTROL_ROLES.has(node.role)) {", "        if (false) {"),
 "the page's mark is shown": ("page.js", "node.ref = node.ref.startsWith(`${load}e`) ? node.ref.slice(load.length) : node.ref;", ""),
 "a slow answer is not waited for": ("driver.js", "at <= pressed + BEGIN_MS", "false"),
 "a new document forgets presses": ("driver.js", "(one.print === known.print || (", "(false || ("),
 "a press fails when the page does": ("driver.js", "if (!did.print) {", "if (true) {"),
 "cancelling is only closing": ("page.js", "? 'thing' : word)).join(' ')", "? '' : word)).join(' ')"),
 "a query is a thing": ("page.js", "url.searchParams.values()].some((text) => readsLikeCommand(text))", "url.searchParams.values()].some((text) => readsLikeCommand(text, THINGS))"),
 "a refused press counts": ("driver.js", "            state.presses = state.presses.filter((one) => one !== made);\n", ""),
}


def run(item):
    name, (file, old, new) = item
    copy = out / name.replace(" ", "-").replace("'", "")
    shutil.rmtree(copy, ignore_errors=True)
    copy.mkdir(parents=True)
    driver = file.endswith(".js")
    if driver:
        shutil.copytree(root / "browser", copy / "browser", ignore=shutil.ignore_patterns("node_modules"))
        (copy / "browser/node_modules").symlink_to(root / "browser/node_modules")
        target, command = copy / "browser" / file, ["node", "--test", "--test-reporter=tap", "browser/tests/repeats.test.js", "browser/tests/links.test.js"]
    else:
        for part in ("src", "tests"):
            shutil.copytree(root / part, copy / part, ignore=shutil.ignore_patterns("__pycache__"))
        (copy / "browser").mkdir()
        shutil.copy(root / "browser/main.js", copy / "browser/main.js")
        target, command = copy / "src/sakura" / file, [sys.executable, "-m", "unittest", "test_browser"]
    text = target.read_text()
    if text.count(old) != 1:
        return f"?? {name}: found {text.count(old)} times"
    target.write_text(text.replace(old, new))
    node = Path(shutil.which("node") or "/usr/bin/node").parent
    done = subprocess.run(command, cwd=copy, capture_output=True, text=True, timeout=120, env={
        "PYTHONPATH": f"{copy}/src:{copy}/tests", "PYTHONDONTWRITEBYTECODE": "1", "PATH": f"{node}:/usr/bin:/bin", "HOME": str(Path.home() if driver else copy)})
    lines = done.stdout.splitlines() if driver else done.stderr.splitlines()
    failed = [line.split(" - ", 1)[-1][:60] if driver else line.split()[1] for line in lines if line.startswith("not ok" if driver else ("FAIL:", "ERROR:"))]
    shutil.rmtree(copy)
    return f"{'caught ' if failed else 'MISSED '} {name}: {', '.join(failed[:3])}"


only = sys.argv[3:]
M = {name: change for name, change in M.items() if not only or name in only}
slow_first = sorted(M.items(), key=lambda item: not item[1][0].endswith(".js"))
with ThreadPoolExecutor(12) as pool:  # they mostly wait
    for line in pool.map(run, slow_first):
        print(line, flush=True)
