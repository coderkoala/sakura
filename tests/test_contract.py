"""Promises of AGENTS.md that an outside review found broken. Each test failed before its fix."""

import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from sakura import library
from sakura.audit import AuditLog
from sakura.cli import main
from sakura.config import ConfigError, config_from_dict, default_config, load_config
from sakura.db import Database
from sakura.egress import FakeModel
from sakura.evals import EvalEnv, REMOTE
from sakura.gateway import Gateway
from sakura.plans import route_remote
from sakura.privacy import write_private_json
from sakura.remote import load_remote
from sakura.render import make_card
from sakura.terminal import text_width
from support import make_app


class ContractTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)

    def app(self, **options):
        app = make_app(self.tmp, **options)
        self.addCleanup(app.close)
        return app

    def gateway(self, app, answers=()):
        answers, said = iter(answers), []

        def read(prompt):
            return "" if prompt.startswith("-- more") else next(answers)

        return Gateway(app, input_fn=read, output_fn=said.append, interactive=True), said


class EmptyAllowlistTests(ContractTests):
    def test_nothing_allowed_means_nothing(self):
        app = self.app()
        session = app.sessions.create("closed", allowed_capabilities=[], use=True)
        self.assertEqual(session["allowed_capabilities"], [])
        self.assertTrue(app.sessions.has_restrictions(session))
        snapshot = app.sessions.snapshot_for_current()
        for runtime in (
            app.sessions.runtime_for_ask(), app.sessions.runtime_for_task(snapshot, "t"), app.sessions.runtime_for_job(snapshot)
        ):
            self.assertFalse(any(runtime.allows(capability.id) for capability in app.registry.list()))
        self.assertEqual(app.executor.execute("system.status", {}).status, "capability_not_allowed")
        self.assertEqual(app.planner._tools(app.sessions.runtime_for_ask(), "local")[0], [])

    def test_an_unreadable_allowlist_allows_nothing(self):
        app = self.app()
        app.sessions.create("damaged", allowed_capabilities=["time.now"], use=True)
        for damaged in ("{not json", '"time.now"', '{"time.now": true}', "[1]"):
            app.db.conn.execute("UPDATE sessions SET allowed_capabilities_json = ?", (damaged,))
            app.db.conn.commit()
            self.assertEqual(app.executor.execute("time.now", {}).status, "capability_not_allowed", damaged)

    def test_no_allowlist_still_means_no_limit(self):
        app = self.app()
        app.sessions.create("open", use=True)
        self.assertTrue(app.sessions.runtime_for_ask().allows("system.status"))

    def test_the_cli_can_start_a_session_that_only_talks(self):
        with tempfile.TemporaryDirectory() as folder:
            env = EvalEnv(Path(folder))
            started = env.cli("session", "start", "talk", "--allow-none", "--json")
            self.assertEqual(json.loads(started.stdout)["allowed_capabilities"], [], started.stderr)
            self.assertIn("allowed=none", env.cli("session", "list").stdout)
            self.assertNotEqual(env.cli("do", "system.status").returncode, 0)


class CloudTests(ContractTests):
    def test_a_cloud_model_has_no_tools_and_cannot_call_one(self):
        with FakeModel() as local, FakeModel([{"tool": ("cap_memory__search", {"query": "door"})}, {"content": "done"}]) as cloud:
            app = self.app(config=config_from_dict(EvalEnv.config_dict(local.url, cloud_url=cloud.url)))
            app.memory.add("user", "the door code is 4711", source="cli")
            result = app.planner.ask("what is the door code?", explicit_provider="cloud")
        self.assertEqual(result.steps[0]["status"], "unknown_capability")
        for request in cloud.requests:
            self.assertNotIn("tools", request)
            self.assertNotIn("4711", json.dumps(request))
        self.assertNotIn("tool", cloud.requests[0]["messages"][0]["content"].replace("no tools", ""))


