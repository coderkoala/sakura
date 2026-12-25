"""Step 3: never a dead end — reports, tailored examples, tour, web handoff, and model start."""

import contextlib
import hashlib
import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from support import make_app, make_config, write_executable
from test_offline_ux import unreachable_config

from sakura.cli import main
from sakura.config import ROLE_NAMES, config_from_dict
from sakura.egress import FakeModel
from sakura.gateway import Gateway
from sakura.namespace import route_argv, route_text
from sakura.piped import Piped
from sakura.reports import recap_lines, status_line, why_lines
from sakura.render import provenance_plan
from sakura.suggestions import examples_for, should_show_tour

FAKE_SYSTEMCTL = """#!/usr/bin/env python3
import json, os, pathlib, sys
args = sys.argv[1:]
with pathlib.Path(os.environ["FAKE_SYSTEMCTL_LOG"]).open("a", encoding="utf-8") as out:
    out.write(json.dumps(args) + "\\n")
if not args or args[0] != "--user":
    print("systemctl must be called with --user", file=sys.stderr)
    sys.exit(97)
cmd = args[1] if len(args) > 1 else ""
if os.environ.get("FAIL_COMMAND") == cmd:
    print(f"{cmd} failed as requested", file=sys.stderr)
    sys.exit(5)
if cmd == "show":
    print("LoadState=loaded")
    print("ActiveState=inactive")
    print("SubState=dead")
    print("UnitFileState=disabled")
elif cmd == "is-active":
    print("inactive")
    sys.exit(3)
sys.exit(0)
"""


class TempCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.work)
        self.env = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        self.env.start()
        self.addCleanup(self.env.stop)

    def unreachable(self, **kwargs):
        app = make_app(self.tmp, config=unreachable_config(), **kwargs)
        self.addCleanup(app.close)
        return app


