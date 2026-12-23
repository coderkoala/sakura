"""Break one rule at a time in a copy, and see whether the tests notice: browser|mcp REPO EMPTY_FOLDER [NAME...]

A change to Sakura's side is tried on tests/test_browser.py or tests/test_mcp.py, one to the browser's driver on repeats.test.js and links.test.js in
browser/tests. The repo is copied once, at the start.
"""
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BROWSER = {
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
 "window words may be searched": ("planner.py", "                    lookups.took([approved.output, approved.error], origin(approved.capability_id), approved.args)\n", "                    pass\n"),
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
MCP = {
 "untrusted tools exist": ("mcp.py", "        for tool in access.trusted(server).values():", "        for tool in ([] if not access.config.servers else access.connection(server).tools.values()):"),
 "another command keeps its trust": ("mcp.py", 'if facts.get("command") != list(server.command) or facts.get("env") != list(server.env):', 'if facts.get("env") != list(server.env):'),
 "other variables keep their trust": ("mcp.py", 'if facts.get("command") != list(server.command) or facts.get("env") != list(server.env):', 'if facts.get("command") != list(server.command):'),
 "a changed tool runs": ("mcp.py", "        if now != tool:", "        if now is None:"),
 "news of a change is ignored": ("mcp.py", 'self.tools_may_have_changed |= method == "notifications/tools/list_changed"', "pass"),
 "left out tools are there": ("mcp.py", 'if tool["name"] not in server.leave_out and name not in taken:', "if name not in taken:"),
 "it trusts without a terminal": ("mcp_cli.py", "if not (sys.stdin.isatty() and sys.stdout.isatty()):", "if False:"),
 "anything is a yes": ("mcp_cli.py", 'if answer not in ("y", "yes"):', 'if answer in ("n", "no"):'),
 "hidden characters are not named": ("mcp_cli.py", "    if hidden:", "    if False:"),
 "a mistake leaves the rest": ("mcp.py", "return McpConfig(path, {name: _server(name, value) for name, value in servers.items()})", "return McpConfig(path, {name: _server(name, value) for name, value in list(servers.items())[:1]})"),
 "programs are looked up": ("mcp.py", 'if not command[0].startswith("/"):', "if False:"),
 "words for a shell": ("mcp.py", 'if word.startswith("~") or re.search(r"\\$\\{?[A-Za-z_]", word):', "if False:"),
 "secrets in the command": ("mcp.py", "        if redact_secrets(word)[1]:", "        if False:"),
 "values in env": ("mcp.py", "        if not VARIABLE.fullmatch(each):", "        if False:"),
 "others may change the file": ("declared.py", "if stat.S_IMODE(info.st_mode) & 0o002:", "if False:"),
 "it gets the whole environment": ("mcp.py", "env = {name: os.environ[name] for name in (*ENVIRONMENT, *self.server.env) if name in os.environ}", "env = dict(os.environ)"),
 "a missing variable is not named": ("mcp.py", "        if lacking:", "        if False:"),
 "calls do not ask": ("mcp.py", 'looks, schema = tool["name"] in server.looks, tool["inputSchema"]', 'looks, schema = True, tool["inputSchema"]'),
 "the server says what only looks": ("mcp.py", 'looks, schema = tool["name"] in server.looks, tool["inputSchema"]', 'looks, schema = _dict(tool.get("annotations")).get("readOnlyHint") is True, tool["inputSchema"]'),
 "the model is not told what asks": ("mcp.py", "        only_looks=looks,", "        only_looks=True,"),
 "private words go out": ("policy.py", "            private = not_typed(capability, args, ctx)", "            private = []"),
 "nobody asks whose words": ("policy.py", 'if source == "model" and ctx.web is None:', "if False:"),
 "one server hears of another": ("web.py", "{to} if to else set()", 'set().union(*self._private.values()) - {""} if to else set()'),
 "a server's own words are secret": ("web.py", "{to} if to else set()", "set()"),
 "words of a call are secret": ("web.py", "self.hide(data, origin, sent)", "self.hide(data, origin)"),
 "a mixed answer is all private": ("web.py", "if len(servers) == 1 and self._private.get(word, servers) <= servers:", "if False:"),
 "a mixed answer is all known": ("web.py", "if len(servers) == 1 and self._private.get(word, servers) <= servers:", "for servers in [{'mcp.notes'}]:"),
 "what it is for is no secret": ("planner.py", 'lookups.hide(about, f"mcp.{server}")', "pass"),
 "it is ended twice": ("mcp.py", 'if not hasattr(self, "_process") or self._closed:', 'if not hasattr(self, "_process"):'),
 "last words with hidden text": ("mcp.py", 'visible(" / ".join(line for line in list(self._errors)[-3:] if line))', '" / ".join(line for line in list(self._errors)[-3:] if line)'),
 "refusals with hidden text": ("mcp.py", 'visible(str(facts.get("message") or "no reason given"))', 'str(facts.get("message") or "no reason given")'),
 "arguments with names that give orders": ("mcp.py", "ARGUMENT_NAME.fullmatch(key) for key in", "True for key in"),
 "nobody says what was left out": ("mcp_cli.py", "        if connection.unusable:", "        if False:"),
 "nobody says that text is hidden": ("mcp_cli.py", "for text in strings(tool)", "for text in [description]"),
 "nothing found is taken as proof": ("planner.py", 'found_nothing(result.output["text"]):', "False:"),
 "hints name what a session forbids": ("shelf.py", "and name not in used and allows(name)]", "and name not in used]"),
 "those that change come first": ("shelf.py", "(not looks(capability), number) for number,", "(name, number) for number,"),
 "an empty search keeps quiet": ("planner.py", "note = self.shelf.elsewhere(self._allows(session_runtime))", "pass"),
 "the hint is among the data": ("planner.py", "result.for_model(),\n                    self.config.max_tool_output_chars,\n                    newest_only=\"view\" if capability_id in BROWSER_IDS else \"\",\n                    note=note,", "{**result.for_model(), \"note\": note},\n                    self.config.max_tool_output_chars,\n                    newest_only=\"view\" if capability_id in BROWSER_IDS else \"\","),
 "every search sends it there": ("planner.py", ' and not result.output.get("results"):', ":"),
 "looking for tools forgets what a server is for": ("shelf.py", '{*args["about"].lower().split(), *shelf.named(args["about"])}', 'set(args["about"].lower().split())'),
 "keys may be named by their folder": ("mcp.py", ' or word.startswith(".")]', "]"),
 "its own folder is secret": ("mcp.py", 'given=" ".join([*server.command, str(Path.home())]),', 'given="",'),
 "its answer is forgotten": ("planner.py", 'lookups.hide(message["content"], facts.get("origin", ""), ', 'lookups.hide(message["content"], "", '),
 "the web tells the servers only": ("planner.py", "reaches_out = any(capability.only_looks for capability in self.registry.list())", "reaches_out = False"),
 "keys may be named": ("mcp.py", "            if secret:", "            if False:"),
 "keys may be named in a sentence": ("mcp.py", "    for word in [text, *words]:", "    for word in [text]:"),
 "keys may be named in code": ("mcp.py", "    text = unquote(text)", "    text = str(text)"),
 "keys behind a link": ("mcp.py", "or word is text and is_sensitive_path(whole.resolve())", ""),
 "arguments are not checked": ("mcp.py", "        if said:\n            raise ArgValidationError", "        if False:\n            raise ArgValidationError"),
 "arguments without end": ("mcp.py", "        if size > MOST_ARGS:", "        if False:"),
 "its paths are made ours": ("mcp.py", "        paths=False,", "        paths=True,"),
 "an approval outlives the tool": ("mcp.py", "        binding_fn=binding,\n", ""),
 "an error is a success": ("mcp.py", '        if result.get("isError"):', "        if False:"),
 "it may ask the model": ("mcp.py", '"id": number, **({"result": {}} if method == "ping" else refusal)', '"id": number, "result": {}'),
 "it may ask the user": ("mcp.py", '        if kind == "input_required":', "        if False:"),
 "an unknown version will do": ("mcp.py", "        if version not in WITH_GREETING:", "        if False:"),
 "an unknown new version will do": ("mcp.py", "elif set(versions) & set(WITH_GREETING):", "elif True:"),
 "one that ends at the first word": ("mcp.py", "            self.close()  # an old one may end at a first word that it does not know\n            self._spawn()\n            return self._greet([], cancel)", "            raise"),
 "a slow one is an old one": ("mcp.py", "            return self._greet([asked], cancel)", "            return self._greet([], cancel)"),
 "one page of tools": ("mcp.py", '            if result.get("nextCursor") is None:', "            if True:"),
 "pages without end": ("mcp.py", "for _ in range(MOST_PAGES):", "for _ in range(9999):"),
 "anything is a tool": ("mcp.py", "                if usable(tool) and len(found) < MOST_TOOLS:", "                if isinstance(tool, dict) and len(found) < MOST_TOOLS:"),
 "nobody tells it to stop": ("mcp.py", '            self._no_longer_wanted([number], "no answer in time")\n', ""),
 "a call without a limit": ("mcp.py", "                if left <= 0:", "                if left <= -5:"),
 "stopping does nothing": ("mcp.py", "if cancel is not None and cancel.is_cancelled():\n                    self._no", "if False:\n                    self._no"),
 "one that hangs is asked again": ("mcp.py", "return not self._ended and not self._silent and", "return not self._ended and"),
 "one that ended is asked again": ("mcp.py", "            if running is not None and not running.alive:", "            if False:"),
 "messages of any size": ("mcp.py", "            if len(line) > MOST_BYTES:", "            if False:"),
 "its children stay": ("mcp.py", "            os.killpg(self._process.pid, which)  # with everything it started", "            os.kill(self._process.pid, which)"),
 "it outlives Sakura": ("app.py", "        self.mcp.close()\n", ""),
 "results with hidden text": ("mcp.py", 'redact_secrets(visible("\\n".join(parts)))[0]', 'redact_secrets("\\n".join(parts))[0]'),
 "results with secrets": ("mcp.py", 'redact_secrets(visible("\\n".join(parts)))[0]', 'visible("\\n".join(parts))'),
 "results of any size": ("mcp.py", "return text if len(text) <= MOST_TEXT else", "return text if True else"),
 "a schema without end": ("schema.py", "or left[0] < 0", ""),
 "a schema that names itself": ("schema.py", "if not isinstance(schema, dict) or depth > 4:", "if not isinstance(schema, dict):"),
 "arguments give orders": ("schema.py", '" ".join(visible(_short(schema, schema if root is None else root, 0)).split())', "_short(schema, schema if root is None else root, 0)"),
}
area, repo, out = {"browser": BROWSER, "mcp": MCP}[sys.argv[1]], Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve()
root = out / ".whole"  # one copy for all of them: an edit in the repo while this runs would look like a rule that was noticed
for part in ("src", "tests", "browser"):
    shutil.copytree(repo / part, root / part, ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
(root / "browser/node_modules").symlink_to(repo / "browser/node_modules")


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
        target, command = copy / "src/sakura" / file, [sys.executable, "-m", "unittest", f"test_{sys.argv[1]}"]
    text = target.read_text()
    if old and text.count(old) != 1:
        return f"?? {name}: found {text.count(old)} times"
    target.write_text(text.replace(old, new) if old else text)
    node = Path(shutil.which("node") or "/usr/bin/node").parent
    try:
        done = subprocess.run(command, cwd=copy, capture_output=True, text=True, timeout=40, env={
            "PYTHONPATH": f"{copy}/src:{copy}/tests", "PYTHONDONTWRITEBYTECODE": "1", "PATH": f"{node}:/usr/bin:/bin", "HOME": str(Path.home() if driver else copy)})
        lines = done.stdout.splitlines() if driver else done.stderr.splitlines()
        failed = [line.split(" - ", 1)[-1][:60] if driver else line.split()[1] for line in lines if line.startswith("not ok" if driver else ("FAIL:", "ERROR:"))]
        if done.returncode and not failed:
            return f"?? {name}: the tests did not run"
    except subprocess.TimeoutExpired:
        failed = ["the tests did not end"]
    shutil.rmtree(copy)
    if not old:
        return f"{'FAILS  ' if failed else 'passes '} {name}: {', '.join(failed[:3])}"
    return f"{'caught ' if failed else 'MISSED '} {name}: {', '.join(failed[:3])}"


only = sys.argv[4:]
slow_first = sorted([(name, change) for name, change in area.items() if not only or name in only], key=lambda item: not item[1][0].endswith(".js"))
slow_first.insert(6, ("with every rule in place", (next(iter(area.values()))[0], "", "")))  # among the others, so that the same load is on it
with ThreadPoolExecutor(12) as pool:  # they mostly wait
    for line in pool.map(run, slow_first):
        print(line, flush=True)