class JobTests(ContractTests):
    def finished(self, app, job):
        app.jobs.run_once()
        return app.jobs.get(job["id"])

    def test_a_document_search_works_as_a_job(self):
        app = self.app()
        folder = self.tmp / "notes"
        folder.mkdir()
        (folder / "a.md").write_text("hello from the notes\n")
        app.documents.add(folder)
        job = self.finished(app, app.jobs.submit_capability("docs.search", {"query": "hello"}))
        self.assertEqual((job["state"], job["error"]), ("succeeded", None))

    def command(self, app, code, **options):
        python = [sys.executable, "-c"]
        return app.jobs.submit_command([*python, code], verify_argv=[*python, "pass"], **options)

    def test_what_a_command_prints_is_logged_without_secrets_and_within_limits(self):
        app = self.app()
        job = self.finished(app, self.command(app, "print('password=hunter2 ok'); [print('x' * 99) for _ in range(20000)]"))
        logged = [line["line"] for line in app.jobs.logs(job["id"])]
        self.assertEqual(job["state"], "succeeded")
        self.assertIn("ok", logged[0])
        self.assertNotIn("hunter2", "\n".join(logged))
        self.assertLess(sum(map(len, logged)), 200_000)

    def test_a_command_is_logged_while_it_runs_and_stopped_in_time(self):
        app = self.app()
        app.jobs.default_timeout_s = 1.0
        started = time.monotonic()
        job = self.finished(app, self.command(app, "import time; print('first', flush=True); time.sleep(30)"))
        self.assertLess(time.monotonic() - started, 6)
        self.assertEqual((job["state"], job["error"]), ("failed", "command timed out"))
        self.assertEqual([line["line"] for line in app.jobs.logs(job["id"])], ["first"])


class PrivateExportTests(ContractTests):
    def test_new_folders_are_for_the_owner_only(self):
        shared = self.tmp / "shared"
        shared.mkdir(mode=0o755)
        os.chmod(shared, 0o755)
        written = write_private_json(shared / "new" / "deep" / "export.json", {})
        modes = [oct(path.stat().st_mode & 0o777) for path in (written, written.parent, written.parent.parent, shared)]
        self.assertEqual(modes, ["0o600", "0o700", "0o700", "0o755"])


class ProvenanceTests(ContractTests):
    def test_the_record_of_an_approved_request_names_the_model(self):
        with tempfile.TemporaryDirectory() as folder, FakeModel(
            [{"tool": ("cap_service__restart", {"service": "nginx"})}, {"content": "done"}]
        ) as model:
            env = EvalEnv(Path(folder))
            with env.active():
                app = env.app(model.url)
                gateway, said = self.gateway(app, ["y"])
                gateway.handle_line("ask restart nginx")
                gateway.handle_line("approve")
                record = next(row for row in app.audit.list() if row["status"] == "succeeded")
                full = app.audit.get(record["id"])
        self.assertEqual((full["capability_id"], full["actor"], full["source"]), ("service.restart", "model", "model"), said)
        self.assertTrue(full["approval_id"])
        self.assertEqual(full["details"]["approved_by"], "user")


class RemoteChainTests(ContractTests):
    def test_a_step_after_ssh_never_runs_on_this_computer(self):
        with tempfile.TemporaryDirectory() as folder:
            env = EvalEnv(Path(folder))
            env.remote(REMOTE)
            with env.active():
                app = env.app()
                for text in ("ssh to staging, then git.status", "ssh to live, then status, then ssh to staging, then system.status",
                             "ssh to staging, then remote.live.status"):
                    route = route_remote(text, app.registry, app.remote)
                    self.assertEqual(route.kind, "message", text)
                    self.assertIn("does not run on staging, so nothing was done. On staging Sakura can run: status", route.message)
                self.assertEqual(route_remote("ssh to staging, then status", app.registry, app.remote).capability_id, "remote.staging.status")


class GatewayArgumentTests(ContractTests):
    def test_spaces_inside_json_are_kept(self):
        app = self.app()
        gateway, said = self.gateway(app)
        gateway.handle_line('preview files.search {"root": ".", "name_contains": "a  b   c"}')
        self.assertIn("a  b   c", "\n".join(said))


class BareCallTests(ContractTests):
    """`sakura` alone opens the gateway at a terminal, as its help says. A script gets the help and does not hang."""

    def opened(self, at_a_terminal, *argv):
        with mock.patch("sakura.cli._open_gateway", return_value=0) as gateway, mock.patch.dict(os.environ, {"SAKURA_HOME": str(self.tmp), "NO_COLOR": "1"}), \
                mock.patch("sys.stdin") as stdin, contextlib.redirect_stdout(io.StringIO()) as out:
            stdin.isatty = out.isatty = lambda: at_a_terminal
            self.assertEqual(main(list(argv)), 0)
        return gateway.called, out.getvalue()

    def test_it_opens_the_gateway(self):
        self.assertEqual(self.opened(True), (True, ""))

    def test_a_script_gets_the_help(self):
        for argv in ((), ("--json",)):
            opened, said = self.opened(argv != (), *argv)
            self.assertFalse(opened)
            self.assertIn("usage: sakura", said)