class ReportTests(TempCase):
    def test_routes_and_cli_dispatch(self):
        for alias in ("?why", "?recap", "?status"):
            route = route_argv([alias])
            self.assertEqual((route.kind, route.text), ("report", alias[1:]))
            self.assertEqual(route_text(alias).kind, "report")
        self.assertEqual(route_argv(["?why", "extra"]).kind, "unknown")
        config = self.tmp / "config.toml"
        config.write_text(
            """
[models.providers.fake]
type = "openai_compatible"
base_url = "http://127.0.0.1:1/v1"
locality = "local"
timeout_s = 0.2
[models.catalog.test-model]
provider = "fake"
model = "model-a"
[models.roles]
primary = "test-model"
""",
            encoding="utf-8",
        )
        env = {
            "HOME": str(self.home),
            "SAKURA_HOME": str(self.tmp / "sakura-cli"),
            "SAKURA_CONFIG": str(config),
        }
        with mock.patch.dict(os.environ, env, clear=False), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(["dispatch", "--", "?status"]), 0)
        self.assertIn("RAM ", out.getvalue())
        self.assertEqual(out.getvalue().strip().count("\n"), 0)
        with mock.patch.dict(os.environ, env, clear=False), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(["dispatch", "--json", "--", "?why"]), 0)
        payload = json.loads(out.getvalue())
        self.assertEqual((payload["kind"], payload["report"]), ("report", "why"))
        self.assertIn("No error is on record.", payload["lines"])

    def test_why_explains_audit_failure_and_clears_on_a_fresh_home(self):
        app = self.unreachable()
        self.assertEqual(why_lines(app), ["No error is on record."])
        failed = app.executor.execute("no.such.capability", {})
        text = "\n".join(why_lines(app))
        self.assertIn("no.such.capability", text)
        self.assertIn(failed.status, text)
        self.assertIn("sakura audit show", text)

    def test_why_shows_the_last_shell_command_when_the_shell_shared_it(self):
        app = self.unreachable()
        with mock.patch.dict(os.environ, {"SAKURA_LAST_COMMAND": "make test", "SAKURA_LAST_STATUS": "2"}):
            self.assertEqual(
                why_lines(app),
                ["No Sakura error is on record.", "Last shell command: make test (exit code 2). Its output was not shared."],
            )

    def test_why_picks_the_newest_model_error(self):
        app = make_app(self.tmp, config=make_config("http://127.0.0.1:1/v1"))
        self.addCleanup(app.close)
        app.executor.execute("no.such.capability", {})
        asked = app.planner.ask("hello", stream=False)
        self.assertEqual(asked.status, "model_unavailable")
        row = app.db.conn.execute("SELECT status, error FROM model_calls ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual(row["status"], "error")
        text = "\n".join(why_lines(app))
        self.assertIn("Latest error: model call (error)", text)
        self.assertIn("provider=fake model=model-a", text)
        self.assertIn("sakura models service start", text)

    def test_recap_today_and_empty_future(self):
        app = self.unreachable()
        self.assertEqual(recap_lines(app), ["Nothing recorded today."])
        app.executor.execute("time.now", {})
        app.executor.execute("no.such.capability", {})
        text = "\n".join(recap_lines(app))
        self.assertIn("Sakura today (", text)
        self.assertIn("2 actions, 1 succeeded, 1 failed", text)
        self.assertIn("time.now: 1 (1 succeeded)", text)
        self.assertIn("no.such.capability: 1 (1 unknown_capability)", text)
        self.assertIn("latest:", text)
        later = datetime.now().astimezone() + timedelta(days=1)
        self.assertEqual(recap_lines(app, now=later), ["Nothing recorded today."])

    def test_status_is_one_line_without_probes(self):
        app = self.unreachable()
        original = app.models.status

        def status(probe=True, timeout_s=1.2):
            if probe:
                raise AssertionError("probed")
            return original(probe=False, timeout_s=timeout_s)

        with mock.patch.object(app.models, "status", side_effect=status):
            line = status_line(app)
        self.assertNotIn("\n", line)
        for word in ("RAM ", "disk / ", "load ", "model primary huihui_ai/Qwen4-abliterated", "(llama-cpp-local, local)", "web off"):
            self.assertIn(word, line)


class ExamplesAndTourTests(TempCase):
    def test_examples_fit_folder_and_are_always_three(self):
        plain = examples_for(self.work)
        self.assertEqual(len(plain), 3)
        self.assertEqual(len(set(plain)), 3)
        self.assertIn("?files find large PDFs", plain[0])
        (self.work / ".git").mkdir()
        git = examples_for(self.work)
        self.assertEqual(git[0], "?git status")
        self.assertEqual(len(git), 3)
        (self.work / ".git").rmdir()
        (self.work / "song.mp3").write_bytes(b"ID3")
        media = examples_for(self.work)
        self.assertEqual(media[0], "? convert this file")

    def test_tour_is_shown_once_and_has_examples(self):
        app = self.unreachable()
        self.assertTrue(should_show_tour(app))
        first = []
        Gateway(app, input_fn=lambda prompt: "quit", output_fn=first.append, interactive=False).run()
        text = "\n".join(first)
        self.assertIn("Try: ", text)
        self.assertIn("? how much disk space is free", text)
        self.assertIn("short tour", text)
        for word in ("?why", "?recap", "?status", "?sakura", "sakura ask"):
            self.assertIn(word, text)
        self.assertFalse(should_show_tour(app))
        second = []
        Gateway(app, input_fn=lambda prompt: "quit", output_fn=second.append, interactive=False).run()
        self.assertNotIn("short tour", "\n".join(second))
        self.assertIn("Try: ", "\n".join(second))

    def test_an_existing_home_gets_no_new_user_tour(self):
        app = self.unreachable()
        app.memory.add("user", "already here", source="cli")
        self.assertFalse(should_show_tour(app))

    def test_gateway_report_routes(self):
        app = self.unreachable()
        output = []
        gateway = Gateway(app, input_fn=lambda prompt: "", output_fn=output.append, interactive=False)
        gateway.handle_line("?status")
        self.assertNotIn("No error", "\n".join(output))
        self.assertIn("RAM ", "\n".join(output))
        output.clear()
        gateway.handle_line("?why")
        self.assertIn("No error is on record.", "\n".join(output))


class WebOffHandoffTests(TempCase):
    def app(self, replies, mode="off"):
        model = FakeModel(list(replies))
        model.__enter__()
        self.addCleanup(model.__exit__)
        config = make_config(model.url)
        data = config.to_dict()
        data["web"] = {"mode": mode, "search_url": "http://127.0.0.1:9"}
        app = make_app(self.tmp, config=config_from_dict(data))
        self.addCleanup(app.close)
        return app, model

    def test_question_that_needs_web_gets_search_words_and_no_model_call(self):
        app, model = self.app([{"content": "It is Bo Lama."}])
        asked = app.planner.ask("  Please, who is the president of Ruritania?  ", stream=False)
        self.assertEqual(asked.status, "succeeded")
        self.assertEqual(asked.steps, [])
        self.assertEqual(model.requests, [])
        self.assertEqual(asked.web_handoff, "who is the president of Ruritania")
        self.assertIn("Search words: who is the president of Ruritania", asked.answer)
        self.assertIn("sakura web on", asked.answer)
        self.assertIn("search handoff", provenance_plan(asked))
        self.assertEqual(asked.to_dict()["web_handoff"], "who is the president of Ruritania")

    def test_stable_question_still_reaches_the_model(self):
        app, model = self.app([{"content": "Rayleigh scattering."}])
        asked = app.planner.ask("why is the sky blue", stream=False)
        self.assertEqual(asked.status, "succeeded")
        self.assertEqual(asked.answer, "Rayleigh scattering.")
        self.assertEqual(asked.web_handoff, "")
        self.assertEqual(len(model.requests), 1)

    def test_piped_text_is_not_replaced_by_a_handoff(self):
        app, model = self.app([{"content": "The output says version 3."}])
        asked = app.planner.ask(
            "what is the latest version in this output",
            stream=False,
            piped=Piped(b"version 3\n"),
        )
        self.assertEqual(asked.status, "succeeded")
        self.assertEqual(asked.web_handoff, "")
        self.assertEqual(len(model.requests), 1)

    def test_handoff_streams_the_words_for_terminal_view(self):
        app, _model = self.app([{"content": "It is Bo Lama."}])
        chunks = []
        asked = app.planner.ask("who is the prime minister of Nepal", stream=False, on_text=chunks.append)
        self.assertEqual(asked.status, "succeeded")
        self.assertEqual(chunks, [asked.answer])
        self.assertIn("Search words: who is the prime minister of Nepal", "".join(chunks))


class ModelServiceStartTests(TempCase):
    def llama_app(self, *, base_url="http://127.0.0.1:1/v1", model_name="model-a"):
        fake_bin = self.tmp / "bin"
        fake_bin.mkdir(exist_ok=True)
        write_executable(fake_bin / "systemctl", FAKE_SYSTEMCTL)
        log = self.tmp / "systemctl.log"
        self.enterContext(mock.patch.dict(os.environ, {
            "PATH": f"{fake_bin}{os.pathsep}{os.environ.get('PATH', os.defpath)}",
            "FAKE_SYSTEMCTL_LOG": str(log),
        }))
        binary = self.tmp / "llama-server"
        binary.write_text("#!/bin/sh\nexit 0\n")
        binary.chmod(0o755)
        model = self.tmp / "model.gguf"
        payload = b"fake model bytes"
        model.write_bytes(payload)
        config = config_from_dict({
            "models": {
                "providers": {
                    "llama-test": {
                        "type": "llama_cpp",
                        "base_url": base_url,
                        "locality": "local",
                        "binary": str(binary),
                        "model_path": str(model),
                        "timeout_s": 0.2,
                    }
                },
                "catalog": {
                    "test-model": {
                        "provider": "llama-test",
                        "model": model_name,
                        "model_path": str(model),
                        "context_length": 4096,
                        "context_extended": 8192,
                        "license": "MIT",
                        "package_files": [{
                            "path": model.name,
                            "sha256": hashlib.sha256(payload).hexdigest(),
                            "size_bytes": len(payload),
                            "role": "model",
                        }],
                    }
                },
                "roles": {role: "test-model" for role in ROLE_NAMES},
            }
        })
        app = make_app(self.tmp, config=config)
        self.addCleanup(app.close)
        app.model_packages.verify_role("primary")
        app.model_service.install()
        return app, log

    def test_local_model_is_started_once_and_why_explains_it(self):
        app, log = self.llama_app()
        asked = app.planner.ask("hello", stream=False)
        self.assertEqual(asked.status, "model_unavailable")
        self.assertEqual(asked.model_start["ok"], True)
        self.assertIn("started it", asked.error)
        self.assertEqual(len(asked.suggestions), 3)
        calls = [json.loads(line) for line in log.read_text().splitlines()]
        self.assertIn(["--user", "daemon-reload"], calls)
        self.assertIn(["--user", "start", "sakura-llama-server.service"], calls)
        self.assertIn("started it", "\n".join(why_lines(app)))

    def test_start_failure_is_reported_and_examples_still_show(self):
        app, _log = self.llama_app()
        with mock.patch.dict(os.environ, {"FAIL_COMMAND": "start"}):
            asked = app.planner.ask("hello", stream=False)
        self.assertEqual(asked.status, "model_unavailable")
        self.assertEqual(asked.model_start["ok"], False)
        self.assertIn("could not start the service", asked.error)
        self.assertIn("systemctl failed", asked.error)
        self.assertEqual(len(asked.suggestions), 3)

    def test_other_providers_are_never_started(self):
        app = make_app(self.tmp, config=make_config("http://127.0.0.1:1/v1"))
        self.addCleanup(app.close)
        app.planner.model_service.start = mock.Mock(side_effect=AssertionError("started"))
        asked = app.planner.ask("hello", stream=False)
        self.assertEqual(asked.status, "model_unavailable")
        self.assertIsNone(asked.model_start)
        self.assertEqual(len(asked.suggestions), 3)
        app.planner.model_service.start.assert_not_called()

    def test_absent_model_on_a_healthy_server_is_not_started(self):
        with FakeModel() as server:
            app, _log = self.llama_app(base_url=server.url, model_name="other-model")
            app.planner.model_service.start = mock.Mock(side_effect=AssertionError("started"))
            asked = app.planner.ask("hello", stream=False)
        self.assertEqual(asked.status, "model_unavailable")
        self.assertIsNone(asked.model_start)
        self.assertIn("not present", asked.error)
        app.planner.model_service.start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
