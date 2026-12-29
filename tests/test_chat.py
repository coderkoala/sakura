import contextlib
import io
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from support import make_app
from sakura import chat, chat_cli, coding, tryout

SOURCE = Path(chat.__file__)
PACKAGE = SOURCE.parents[2] / "chat"
BWRAP = tryout.usable()


class Talking(unittest.TestCase):
    """The broker, asked as the extension asks it."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.folder = self.home / "work"
        self.folder.mkdir()
        (self.home / ".ssh").mkdir()
        (self.home / ".ssh" / "id_rsa").write_text("PRIVATE")
        (self.home / "notes.txt").write_text("the gate is blue")
        patch = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.app = make_app(self.home)
        self.addCleanup(self.app.close)
        self.broker = chat.Broker(self.home / "b", lambda: make_app(self.home), self.folder)
        self.addCleanup(self.broker.close)

    def ask(self, op, **more):
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(40)
            client.connect(str(self.broker.path))
            client.sendall(json.dumps({"op": op, **more}).encode() + b"\n")
            data = b""
            while chunk := client.recv(65536):
                data += chunk
        return json.loads(data)

    def use(self, tool, **args):
        return self.ask("call", name="cap_use", args={"tool": tool, "args": args})

    def press(self, card, **more):
        return self.ask("decide", id=card["id"], digest=card["digest"], **more)

    def goals(self):
        return [goal["title"] for goal in self.app.goals.list()]


class ToolTests(Talking):
    def test_looking_needs_no_yes_also_elsewhere_in_the_home_folder(self):
        self.assertIn("the gate is blue", self.use("files.read", path=str(self.home / "notes.txt"))["text"])
        self.assertIn("the gate is blue", self.use("files.read", path="../notes.txt")["text"])
        self.assertEqual(self.app.approvals.list("pending"), [])

    def test_private_places_stay_closed(self):
        for path in ("~/.ssh/id_rsa", str(self.home / ".ssh" / "id_rsa"), "../.ssh/id_rsa", "/etc/shadow"):
            with self.subTest(path):
                said = self.use("files.read", path=path)
                self.assertFalse(said["ok"])
                self.assertNotIn("PRIVATE", said["text"])

    def test_every_tool_can_be_reached_and_a_wrong_name_is_helped(self):
        offered, _rules = chat.tools(self.app)
        self.assertIn("cap_use", {each["name"] for each in offered})
        self.assertIn("look_up", {each["name"] for each in offered})
        self.assertIn("There are:", self.use("goals.new", title="x")["text"])
        direct = {self.app.registry.capability_for_tool_name(each["name"]) for each in offered}
        direct.add("calc.run")  # out of sight on purpose: code.try does the same and more
        for capability in self.app.registry.list():
            if not capability.owner_only:
                self.assertTrue(capability.id in direct or capability.id in self.app.planner.shelf.capabilities or capability.id.startswith("numbers."), capability.id)

    def test_what_a_tool_says_is_marked_as_data(self):
        self.assertIn("<untrusted_data", self.use("files.read", path="../notes.txt")["text"])

    @unittest.skipUnless(BWRAP, "no sandbox here")
    def test_a_table_is_worked_out_by_a_program(self):
        (self.folder / "spending.csv").write_text("item,amount\nrice,5\n")
        self.assertIn("cap_code__try", self.use("files.read", path="spending.csv")["text"])
        self.assertNotIn("cap_code__try", self.use("files.read", path="../notes.txt")["text"])
        self.assertIn("no currency", self.use("code.try", code="print(5)", path="spending.csv")["text"])
        self.assertNotIn("no currency", self.use("code.try", code="print(5)")["text"])

    def test_unknown_requests_and_nonsense(self):
        for op in ("approve", "_call", "close", "", None):
            self.assertFalse(self.ask(op)["ok"])
        with socket.socket(socket.AF_UNIX) as client:
            client.connect(str(self.broker.path))
            client.sendall(b"nonsense\n")
            self.assertIn("could not read", client.recv(4096).decode())


class KeyTests(Talking):
    def test_nothing_happens_before_the_key_and_q_does_it_once(self):
        card = self.use("goals.add", title="Read")["ask"]
        self.assertTrue(any("Read" in line for line in card["lines"]))
        self.assertEqual(self.goals(), [])
        self.assertTrue(self.press(card, yes=True)["ok"])
        self.assertFalse(self.press(card, yes=True)["ok"])
        self.assertEqual(self.goals(), ["Read"])

    def test_w_and_e(self):
        self.assertIn("said no", self.press(self.use("goals.add", title="Read")["ask"], yes=False)["text"])
        steered = self.press(self.use("goals.add", title="Read")["ask"], yes=False, said="make it a reminder")
        self.assertIn("says: make it a reminder", steered["text"])
        self.assertEqual((self.goals(), self.app.approvals.list("pending")), ([], []))

    def test_only_what_was_shown_here_can_be_approved(self):
        card = self.use("goals.add", title="Read")["ask"]
        other = self.app.executor.execute("goals.add", {"title": "Else"}, actor="model", source="model")
        self.assertFalse(self.ask("decide", id=other.approval_id, digest=other.args_digest, yes=True)["ok"])
        self.assertFalse(self.ask("decide", id=card["id"], digest="0" * 64, yes=True)["ok"])
        self.assertFalse(self.press(self.use("goals.add", title="Swim")["ask"], yes="yes")["ok"])
        self.assertEqual(self.goals(), [])

    def test_always_holds_for_one_tool_and_never_for_a_command(self):
        self.press(self.use("goals.add", title="Read")["ask"], yes=True, always=True)
        self.assertNotIn("ask", self.use("goals.add", title="Run"))
        self.assertEqual(sorted(self.goals()), ["Read", "Run"])
        shell = self.use("shell.run", command="true")["ask"]
        self.assertFalse(shell["stand"])
        self.press(shell, yes=True, always=True)
        self.assertIn("ask", self.use("shell.run", command="true"))
        self.ask("again", messages=[])
        self.assertIn("ask", self.use("goals.add", title="Swim"))

    def test_a_change_outside_the_folder_shows_its_whole_path(self):
        card = self.use("files.write", path="../new.txt", text="hello")
        self.assertIn(str(self.home / "new.txt"), " ".join(card["ask"]["full"]), card)
        self.press(card["ask"], yes=True)
        self.assertEqual((self.home / "new.txt").read_text().strip(), "hello")

    def test_what_nobody_answered_is_refused_at_the_end(self):
        self.use("goals.add", title="Read")
        self.broker.close()
        self.assertEqual(self.app.approvals.list("pending"), [])


class LookTests(Talking):
    def keep(self):
        self.app.reference._keep("git", "Git", "", 1, "", [("git-reset", "git-reset", [("git-reset", [], "Undo the last commit with --soft.")])], [("git-reset", "git-reset", "")])

    def test_one_question_goes_to_every_place(self):
        self.keep()
        self.app.memory.add("user", "the last commit was for Asha", source="cli")
        said = self.ask("call", name="look_up", args={"query": "last commit"})["text"]
        self.assertIn("--soft", said)
        self.assertIn("for Asha", said)

    def test_an_empty_place_is_no_dead_end(self):
        said = self.ask("call", name="look_up", args={"query": "zebrafish"})
        self.assertTrue(said["ok"])
        self.assertIn("sakura reference add", said["text"])
        self.assertIn("Nothing on this computer has it", said["text"])

    def test_it_needs_no_model(self):
        self.keep()
        with mock.patch.object(type(self.app.models), "resolve", side_effect=AssertionError("asked for the model")):
            self.assertIn("--soft", self.ask("look", query="last commit", typed=True)["text"])

    def test_quick_answers_and_offers(self):
        self.assertIn("instant", self.ask("hear", text="what time is it", instant=True))
        said = self.ask("hear", text="add a goal to read more", instant=True)
        self.assertIn("goals.add", said["offer"])
        self.assertNotIn("instant", self.ask("hear", text="what time is it", instant=False))


class WordTests(Talking):
    def test_words_from_here_are_remembered_over_questions_and_over_a_restart(self):
        self.ask("hear", text="hello")
        self.use("files.read", path="../notes.txt")
        self.ask("hear", text="and now?")
        self.assertEqual(self.broker.words.lookups.private_words("gate"), ["gate"])
        self.ask("hear", text="search for gate")
        self.assertEqual(self.broker.words.lookups.private_words("gate"), [])
        self.ask("again", messages=[{"who": "user", "text": "hi"}, {"who": "other", "text": "the bluebird sings"}])
        self.assertEqual(self.broker.words.lookups.private_words("hi bluebird"), ["bluebird"])


@unittest.skipUnless(BWRAP, "no sandbox here")
class TryTests(Talking):
    def test_a_program_runs_without_asking_and_reaches_nothing(self):
        said = self.use("code.try", code=f"import os\nprint(6 * 7, os.path.exists({str(self.home)!r}), os.path.exists('/home'))")
        self.assertIn("42 False False", said["text"], said)
        self.assertIn("unreachable", self.use("code.try", code="import socket\ntry: socket.create_connection(('192.0.2.1', 80), 3)\nexcept OSError as e: print(e)")["text"])

    def test_it_reads_the_one_file_it_was_given_and_cannot_change_it(self):
        path = str(self.home / "notes.txt")
        said = self.use("code.try", language="bash", code="cat /data/notes.txt; echo x > /data/notes.txt", path=path)
        self.assertIn("the gate is blue", said["text"])
        self.assertEqual(Path(path).read_text(), "the gate is blue")
        self.assertFalse(self.use("code.try", code="print(1)", path=str(self.home / ".ssh" / "id_rsa"))["ok"])

    def test_the_name_it_sees_its_file_by_will_do_as_the_path(self):
        (self.folder / "spending.csv").write_text("item,amount\nrice,5\n")
        show = "print(open('/data/notes.txt').read())"
        self.assertFalse(self.use("code.try", code=show, path="/data/notes.txt")["ok"])  # nobody has read it yet
        self.assertIn("rice", self.use("code.try", language="bash", code="cat /data/spending.csv", path="/data/spending.csv")["text"])
        self.assertIn("rice", self.use("code.try", code="print(open('spending.csv').read())", path="spending.csv")["text"])
        self.use("files.read", path="../notes.txt")
        self.assertIn("the gate is blue", self.use("code.try", code=show, path="/data/notes.txt")["text"])
        self.assertIn("the gate is blue", self.use("code.try", code=show)["text"])
        self.assertIn("42", self.use("code.try", code="print(6 * 7)", path="/dev/null")["text"])

    def test_that_name_opens_no_private_place(self):
        self.use("files.read", path="~/.ssh/id_rsa")
        for path in ("/data/id_rsa", "/data/../.ssh/id_rsa", "/data/../../.ssh/id_rsa"):
            said = self.use("code.try", language="bash", code="cat /data/*", path=path)
            self.assertFalse(said["ok"], path)
            self.assertNotIn("PRIVATE", said["text"])

    def test_it_is_in_sight_in_place_of_the_calculator(self):
        names = [each["name"] for each in chat.tools(self.app)[0]]
        self.assertIn("cap_code__try", names)
        self.assertNotIn("cap_calc__run", names)
        self.assertIn("42", self.ask("call", name="cap_code__try", args={"code": "print(6 * 7)"})["text"])
        self.assertIn("42", self.use("calc.run", code="6 * 7")["text"])

    def test_hanging_up_stops_it(self):
        started = time.monotonic()
        client = socket.socket(socket.AF_UNIX)
        client.connect(str(self.broker.path))
        client.sendall(json.dumps({"op": "call", "name": "cap_use", "args": {"tool": "code.try", "args": {"code": "import time; time.sleep(25)"}}}).encode() + b"\n")
        time.sleep(1)
        client.close()
        self.assertTrue(self.use("time.now")["ok"])  # the next one gets its turn
        self.assertLess(time.monotonic() - started, 12)


class ApartTests(unittest.TestCase):
    def test_it_shares_nothing_with_the_coding_agent(self):
        for file in (SOURCE, Path(chat_cli.__file__), PACKAGE / "sakura.js"):
            self.assertNotRegex(file.read_text(), r"(?m)^\s*(?:from|import) .*(?<!pi-)\bcoding\b(?!-agent)|SAKURA_CODE", file.name)
        self.assertNotEqual((chat.PORT, PACKAGE), (coding.PORT, PACKAGE.parent / "coding"))
        self.assertTrue((PACKAGE / "package-lock.json").is_file())

    def test_the_model_gets_no_tool_that_runs_beside_the_keys(self):
        text = SOURCE.read_text()
        for switch in ("--no-builtin-tools", "--no-mcp", "--no-extensions", "--no-skills", "--no-context-files"):
            self.assertIn(switch, text)
        self.assertIn('pi.on("user_bash"', (PACKAGE / "sakura.js").read_text())

    def test_only_a_model_on_this_computer(self):
        for address in ("https://api.example.com/v1", "http://10.0.0.5:8080/v1"):
            with self.assertRaises(chat.ChatError):
                chat._place(address)

    @unittest.skipUnless(BWRAP, "no sandbox here")
    def test_the_walls(self):
        with tempfile.TemporaryDirectory(dir=Path.home()) as name:
            base = Path(name)
            for each in ("state/home", "sockets", "package", "secret"):
                (base / each).mkdir(parents=True)
            argv = chat.sandbox_argv(state=base / "state", sockets=base / "sockets", package=base / "package", node=Path("/usr/bin/true"), env={"PATH": "/usr/bin:/bin"},
                                     inner=["/usr/bin/bash", "-c", f"ls {base}; touch {base}/package/x {base}/x; touch {base}/state/ok; ls {Path.home()}; ls /sys/class/net 2>&1; true"])
            said = subprocess.run(argv, capture_output=True, text=True, check=False, timeout=20, stdin=subprocess.DEVNULL)
            self.assertEqual(said.returncode, 0, said.stderr)
            self.assertNotIn("secret", said.stdout)
            self.assertEqual(sorted(each.name for each in (base / "state").iterdir()), ["home", "ok"])
            self.assertFalse((base / "x").exists() or (base / "package" / "x").exists())

    @unittest.skipUnless(shutil.which("node") and (PACKAGE / "node_modules").is_dir(), "pi is not installed here")
    def test_the_card(self):
        done = subprocess.run(["node", "--test", str(PACKAGE / "tests" / "card.test.js")], capture_output=True, text=True, timeout=60, check=False, stdin=subprocess.DEVNULL)
        self.assertEqual(done.returncode, 0, done.stdout[-3000:])


class FallbackTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app = make_app(Path(temp.name))
        self.addCleanup(self.app.close)

    def open(self, terminal, pi_args=()):
        with mock.patch.object(chat, "missing", return_value="it is not installed yet: sakura chat setup"), mock.patch("sakura.cli_common._open_gateway", return_value=0) as builtin, \
                mock.patch("sys.stdin", SimpleNamespace(isatty=lambda: terminal)), contextlib.redirect_stderr(io.StringIO()) as said, mock.patch("sys.stdout", SimpleNamespace(isatty=lambda: terminal)):
            return chat_cli.open_chat(self.app, folder=Path("."), pi_args=list(pi_args)), builtin.call_count, said.getvalue()

    def test_the_built_in_conversation_comes_instead(self):
        code, opened, said = self.open(True)
        self.assertEqual((code, opened), (0, 1))
        self.assertIn("sakura chat setup", said)

    def test_a_script_gets_an_error_and_no_prompt(self):
        self.assertEqual(self.open(False)[:2], (1, 0))
        self.assertEqual(self.open(True, ["-p", "hello"])[:2], (1, 0))


if __name__ == "__main__":
    unittest.main()