class ConfigTests(ContractTests):
    def test_a_misspelt_setting_is_an_error_that_names_the_right_one(self):
        for data, wanted in (
            ({"planner": {"max_step": 16}}, "planner.max_step (did you mean max_steps?)"),
            ({"planer": {}}, "planer (did you mean planner?)"),
            ({"models": {"rolls": {}}}, "models.rolls (did you mean roles?)"),
            ({"models": {"providers": {"llama-cpp-local": {"base-url": "x"}}}}, "models.providers.llama-cpp-local.base-url (did you mean base_url?)"),
            ({"models": {"catalog": {"qwen4-35b-a3b": {"context": 1}}}}, "models.catalog.qwen4-35b-a3b.context"),
            ({"session": {"allow": []}}, "session.allow"),
        ):
            with self.assertRaises(ConfigError) as caught:
                config_from_dict(data)
            self.assertIn(f"unknown setting {wanted}", str(caught.exception))

    def test_a_wrong_type_is_a_clear_error(self):
        for section, name in (
            ("policy", "approval_ttl_seconds"), ("planner", "max_steps"), ("planner", "max_tool_output_chars"),
            ("planner", "ask_timeout_s"), ("jobs", "poll_interval"), ("jobs", "default_timeout_s"),
            ("privacy", "memory_default_ttl_days"), ("gateway", "page_lines"), ("gateway", "width"),
        ):
            for value in ("many", True, None, [1]):
                with self.assertRaises(ConfigError, msg=f"{section}.{name} = {value!r}") as caught:
                    config_from_dict({section: {name: value}})
                self.assertIn(f"{section}.{name}", str(caught.exception))
        for value in ("many", True):
            with self.assertRaises(ConfigError):
                config_from_dict({"models": {"catalog": {"qwen4-35b-a3b": {"context_length": value}}}})

    def test_a_config_file_that_was_named_must_exist(self):
        with self.assertRaises(ConfigError):
            load_config(self.tmp / "missing.toml")
        self.assertEqual(load_config(None).to_dict(), default_config().to_dict())

    def test_what_sakura_writes_it_can_read(self):
        self.assertEqual(config_from_dict(default_config().to_dict()).to_dict(), default_config().to_dict())


class AuditChainTests(ContractTests):
    def test_writers_at_the_same_time_keep_the_chain_whole(self):
        """The jobs worker and a command write to the same log. Two that build on the same last record would break the chain."""
        path, start, problems = self.tmp / "audit.db", threading.Barrier(4), []
        Database(path).close()

        def write():
            db = Database(path)
            try:
                start.wait()
                for number in range(40):
                    AuditLog(db).append(capability_id="x.y", actor="user", source="cli", policy_decision="allow", started_at="now", status="succeeded", args_digest=str(number))
            except Exception as exc:
                problems.append(exc)
            finally:
                db.close()

        writers = [threading.Thread(target=write) for _ in range(4)]
        for writer in writers:
            writer.start()
        for writer in writers:
            writer.join()
        db = Database(path)
        self.addCleanup(db.close)
        self.assertEqual(problems, [])
        self.assertEqual(AuditLog(db).verify_chain(), {"ok": True, "records": 160, "first_bad_id": None, "message": "audit hash chain intact"})

    def test_a_record_that_cannot_be_written_leaves_nothing_open(self):
        app = self.app()
        with self.assertRaises(sqlite3.IntegrityError):
            app.audit.append(capability_id="x.y")
        self.assertFalse(app.db.conn.in_transaction)


