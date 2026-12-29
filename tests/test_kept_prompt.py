"""The fixed prompt for speech, kept by the model server in a file, so that it is not read anew after each break."""

import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from support import make_app
from sakura.talk import Talk
from test_model_service import service_config, write_executable


class Server(HTTPServer):
    """What llama-server answers. `tokens`: what is in its one slot."""

    def __init__(self, model: Path, folder: Path):
        super().__init__(("127.0.0.1", 0), Handler)
        self.model, self.folder, self.asleep, self.tokens, self.slots, self.extra, self.log = model, folder, True, 0, 1, 0, []
        self.build = "b1"
        threading.Thread(target=self.serve_forever, daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def say(self, value, status=200):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        own = self.server
        if self.path == "/props":
            return self.say({"is_sleeping": own.asleep, "total_slots": own.slots, "model_path": str(own.model), "build_info": own.build})
        return self.say([{"id": 0, "is_processing": False, "n_prompt_tokens": own.tokens}])

    def do_POST(self):
        own, body = self.server, json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        own.asleep = False
        if self.path.startswith("/slots/0"):
            action, file = self.path.rpartition("=")[2], own.folder / body["filename"]
            own.log.append(action)
            if action == "save":
                own.tokens += own.extra
                file.write_text(str(own.tokens))
                return self.say({"n_saved": own.tokens})
            if not file.exists():
                return self.say({"error": {"message": "no such file"}}, 400)
            own.tokens = int(file.read_text())
            return self.say({"n_restored": own.tokens})
        own.log.append("ask")
        own.tokens = 101
        return self.say({"choices": [{"message": {"role": "assistant", "content": "x"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 100, "completion_tokens": 1}})


class KeptPromptTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        model = self.tmp / "model.gguf"
        model.write_bytes(b"GGUF")
        self.folder = self.tmp / "prompts"
        self.folder.mkdir()
        self.server = Server(model, self.folder)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        config = service_config(write_executable(self.tmp / "llama-server", "#!/bin/sh\n"), model, base_url=f"http://127.0.0.1:{self.server.server_port}/v1")
        self.app = make_app(self.tmp / "app", config=config)
        self.addCleanup(self.app.close)
        self.assertTrue(self.app.model_packages.verify_role("primary")["ok"])
        self.app.model_service.prompts_dir = self.folder

    def wake(self, aloud=True, asleep=True):
        self.server.log.clear()
        self.server.asleep = asleep
        self.app.planner.preload(aloud)()
        return self.server.log

    def test_it_is_read_once_and_then_restored(self):
        self.assertEqual(self.wake(), ["restore", "ask", "save"])
        self.assertEqual(self.wake(), ["restore", "ask"])
        self.assertEqual(self.wake(asleep=False), ["ask"])  # awake, with something read: a conversation is not written over
        self.server.tokens = 0
        self.assertEqual(self.wake(asleep=False), ["restore", "ask"])  # just started
        self.assertEqual(self.wake(aloud=False), ["ask"])  # typed questions come from any folder: that would be a file for each

    def test_another_server_or_prompt_replaces_the_file(self):
        self.wake()
        [first] = self.folder.glob("*.bin")
        self.assertEqual(first.stat().st_mode & 0o777, 0o600)
        self.server.build = "b2"
        self.assertEqual(self.wake(), ["restore", "ask", "save"])
        [second] = self.folder.glob("*.bin")
        self.assertNotEqual(first.name, second.name)

    def test_what_somebody_said_does_not_stay_in_the_file(self):
        self.server.extra = 30  # a question was answered before the server came to save
        self.assertEqual(self.wake(), ["restore", "ask", "save"])
        self.assertEqual(list(self.folder.glob("*.bin")), [])

    def test_a_server_that_cannot_do_it_works_as_before(self):
        self.server.slots = 4
        self.assertEqual(self.wake(), ["ask"])
        self.server.slots = 1
        self.folder.rmdir()
        self.assertEqual(self.wake(), ["ask"])

    def test_it_really_wakes_while_somebody_speaks_and_with_the_question(self):
        """It never did: the error, a database used in another thread, was swallowed, and the test had put something else in its place."""
        class Mouth:
            saying, heard = "", ["Why is the sky blue?"]
            next = lambda self, timeout=None: {"event": "heard", "text": self.heard.pop(0), "began": 1.0}  # noqa: E731
            say = lambda self, *args, **more: True  # noqa: E731
            own_voice = over_music = lambda self, *args: False  # noqa: E731
            hush = quiet_please = expect = lambda self, *args, **more: None  # noqa: E731

        talking = Talk(self.app, Mouth(), aloud=True, tell=lambda who, what: None, decide=lambda payload: False)
        talking.session.aloud = True
        self.server.log.clear()
        talking.converse(once=True)
        self.assertEqual(self.server.log[:3], ["restore", "ask", "save"])
        self.server.asleep, talking._all_mine = True, True
        self.server.log.clear()
        ears = threading.Thread(target=talking._meanwhile, args=({"event": "speech", "began": 2.0},))
        ears.start()
        ears.join(5)
        talking._waking.join(5)
        self.assertEqual(self.server.log, ["restore", "ask"])

    def test_the_service_makes_the_folder_first(self):
        unit = self.app.model_service.build_spec("primary")["unit"]
        self.assertLess(unit.index(f"ExecStartPre=/bin/mkdir -p -m 700 {self.folder}"), unit.index("ExecStart="))
        self.assertIn(f"--slot-save-path {self.folder}/", unit)


if __name__ == "__main__":
    unittest.main()
