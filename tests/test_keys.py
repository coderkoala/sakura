import json
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sakura import keys
from sakura.talk import words
from support import make_app


class WordsTests(unittest.TestCase):
    def test_what_is_said_for_a_key(self):
        for text, wanted in (
            ("Scroll down.", {"which": "down"}), ("Scroll down a bit", {"which": "down"}), ("Page down three times.", {"which": "down", "times": 3}), ("Please scroll back up", {"which": "up"}),
            ("Scroll to the bottom.", {"which": "bottom"}), ("Go to the top of the page.", {"which": "top"}), ("Go to the next tab.", {"which": "next_tab"}), ("Next tab", {"which": "next_tab"}),
            ("Switch to the previous tab", {"which": "previous_tab"}), ("Go back one page", {"which": "page_back"}), ("Reload the page.", {"which": "reload"}), ("Press escape", {"which": "escape"}),
        ):
            self.assertEqual(keys.meant(words(text)), wanted, text)
        for text in ("Go back.", "Next.", "Go on.", "Write down the page.", "Turn it down.", "What is the last tab?", "Press enter.", "Page.", "Go to the shop.", "Close the tab."):
            self.assertIsNone(keys.meant(words(text)), text)

    def test_what_is_dictated(self):
        for text, wanted in (("Type hello world.", "hello world"), ("Please type: I'll be there. See you!", "I'll be there. See you!"), ("Type I am late. Start without me.", "I am late. Start without me."), ("type नमस्ते", "नमस्ते")):
            self.assertEqual(keys.dictated(text), wanted)
        for text in ("Type it again.", "Type of battery?", "Which type of battery is that?", "Type a letter to Hari.", "Type", "Typed hello.", "What did I type?"):
            self.assertIsNone(keys.dictated(text), text)


class KeysTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = make_app(Path(tmp.name).resolve())
        self.addCleanup(self.app.close)
        self.answer, self.handed = {"done": True, "token": "one"}, []
        patch = mock.patch.object(keys, "run_process", self.child)
        patch.start()
        self.addCleanup(patch.stop)

    def child(self, argv, **more):
        self.assertEqual(argv[:2], ["/usr/bin/python3", "-I"])
        self.handed.append(json.loads(more["input_text"]))
        return SimpleNamespace(stdout=json.dumps(self.answer), stderr="", returncode=0)

    def do(self, name, actor="user", source="deterministic", **args):
        return self.app.executor.execute(name, args, actor=actor, source=source, ctx=self.app.executor.context())

    def test_the_permission_is_kept_for_the_next_time_and_only_for_the_owner(self):
        self.answer = {"asked": True, "token": "one"}
        self.assertFalse(keys.allowed(self.app))
        done = self.do("keys.write", text="hello")
        self.assertEqual((done.status, done.output["pressed"]), ("succeeded", False))
        self.assertIn("say it once more", keys.told(done.output, "Done."))
        place = self.app.paths.data_dir / "keys-token"
        self.assertEqual((place.read_text(), stat.S_IMODE(place.stat().st_mode)), ("one", 0o600))
        self.answer = {"done": True, "token": "two"}
        self.assertTrue(self.do("keys.press", which="next_tab", times=2).output["pressed"])
        self.assertEqual(self.handed[1], {"token": "one", "keys": [[29, 109], [29, 109]]})
        self.assertEqual(place.read_text(), "two", "each permission is good for one time")

    def test_a_no_at_the_screen_presses_nothing(self):
        self.answer = {"error": "it was not allowed at the screen", "token": ""}
        done = self.do("keys.write", text="hello")
        self.assertEqual(done.status, "failed")
        self.assertIn("not allowed at the screen", done.error)
        self.assertFalse(keys.allowed(self.app))

    def test_no_model_job_or_task_presses_a_key(self):
        for actor, source in (("model", "model"), ("user", "job"), ("user", "task")):
            for name, args in (("keys.press", {"which": "down"}), ("keys.write", {"text": "hello"})):
                self.assertEqual(self.do(name, actor, source, **args).status, "denied")
        self.assertEqual(self.handed, [])
        self.assertFalse({"keys.press", "keys.write"} & {each["function"]["name"].replace("__", ".").removeprefix("cap_") for each in self.app.registry.openai_tools()} if hasattr(self.app.registry, "openai_tools") else set())

    def test_nothing_sends_or_runs_what_was_written(self):
        for text in ("rm -rf x\n", "a\tb", "a\x1bb", "a\rb"):
            self.assertNotEqual(self.do("keys.write", text=text).status, "succeeded", repr(text))
        self.assertEqual(self.handed, [])
        self.assertFalse({28, 96} & {code for codes in keys.KEYS.values() for code in codes}, "the two Enter keys")

    def test_what_was_written_is_not_kept_in_the_records(self):
        self.do("keys.write", text="my secret sentence")
        self.assertNotIn(b"my secret sentence", b"".join(each.read_bytes() for each in self.app.paths.data_dir.glob("sakura.db*")))


if __name__ == "__main__":
    unittest.main()