class SearchCheckTests(ContractTests):
    """A result that was changed on the way does not count as checked."""

    def test_the_text_of_a_citation_has_to_stand_in_those_lines(self):
        app, notes = self.app(), self.tmp / "notes"
        notes.mkdir()
        (notes / "bike.md").write_text("# Bike\n\nThe [old] chain was changed on 14 August.\nTyres: 700x35.\n")
        app.documents.add(notes)
        capability, context = app.registry.get("docs.search"), app.executor.context()
        for query in ("chain", "old chain", "tyres"):
            done = app.executor.execute("docs.search", {"query": query}, actor="user", source="cli")
            self.assertEqual(done.status, "succeeded", done.error)
            for name, value in (("snippet", "completely invented"), ("snippet", "The chain was changed on 15 August."), ("snippet", ""), ("score", float("nan"))):
                output = json.loads(json.dumps(done.output))
                output["results"][0][name] = value
                self.assertFalse(capability.verify_fn(context, done.args, output).passed, (query, name, value))

    def test_a_note_that_nobody_saved_is_not_a_result(self):
        app = self.app()
        app.memory.add("user", "prefers tea in the morning", source="cli")
        done = app.executor.execute("memory.search", {"query": "tea"}, actor="user", source="cli")
        self.assertEqual(done.status, "succeeded")
        capability, context = app.registry.get("memory.search"), app.executor.context()
        for name, value in (("content", "prefers coffee"), ("id", 99)):
            output = json.loads(json.dumps(done.output, default=str))
            output["results"][0][name] = value
            self.assertFalse(capability.verify_fn(context, done.args, output).passed, name)


class LibraryLoadTests(ContractTests):
    def test_a_file_that_breaks_the_rules_is_never_loaded(self):
        """Its rules were only checked by `sakura kit check`, and a file that nobody had checked could be used all the same."""
        good = (library.FOLDER / "battery.py").read_text()
        for name, line, why in (("imports", "import os\n", "it may not import os"), ("opens", "\nSECRETS = open('/dev/null')\n", "it may not use open")):
            folder, ran = self.tmp / name, self.tmp / f"{name}-ran"
            folder.mkdir()
            (folder / "battery.py").write_text(good + line + f"\nPath({str(ran)!r}).touch()\n" if name == "opens" else line + good)
            found = library.load(folder)
            self.assertEqual((found.capabilities, list(found.problems)), ([], ["battery.py"]))
            self.assertIn(why, found.problems["battery.py"])
            self.assertFalse(ran.exists())
        self.assertEqual(library.load().problems, {})


class RemoteCodeTests(ContractTests):
    def test_an_argument_never_becomes_code(self):
        def problem(*run):
            path = self.tmp / "remote.toml"
            path.write_text('[hosts.a]\nssh = "a"\nenvironment = "staging"\n[hosts.a.commands.x]\ndescription = "x"\nchanges = false\n'
                            f'run = {json.dumps(run)}\n[hosts.a.commands.x.args]\nx = "[a-z]+"\n')
            path.chmod(0o600)
            return load_remote(path).problem

        for run in (["python3", "-c", "{x}"], ["sh", "-c{x}"], ["python3", "-c{x}"], ["/usr/bin/python3.12", "-cimport {x}"], ["perl", "-e{x}"], ["perl", "-ne{x}"], ["sh", "-lc{x}"],
                    ["sudo", "bash", "-c{x}"], ["su", "app", "--command={x}"], ["psql", "--command={x}"], ["node", "--eval={x}"], ["python3", "-{x}", "y"]):
            self.assertIn("run as code", problem(*run), run)
        for run in (["deploy", "{x}"], ["python3", "deploy.py", "{x}"], ["tail", "-n{x}", "app.log"], ["terraform", "-chdir={x}", "plan"], ["deploy", "--ref={x}"], ["deploy", "-env={x}"], ["ls", "-{x}"]):
            self.assertEqual(problem(*run), "", run)


class GoneCapabilityTests(ContractTests):
    def test_what_waits_for_something_that_is_gone_cannot_be_approved(self):
        app = self.app()
        waiting = app.executor.execute("service.restart", {"service": "demo.service"}, actor="model", source="model")
        self.assertEqual(waiting.status, "approval_required")
        app.registry.remove("service.restart")
        gateway, said = self.gateway(app)
        gateway.handle_line("approve")
        self.assertIn("This can no longer be approved: there is no service.restart any more. Nothing was run.", "\n".join(said))
        self.assertEqual(app.approvals.list("pending"), [])


class CardTests(ContractTests):
    def test_wide_characters_keep_the_frame_straight(self):
        card = make_card("title", ["नेपाल 日本語 " * 9, "plain", "日" * 200], width=60)
        self.assertEqual({text_width(line) for line in card}, {60})


if __name__ == "__main__":
    unittest.main()
