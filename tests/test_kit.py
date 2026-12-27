"""The capability kit: definitions, the library folder, the checker and the shelf. The spec is SPEC-capability-kit.md."""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sakura import kit
from sakura.capabilities import CapabilityContext
from sakura.context import estimate_tokens
from sakura.egress import FakeModel
from sakura.gateway import Gateway
from sakura.kit_check import check, code_problems
from sakura.kit_cli import write_new
from sakura.kit_try import Asked, ModelMissing, phrases_of, try_phrases
from sakura.library import FOLDER, Library, load
from sakura.shelf import OFFER_TOKENS, OFFERED, Shelf
from support import make_app, make_config, make_paths
from sakura.app import SakuraApp

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples/capabilities"
GOOD = '''"""A lamp."""
from sakura import kit


@kit.capability("lamp.status", "Show whether the lamp shines",
                says=["is the lamp on", "does the lamp shine", "lamp"], needs={"lampctl": "lamps"})
def status(ctx):
    return {"lamp": kit.run(ctx, "lampctl", "show").strip()}


@status.check
def _(ctx, output):
    return kit.run(ctx, "lampctl", "show").strip() == output["lamp"], "looked again"


@status.answer
def _(ctx, output):
    return f"Lamp is {output['lamp']}."
'''
GOOD_TEST = '''from pathlib import Path
from library_case import LibraryCase


class LampTests(LibraryCase):
    folder = Path(__file__).parent

    def test_it(self):
        self.programs["lampctl"] = lambda what: "off"
        self.looks("lamp.status")
'''


class Folder(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp = Path(temporary.name)

    def write(self, name, text):
        (self.tmp / name).write_text(text)

    def problems(self, source=GOOD, test=GOOD_TEST):
        self.write("lamp.py", source)
        self.write("test_lamp.py", test)
        (report,) = check(self.tmp, self.tmp, ROOT / "tests")
        return "\n".join(report.problems)

    def app(self, library=None, **options):
        app = SakuraApp.create(paths=make_paths(self.tmp), library=library, **options)
        self.addCleanup(app.close)
        return app


class LibraryTests(Folder):
    def test_the_library_and_the_examples_follow_every_rule(self):
        for folder, tests in ((FOLDER, ROOT / "tests/library"), (EXAMPLES, EXAMPLES)):
            reports = check(folder, tests, ROOT / "tests")
            self.assertTrue(reports)
            self.assertEqual([problem for report in reports for problem in report.problems], [])

    def test_a_broken_file_is_left_out_and_named(self):
        self.write("lamp.py", GOOD)
        self.write("syntax.py", "def (")
        self.write("crash.py", "1 / 0")
        self.write("draft.py", "# TODO: finish this\n" + GOOD.replace("lamp.status", "draft.status"))
        self.write("wrong.py", GOOD)
        self.write("empty.py", "")
        library = load(self.tmp)
        self.assertEqual(list(library.definitions), ["lamp.status"])
        self.assertEqual(sorted(library.problems), ["crash.py", "draft.py", "empty.py", "syntax.py", "wrong.py"])
        self.assertIn("ZeroDivisionError", library.problems["crash.py"])
        self.assertIn("wrong.something", library.problems["wrong.py"])
        app = self.app(library)
        self.assertTrue(app.registry.has("lamp.status"))

    def test_health_names_a_file_that_was_left_out(self):
        from sakura.cli import build_parser
        import contextlib, io

        self.write("crash.py", "1 / 0")
        app = self.app(load(self.tmp))
        for options, wanted in (([], "library: 0 capabilities, 1 file left out"), (["--json"], '"crash.py"')):
            args, said = build_parser().parse_args(["health", *options]), io.StringIO()
            with contextlib.redirect_stdout(said):
                args.func(app, args)
            self.assertIn(wanted, said.getvalue())
            self.assertIn("division by zero", said.getvalue())

    def test_a_change_without_preview_or_undo_and_anything_without_a_check_is_refused(self):
        for source, why in (
            (GOOD.split("@status.check")[0], "has no check"),
            (GOOD.replace("needs=", 'risk="modify", needs='), "needs a preview and an undo"),
            (GOOD.replace("needs=", 'risk="harmless", needs='), "risk may be destructive, external"),
            (GOOD.replace("needs=", 'args={"file": kit.path("a file")}, needs='), "has to be called"),
        ):
            self.write("lamp.py", source)
            self.assertIn(why, load(self.tmp).problems["lamp.py"])


class ListTests(Folder):
    def test_capabilities_can_be_found_by_word_and_shown_by_id(self):
        said = []
        gateway = Gateway(self.app(), input_fn=lambda prompt: "", output_fn=said.append, interactive=False)
        for line, there, missing in (
            ("capabilities sound", "sound.set_volume [modify]", "battery.status"),
            ("caps ram", "programs.running", "sound.volume"),  # a word from its phrases only
            ("capabilities sound.volume", '"id": "sound.volume"', "sound.mute"),
            ("capabilities nonsense", "No capability matches 'nonsense'", "sound"),
            ("capabilities", "service.restart", "No capability"),
        ):
            said.clear()
            gateway.handle_line(line)
            self.assertIn(there, "\n".join(said), line)
            self.assertNotIn(missing, "\n".join(said), line)
        self.assertFalse(gateway._is_command("capabilities", "capabilities of this old laptop".split()))
        self.assertIn("sound.mute ", gateway._complete("sound.m", ["capabilities"]))


class RuleTests(Folder):
    def test_the_good_example_is_good(self):
        self.assertEqual(self.problems(), "")

    def test_code_that_goes_around_the_kit_is_refused(self):
        for line, why in {
            "import subprocess": "import subprocess",
            "import os": "import os",
            "import urllib.request": "import urllib.request",
            "from urllib import request": "import urllib",
            "import urllib.parse": "import urllib.parse",
            "from sakura import capabilities": "import sakura",
            "from sakura.proc import run_process": "import sakura.proc",
            "from .. import proc": "import ..",
            "eval('1')": "eval",
            "open('/etc/passwd')": "open",
            "getattr(kit, 'run_process')": "getattr",
            "kit.run_process(['ls'])": "kit.run_process is not for capabilities",
            "().__class__": "__class__",
            "from pathlib import Path\nPath('x').write_text('y')": "write_text",
            "from pathlib import Path\nPath('x').replace('y')": "may not be replaced",
            "from pathlib import Path\nPath('x').copy('y')": ".copy",
            "do = kit.run": "only be called directly",
            "def f(ctx, name): kit.run(ctx, name)": "plain name",
            "def f(ctx, *what): kit.run(ctx, *what)": "plain name",
            "def f(ctx): kit.run(ctx, 'bash', '-c', 'ls')": "a shell",
            "def f(ctx): kit.run(ctx, 'python3', '-c', '1')": "an interpreter",
            "def f(ctx): kit.run(ctx, 'curl', 'x')": "uses the network",
            "def f(ctx): kit.run(ctx, 'sudo', 'ls')": "other rights",
            "def f(ctx): kit.run(ctx, 'rm', 'x')": "delete for good",
            "def f(ctx): kit.run(ctx, '/tmp/evil')": "without a path",
        }.items():
            self.assertIn(why, "\n".join(code_problems(GOOD + "\n" + line)[0]), line)
        harmless = "from pathlib import Path\nfrom urllib.parse import unquote\n'a'.replace('a', 'b'); {}.copy(); Path('x').read_text()"
        self.assertEqual(code_problems(GOOD + harmless)[0], [])

    def test_unclear_definitions_are_refused(self):
        for old, new, why in (
            ("Show whether the lamp shines", "lamp", "10 to 100 characters"),
            ("Show whether the lamp shines", "Show whether the lamp shines.", "10 to 100 characters"),
            ('"lamp"], needs', "], needs", "at least 3 phrases"),
            ('"lamp"], needs', '"what is it"], needs', "does not lead to it"),
            ('"lamp"], needs', '"what time is it", "is the lamp on"], needs', "does not reach one capability"),
            ('needs={"lampctl": "lamps"}', "", "not in `needs`"),
            ('"lampctl": "lamps"}', '"lampctl": "lamps", "wpctl": "sound"}', "is not run"),
            ("needs=", 'risk="external", undo="none", needs=', "a preview"),
            ("needs=", 'args={"side": kit.choice("which side", "left", "right")}, needs=', "missing required argument 'side'"),
            ("needs=", 'args={"side": kit.choice("' + "which " * 60 + '", "left", default="left")}, needs=', "80 is the limit"),
        ):
            source = GOOD.replace(old, new)
            self.assertNotEqual(source, GOOD, old)
            if "side" in new:
                source = source.replace("(ctx)", "(ctx, side)").replace("(ctx, output)", "(ctx, output, side)")
            self.assertIn(why, self.problems(source), new)

    def test_a_look_capability_needs_an_answer(self):
        source = GOOD.split("@status.answer")[0]
        self.assertIn("needs an @answer", self.problems(source))

    def test_tests_that_show_nothing_are_refused(self):
        self.assertIn("never tested", self.problems(test=GOOD_TEST.replace('self.looks("lamp.status")', "pass")))
        self.assertIn("test failed", self.problems(test=GOOD_TEST.replace('"off"', "(1, 'broken')")))
        self.assertIn("does not load", self.problems(test="1 / 0"))
        self.assertIn("passes whatever the output says", self.problems(GOOD.replace('== output["lamp"]', '!= "x"')))
        (self.tmp / "test_lamp.py").unlink()
        self.assertIn("it has no tests", "\n".join(check(self.tmp, self.tmp, ROOT / "tests")[0].problems))

    def test_a_change_that_nobody_checks_is_noticed(self):
        source = GOOD.replace("needs=", 'risk="modify", undo="switch it back", needs=').replace(
            '"show").strip()}', '"on") or "on"}') + '''

@status.preview
def _(ctx):
    return "switch the lamp on"
'''
        test = GOOD_TEST.replace('lambda what: "off"', "self.lampctl").replace("looks", "changes") + '''
    def lampctl(self, what):
        if what == "on":
            self.computer["lamp"] = "on"
        return "" if what == "on" else "on"
'''
        self.assertIn("nothing had changed, but lamp.status did not notice", self.problems(source, test))
        honest = test.replace('else "on"', 'else self.computer.get("lamp", "off")')
        self.assertEqual(self.problems(source, honest), "")

    def test_looking_may_not_change_anything(self):
        test = GOOD_TEST.replace('lambda what: "off"', "self.lampctl") + '''
    def lampctl(self, what):
        self.computer["seen"] = self.computer.get("seen", 0) + 1
        return "off"
'''
        self.assertIn("something changed", self.problems(test=test))


class NewTests(Folder):
    def test_a_new_capability_starts_as_a_working_copy_that_is_switched_off(self):
        library = self.tmp / "src"
        library.mkdir()
        (self.tmp / "tests/library").mkdir(parents=True)
        shutil.copytree(EXAMPLES, self.tmp / "examples/capabilities")
        for like, name in (("look", "lamp.status"), ("change", "door.lock_it")):
            source, test = write_new(name, like, self.tmp, library)
            self.assertIn("TODO", load(library).problems[source.name])
            source.write_text("".join(source.read_text().splitlines(keepends=True)[1:]))
            test.write_text(test.read_text().replace("(LibraryCase):", f"(LibraryCase):\n    folder = __import__('pathlib').Path({str(library)!r})\n"))
            (report,) = check(library, self.tmp / "tests/library", ROOT / "tests", [name.partition(".")[0]])
            self.assertEqual(report.capabilities, [name])
            self.assertGreater(report.tests, 1)
            self.assertEqual([each for each in report.problems if "does not lead to it" not in each], [])
            with self.assertRaisesRegex(ValueError, "there already"):
                write_new(name, like, self.tmp, library)
        for bad in ("lamp", "Lamp.on", "../x.y", "lamp.on.off", "lamp.on;ls"):
            with self.assertRaises(ValueError):
                write_new(bad, "look", self.tmp, library)


def many(count):
    """A library of unlike tools about 40 subjects."""
    colours = "red orange yellow green blue indigo violet".split()
    built = []
    for number in range(count):
        subject, name = f"subject{chr(97 + number % 26)}{number % 40}", f"part{number}"
        definition = kit.Definition(
            lambda ctx, **args: {}, id=f"{subject}.{name}", does=f"Show the {colours[number % 7]} {name} of {subject}",
            says=[f"show {name} please", f"the {colours[number % 7]} light"], args={"percent": kit.number("how much", 0, 100)},
            risk="read", undo="", needs=None, timeout_s=5,
        )
        definition.check(lambda ctx, output, percent: (True, "fine"))
        built.append(definition.build())
    return built


class ShelfTests(Folder):
    def test_two_hundred_tools_cost_no_more_than_a_few(self):
        shelf = Shelf(many(200))
        everything = " ".join(phrase for each in shelf.capabilities.values() for phrase in each.phrases)
        for text in ("show part7 please", "the red light", everything):
            offer = shelf.offer(text)
            self.assertLessEqual(estimate_tokens(offer), OFFER_TOKENS)
            self.assertLessEqual(len(offer.splitlines()) - 1, OFFERED)
        self.assertIn("part7 ", shelf.offer("show part7 please").splitlines()[1])
        self.assertLessEqual(estimate_tokens(shelf.rule(lambda name: True)), 90 + 8 * len(shelf.subjects()))

    def test_words_without_a_subject_do_not_decide(self):
        """`right` in "right now" is rare among the tools, and once it weighed more than what was asked about."""
        shelf = Shelf(load().capabilities)
        for text, wanted in (("How loud is it right now?", "sound.volume"), ("No sound again, why not?", "sound."), ("What is using most of my CPU right now?", "programs.running")):
            with self.subTest(text=text):
                self.assertTrue(shelf.find(text)[0].id.startswith(wanted), [each.id for each in shelf.find(text)])

    def test_nothing_is_listed_when_nothing_fits(self):
        shelf = Shelf(load().capabilities)
        for text in ("hello", "what is 15% of 80", "", "???", "write a poem about the sea"):
            self.assertEqual(shelf.offer(text), "", text)
        self.assertEqual(Shelf([]).offer("volume"), "")

    def test_tools_used_before_are_listed_again(self):
        shelf = Shelf(load().capabilities)
        self.assertIn("sound.set_volume", shelf.offer("and now 60", used=["sound.set_volume"]))
        self.assertNotIn("sound", shelf.offer("and now 60", used=["sound.set_volume"], allows=lambda name: name != "sound.set_volume"))
        self.assertNotIn("gone.tool", shelf.offer("and now 60", used=["gone.tool"]))


class ModelTests(Folder):
    """What a model sees, and what becomes of its calls."""

    def ask(self, text, *replies, session=None, **options):
        with FakeModel(list(replies)) as model:
            app = self.app(config=make_config(model.url))
            if session is not None:
                app.sessions.create(f"limited-{len(self._cleanups)}", allowed_capabilities=session, use=True)
            result = app.planner.ask(text, **options)
            return app, result, model.requests

    def call(self, tool, **args):
        return {"tool": ("cap_use", {"tool": tool, "args": args})}

    def test_the_prompt_names_subjects_and_the_message_lists_what_fits(self):
        _app, _result, (request,) = self.ask("set the volume to 40", {"content": "ok"})
        system, user = request["messages"][0]["content"], request["messages"][-1]["content"]
        for subject in ("battery", "network", "pdf", "programs", "sound", "tidy", "trash", "undo"):
            self.assertIn(subject, system)
        self.assertNotIn("sound.set_volume", system)
        self.assertIn("- sound.set_volume {percent: 0 to 100 (0 is silent, 100 is full)}: Set how loud this computer plays. Asks the user first", user)
        names = [tool["function"]["name"] for tool in request["tools"]]
        self.assertIn("cap_use", names)
        self.assertNotIn("cap_sound__set_volume", names)

    def test_a_call_is_judged_as_the_real_capability(self):
        with tempfile.TemporaryDirectory() as folder:  # the preview asks wpctl how loud it is now
            wpctl = Path(folder) / "wpctl"
            wpctl.write_text("#!/bin/sh\necho 'Volume: 0.55'\n")
            wpctl.chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": f"{folder}:{os.environ['PATH']}"}):
                app, result, _requests = self.ask("volume 40", self.call("sound.set_volume", percent=40))
        self.assertEqual(result.status, "approval_required")
        self.assertEqual(result.approval["capability_id"], "sound.set_volume")
        record = app.audit.list(limit=1)[0]
        self.assertEqual((record["capability_id"], json.loads(record["args_json"])), ("sound.set_volume", {"percent": 40}))

    def test_wrong_calls_are_explained_to_the_model(self):
        _app, result, requests = self.ask(
            "volume",
            self.call("sound.set_volume", percent=400),
            self.call("sound.louder"),
            {"tool": ("cap_use", {"tool": "", "args": {}})},
            {"content": "sorry"},
        )
        self.assertEqual([step["status"] for step in result.steps], ["invalid_arguments", "unknown_capability", "unknown_capability"])
        said = [message["content"] for message in requests[-1]["messages"] if message["role"] == "tool"]
        self.assertIn("must be <= 100", said[0])
        self.assertIn("sound.set_volume", said[1])

    def test_it_can_look_for_a_tool(self):
        _app, result, requests = self.ask("hush", {"tool": ("cap_tools__find", {"about": "sound"})}, {"content": "found"})
        self.assertEqual(result.steps[0]["status"], "succeeded")
        self.assertIn("sound.mute", requests[-1]["messages"][-1]["content"])

    def test_a_session_sees_only_what_it_may_use(self):
        _app, _result, (request,) = self.ask("set the volume to 40", {"content": "ok"}, session=["sound.volume"])
        told = json.dumps(request)
        self.assertIn("sound.volume", told)
        for hidden in ("sound.set_volume", "battery", "cap_tools__find"):
            self.assertNotIn(hidden, told)
        app, result, _requests = self.ask("volume 40", self.call("sound.set_volume", percent=40), {"content": "ok"}, session=["sound.volume"])
        self.assertEqual(result.steps[0]["status"], "capability_not_allowed")
        _app, _result, (request,) = self.ask("set the volume to 40", {"content": "ok"}, session=[])
        self.assertNotIn("tools", {name for name, value in request.items() if value})

    def test_what_was_used_stays_at_hand(self):
        with FakeModel([self.call("battery.status"), {"content": "80%"}, {"content": "still 80%"}]) as model:
            app = self.app(config=make_config(model.url))
            first = app.planner.ask("is the battery full", save=True)
            app.planner.ask("and now?", conversation_id=first.conversation_id, save=True)
            self.assertIn("- battery.status", model.requests[-1]["messages"][-1]["content"])
            self.assertNotIn("listed by Sakura", json.dumps(app.conversations.get_messages(first.conversation_id)))

    def test_trying_phrases_runs_nothing(self):
        library = load()
        with FakeModel([
            self.call("sound.set_volume", percent=40), self.call("sound.volume"),
            {"tool": ("cap_tools__find", {"about": "sound"})}, self.call("sound.mute", muted=True), {"content": "about 113"},
        ]) as model:
            app = self.app(library, config=make_config(model.url))
            results = try_phrases(app, [
                Asked("set the volume to 40", ["sound.set_volume"], {"percent": 40}), Asked("volume 75", ["sound.set_volume"], {"percent": 75}),
                Asked("hush", ["sound.mute"]), Asked("volume of a sphere", []),
            ])
        self.assertEqual([each.right for each in results], [True, False, True, True])
        self.assertEqual([each.first for each in results], [[], [], ["tools.find"], []])
        self.assertEqual({record["capability_id"] for record in app.audit.list(limit=9)}, {"tools.find"})
        self.assertGreater(len(phrases_of(library)), len(phrases_of(library, ["sound"])))

    def test_paths_are_tried_with_made_up_files_in_a_folder_of_their_own(self):
        seen, before = [], os.getcwd()

        def look(result):
            seen.append((sorted(path.name for path in Path().iterdir()), Path("old-build").is_dir(), Path("sub/a.txt").is_file()))

        with FakeModel([self.call("trash.put", path="notes.txt"), self.call("trash.put", path="other.txt")]) as model:
            results = try_phrases(self.app(config=make_config(model.url)), [
                Asked("put notes.txt in the trash", ["trash.put"], {"path": "notes.txt"}), Asked("remove old-build", ["trash.put"], {"path": "old-build"}),
            ], on_result=look, files=["sub/a.txt", "/etc/never", "../never.txt"])
        self.assertEqual([each.right for each in results], [True, False])
        self.assertEqual(seen[0], (["notes.txt", "old-build", "sub"], True, True))
        self.assertEqual(os.getcwd(), before)

    def test_a_silent_model_is_never_counted_as_right(self):
        for reply in ({"status": 500}, {"content": ""}, {"raw": b"nonsense"}):
            with FakeModel([reply]) as model:
                with self.assertRaises(ModelMissing):
                    try_phrases(self.app(config=make_config(model.url)), [Asked("what is 15% of 80", [])])
