"""Commands on other computers and plans of several steps. A fake `ssh` runs everything here."""

import json
import os
import tempfile
import threading
import time
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from sakura import remote
from sakura.approvals import ApprovalError
from sakura.capabilities import ArgValidationError
from sakura.egress import FakeModel
from sakura.evals import REMOTE, EvalEnv
from sakura.gateway import Gateway
from sakura.plans import format_step, parse_chain, parse_step, route_remote
from sakura.proc import CancelToken
from sakura.tasks import TaskError

DEPLOY, VERSION = "remote.staging.deploy", "remote.staging.version"


def yes(payload):
    return True


class RemoteTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.env = EvalEnv(Path(tmp.name))
        self.enterContext(self.env.active())
        self.env.remote()

    def app(self, extra="", **options):
        if extra:
            self.env.remote(REMOTE + extra)
        return self.env.app(**options)

    def ssh_calls(self):
        """The commands that were run on a host, without the lookups of its address."""
        log = self.env.bin / "ssh.log"
        return [line for line in log.read_text().splitlines() if " -G " not in line] if log.exists() else []

    def approved(self, app, capability_id, args):
        pending = app.executor.execute(capability_id, args)
        self.assertEqual(pending.status, "approval_required", pending.error)
        app.approvals.approve(pending.approval_id, pending.args_digest)
        return pending.approval_id


class DeclarationTests(RemoteTestCase):
    def load(self, text):
        path = self.env.tmp / "remote.toml"
        path.write_text(text, encoding="utf-8")
        return remote.load_remote(path)

    def test_no_file_means_no_hosts(self):
        loaded = remote.load_remote(self.env.tmp / "nothing.toml")
        self.assertEqual((loaded.hosts, loaded.problem), ({}, ""))

    def test_the_example_is_valid(self):
        loaded = self.load(remote.TEMPLATE)
        self.assertEqual(loaded.problem, "")
        commands = loaded.hosts["staging"].commands
        self.assertFalse(commands["version"].changes)
        self.assertEqual(commands["deploy"].usage, "deploy REF")
        self.assertEqual(commands["deploy"].timeout_s, 600)

    def test_what_is_left_out_is_strict(self):
        loaded = self.load('[hosts.web.commands.go]\nrun = ["true"]\ncheck = ["true"]\n')
        self.assertEqual(loaded.problem, "")
        self.assertEqual(loaded.hosts["web"].environment, "production")
        self.assertEqual(loaded.hosts["web"].ssh, "web")
        self.assertTrue(loaded.hosts["web"].commands["go"].changes)

    def test_any_mistake_disables_the_file_and_is_explained(self):
        def command(text, name="go"):
            return f'[hosts.good]\n[hosts.web.commands.{name}]\n{text}\n'

        cases = {
            "not toml": "",
            "host = 1": "unknown settings: host",
            "hosts = 1": "hosts must be a table",
            "[hosts.Web]": "lowercase",
            "[hosts.web_1]": "lowercase",
            '[hosts.web]\nssh = "-oProxyCommand=id"': "ssh must be",
            '[hosts.web]\nssh = "a b"': "ssh must be",
            '[hosts.web]\nenvironment = "prod"': "environment must be",
            "[hosts.web]\nport = 22": "unknown settings: port",
            command('run = ["true"]'): "needs check",
            command('run = ["true"]\ncheck = ["true"]', name="status"): "built in",
            command('check = ["true"]'): "run must be a list of words",
            command('run = "true"\ncheck = ["true"]'): "run must be a list of words",
            command('run = ["true"]\nchanges = "no"'): "true or false",
            command('run = ["true"]\nchanges = false\nshell = true'): "unknown settings: shell",
            command('run = ["true", "{ref}"]\nchanges = false'): "not under args",
            command('run = ["true"]\nchanges = false\nargs = { ref = "x" }'): "does not use argument ref",
            command('run = ["true", "{ref}"]\nchanges = false\nargs = { ref = ".*" }'): "empty",
            command('run = ["true", "{ref}"]\nchanges = false\nargs = { ref = "(" }'): "regular expression",
            command('run = ["true", "{ref}"]\nchanges = false\nargs = { ref = 5 }'): "regular expression",
            command('run = ["true", "{path}"]\nchanges = false\nargs = { path = "x" }'): "rename it",
            command('run = ["{ref}"]\nchanges = false\nargs = { ref = "x" }'): "program itself",
            command('run = ["sh", "-c", "go {ref}"]\nchanges = false\nargs = { ref = "x" }'): "run as code",
            command('run = ["bash", "-lc", "go {ref}"]\nchanges = false\nargs = { ref = "x" }'): "run as code",
            command('run = ["~/go.sh"]\nchanges = false'): "home folder",
            command('run = ["true", "&&", "id"]\nchanges = false'): "only to a shell",
            command('run = ["a\\nb"]\nchanges = false'): "line breaks",
            command('run = ["true"]\ncheck = ["true"]\nexpect = ".*"'): "proves nothing",
            command('run = ["true"]\ncheck = ["true"]\nexpect = "["'): "regular expression",
            command('run = ["true"]\nchanges = false\nexpect = "x"'): "output of check",
            command('run = ["true"]\nchanges = false\ntimeout_s = 0'): "from 1 to 3600",
            command('run = ["true"]\nchanges = false\ntimeout_s = true'): "from 1 to 3600",
            command('run = ["true"]\nchanges = false\ndescription = "a\\nb"'): "one line",
        }
        for text, words in cases.items():
            with self.subTest(text=text):
                loaded = self.load(text)
                self.assertEqual(loaded.hosts, {})
                self.assertTrue(loaded.problem)
                self.assertIn(words, loaded.problem)

    def test_a_file_others_can_change_is_refused(self):
        path = self.env.tmp / "remote.toml"
        path.write_text(remote.TEMPLATE, encoding="utf-8")
        path.chmod(0o666)
        self.assertIn("chmod o-w", remote.load_remote(path).problem)
        path.chmod(0o600)
        self.assertEqual(remote.load_remote(path).problem, "")
        path.unlink()
        path.mkdir()
        self.assertTrue(remote.load_remote(path).problem)

    def test_a_broken_file_is_mentioned_and_the_rest_works(self):
        self.env.remote("[hosts.Web]")
        app = self.env.app()
        self.assertFalse([cap.id for cap in app.registry.list() if cap.id.startswith("remote.")])
        shown = []
        Gateway(app, input_fn=lambda prompt: "quit", output_fn=shown.append, interactive=False).run()
        self.assertIn("is ignored: host 'Web'", "\n".join(shown))
        self.assertIn("is ignored: host 'Web'", self.env.cli("health").stdout)
        listed = self.env.cli("remote", "list")
        self.assertEqual(listed.returncode, 1)
        self.assertIn("is ignored", listed.stdout)
        self.assertEqual(app.executor.execute("time.now").status, "succeeded")


class CommandTests(RemoteTestCase):
    def echo(self, app, text):
        return app.executor.execute("remote.staging.echo", {"text": text})

    def test_ssh_never_asks_forwards_or_trusts_a_new_key(self):
        self.app().executor.execute(VERSION)
        (call,) = self.ssh_calls()
        for option in ("BatchMode=yes", "StrictHostKeyChecking=yes", "ForwardAgent=no", "PermitLocalCommand=no", "ControlMaster=no"):
            self.assertIn(f"-o{option}", call)
        self.assertRegex(call, r" -- staging sh -c '")

    def test_arguments_arrive_as_they_are(self):
        app = self.app()
        for text in ("$(touch pwned)", "; touch pwned", "`touch pwned`", "a'b", '"x  y"', "*", "${HOME}", "a && touch pwned", "!!", "%s"):
            with self.subTest(text=text):
                result = self.echo(app, text)
                self.assertEqual(result.status, "succeeded", result.error)
                self.assertEqual(result.output["output"], text)
        self.assertFalse(list(self.env.tmp.rglob("pwned")))

    def test_some_values_are_refused_whatever_the_pattern_allows(self):
        app = self.app()
        for text in ("-rf", "--help", "a\\", "a\tb", "a\x1b[2Jb", "a\u202eb", "..", "../x", "x/../y", "a\nb", ""):
            with self.subTest(text=text):
                self.assertEqual(self.echo(app, text).status, "invalid_arguments")
        self.assertEqual(self.ssh_calls(), [])

    def test_long_output_keeps_its_end_and_no_secrets(self):
        app = self.app('[hosts.staging.commands.log]\nrun = ["seq", "{n}"]\nchanges = false\nargs = { n = "[0-9]+" }\n')
        for count in ("5000", "3000000"):
            result = app.executor.execute("remote.staging.log", {"n": count})
            self.assertEqual((result.status, result.exit_code), ("succeeded", 0))
            output = result.output["output"]
            self.assertLess(len(output), 7000)
            self.assertTrue(output.endswith(f"\n{count}"))
            self.assertIn("earlier output left out", output)
        self.assertEqual(self.echo(app, "token=abc123 ok").output["output"], "token=<redacted-secret> ok")

    def test_a_failure_keeps_its_exit_code_and_output(self):
        app = self.app('[hosts.staging.commands.odd]\nrun = ["sh", "-c", "echo out; exit 255"]\nchanges = false\n')
        result = app.executor.execute(DEPLOY, {"ref": "bad1"}, interactive_approver=yes)
        self.assertEqual((result.status, result.exit_code), ("failed", 3))
        self.assertIn("exit code 3 on staging: no such ref: bad1", result.error)
        self.assertEqual(result.output["errors"], "no such ref: bad1")
        result = app.executor.execute("remote.staging.odd")  # 255 is also what ssh itself fails with
        self.assertEqual((result.status, result.exit_code, result.output["output"]), ("failed", 255, "out"))
        self.assertNotIn("connection", result.error)

    def test_a_change_counts_only_when_its_check_passes(self):
        app = self.app()
        good = app.executor.execute(DEPLOY, {"ref": "abc1234"}, interactive_approver=yes)
        self.assertEqual(good.status, "succeeded", good.error)
        hollow = app.executor.execute(DEPLOY, {"ref": "hollow1"}, interactive_approver=yes)
        self.assertEqual(hollow.status, "verification_failed")
        self.assertIn("it printed 'abc1234 built today', not hollow1 .*", hollow.error)

    def test_the_check_has_to_match_a_whole_line(self):
        said = '[hosts.staging.commands.{}]\nrun = ["true"]\ncheck = ["printf", "first\\\\nv1.2 is old\\\\n"]\nexpect = "{}"\n'
        app = self.app(said.format("part", "v1.2") + said.format("dot", "v1.2 is .*") + said.format("middle", "1.2 is old"))
        for name, status in (("part", "verification_failed"), ("dot", "succeeded"), ("middle", "verification_failed")):
            result = app.executor.execute(f"remote.staging.{name}", interactive_approver=yes)
            self.assertEqual(result.status, status, result.error)

    def test_the_check_is_repeated_until_it_passes(self):
        app = self.app(
            '[hosts.staging.commands.slow]\nrun = ["sh", "-c", "(sleep 0.4; touch HOST/up) >/dev/null 2>&1 &"]\n'
            'check = ["test", "-e", "HOST/up"]\ncheck_wait_s = 5\n'
        )
        with mock.patch.object(remote, "CHECK_EVERY_S", 0.1):
            result = app.executor.execute("remote.staging.slow", interactive_approver=yes)
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertGreater(len(self.ssh_calls()), 2)

    def test_connection_problems_say_what_to_do(self):
        app = self.app()
        for complaint, advice in {
            "deploy@staging: Permission denied (publickey).": "ssh-add -l",
            "Host key verification failed.": "Connect once by hand, `ssh staging`",
            "@ WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED! @\nHost key verification failed.": "host key has CHANGED",
            "ssh: connect to host staging port 22: Connection refused": "Connection refused",
            "": "no connection",
        }.items():
            (self.env.bin / "refuse").write_text(complaint)
            for capability_id in (VERSION, "remote.staging.status"):
                with self.subTest(complaint=complaint, capability=capability_id):
                    result = app.executor.execute(capability_id)
                    self.assertEqual(result.status, "failed")
                    self.assertIn(advice, result.error)
                    self.assertNotIn("still be running", result.error)

    def test_a_lost_connection_is_not_a_success(self):
        app = self.app()
        (self.env.bin / "cut").touch()
        result = app.executor.execute(VERSION)
        self.assertEqual(result.status, "failed")
        self.assertIn("the connection was lost; the command may still be running there", result.error)
        result = app.executor.execute(DEPLOY, {"ref": "abc1234"}, interactive_approver=yes)
        self.assertEqual(result.status, "failed")
        self.assertIn("the check could not run", result.error)
        self.assertEqual(self.env.deployed(), ["abc1234"])

    def test_after_a_timeout_the_check_says_how_it_stands(self):
        app = self.app(
            '[hosts.staging.commands.hang]\nrun = ["sh", "-c", "touch HOST/up; sleep 9"]\ncheck = ["test", "-e", "HOST/up"]\ntimeout_s = 1\n'
            '[hosts.staging.commands.stuck]\nrun = ["sleep", "9"]\ncheck = ["test", "-e", "HOST/never"]\ntimeout_s = 1\n'
        )
        result = app.executor.execute("remote.staging.hang", interactive_approver=yes)
        self.assertEqual(result.status, "failed")
        self.assertIn("no answer after 1 s; the command may still be running there. The check passes, so it may have worked", result.error)
        result = app.executor.execute("remote.staging.stuck", interactive_approver=yes)
        self.assertIn("may still be running there. Now the check on staging did not pass", result.error)

    def test_it_can_be_stopped(self):
        app = self.app('[hosts.staging.commands.wait]\nrun = ["sleep", "9"]\nchanges = false\n')
        token = CancelToken()
        threading.Timer(0.3, token.cancel).start()
        started = time.monotonic()
        result = app.executor.execute("remote.staging.wait", ctx=app.executor.context(token))
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(result.status, "cancelled")
        self.assertIn("may still be running there", result.error)

    def test_status_needs_no_declaration(self):
        result = self.app().executor.execute("remote.live.status", actor="model", source="model")
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertEqual(result.output["hostname"], os.uname().nodename)
        self.assertGreater(result.output["memory"]["total_bytes"], 10**8)
        self.assertIsInstance(result.output["failed_units"], list)


class FleetTests(RemoteTestCase):
    def test_fleet_report_and_capability_are_read_only(self):
        from sakura import fleet, remote

        # The host is this computer. How busy or full it is while the tests run says nothing about the report.
        quiet = remote.STATUS_SCRIPT
        for real, calm in (("cat /proc/loadavg /proc/uptime", "echo 0.10 0.10 0.10 1/100 1; cat /proc/uptime"), ("grep -E '^(MemTotal|MemAvailable):' /proc/meminfo", "echo 'MemTotal: 16000000 kB'; echo 'MemAvailable: 12000000 kB'"),
                           ("df -Pk / | tail -1", "echo /dev/sda1 100000000 40000000 60000000 40% /"), ("systemctl --failed --plain --no-legend --no-pager 2>/dev/null | head -20", "true")):
            self.assertIn(real, quiet)
            quiet = quiet.replace(real, calm)
        patch = mock.patch.object(remote, "STATUS_SCRIPT", quiet)
        patch.start()
        self.addCleanup(patch.stop)
        busy = fleet.evaluate_status("a", "staging", {"cpu_count": 4, "load_average": [9.0, 1, 1]})
        self.assertEqual((busy["verdict"], busy["findings"]), ("warning", ["high load: 9.00 on 4 CPUs"]))
        app = self.app()
        payload = fleet.report(app)
        self.assertEqual(payload["problem"], "")
        self.assertTrue(payload["hosts"])
        self.assertTrue(all(item["verdict"] == "ok" for item in payload["hosts"]), payload)
        self.assertEqual(payload["summary"]["unreachable"], 0)
        text = "\n".join(fleet.lines(payload))
        self.assertIn("Fleet report (", text)
        self.assertIn("staging (staging): ok", text)
        self.assertIn("memory:", text)
        result = app.executor.execute("remote.fleet", {}, actor="model", source="model")
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertEqual([item["name"] for item in result.output["hosts"]], list(app.remote.hosts))
        self.assertEqual(result.verification["message"], f"{len(app.remote.hosts)} of {len(app.remote.hosts)} computers answered with a read-only status")
        listed = self.env.cli("remote", "fleet", "--json")
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertEqual(json.loads(listed.stdout)["summary"]["unreachable"], 0)
        (self.env.bin / "refuse").write_text("Permission denied (publickey).")
        report = fleet.report(app, "staging")
        self.assertEqual(report["hosts"][0]["verdict"], "unreachable")
        self.assertIn("ssh-add -l", "\n".join(fleet.lines(report)))
        failed = app.executor.execute("remote.fleet", {}, actor="model", source="model")
        self.assertEqual(failed.status, "verification_failed")
        self.assertIn("0 of", failed.verification["message"])


class ApprovalTests(RemoteTestCase):
    def test_void_when_ssh_would_go_elsewhere(self):
        app = self.app()
        approval_id = self.approved(app, DEPLOY, {"ref": "abc1234"})
        (self.env.bin / "address").write_text("other.example")
        result = app.executor.execute(DEPLOY, {"ref": "abc1234"}, approval_id=approval_id)
        self.assertEqual(result.status, "approval_invalid")
        self.assertEqual(self.env.deployed(), [])
        self.assertIn("other.example", result.preview["on"])

    def test_void_when_the_declaration_changes(self):
        approval_id = self.approved(self.app(), DEPLOY, {"ref": "abc1234"})
        for old, new in (('"HOST/deploy.sh", "{ref}"', '"HOST/deploy.sh", "x{ref}"'), ('environment = "staging"', ""), ('"{ref} .*"', '".+"')):
            self.assertIn(old, REMOTE)
            self.env.remote(REMOTE.replace(old, new, 1))
            result = self.env.app().executor.execute(DEPLOY, {"ref": "abc1234"}, approval_id=approval_id)
            self.assertEqual(result.status, "approval_invalid", old)
        self.assertEqual(self.env.deployed(), [])

    def test_production_needs_its_name(self):
        app = self.app()
        pending = app.executor.execute("remote.live.deploy", {"ref": "abc1234"})
        self.assertEqual(pending.preview["confirm"], "live")
        for typed in ("", "yes", "staging", "LIVE"):
            with self.assertRaisesRegex(ApprovalError, "typing 'live'"):
                app.approvals.approve(pending.approval_id, pending.args_digest, confirm=typed)
        for answer, status in ((True, "approval_invalid"), ("y", "approval_invalid"), (False, "denied"), ("live", "succeeded")):
            result = app.executor.execute("remote.live.deploy", {"ref": "abc1234"}, interactive_approver=lambda payload: answer)
            self.assertEqual(result.status, status, result.error)
        self.assertEqual(self.env.deployed(), ["abc1234"])
        self.assertNotIn("confirm", app.executor.execute("remote.live.status", dry_run=True).preview)

    def test_the_command_line_takes_the_name_too(self):
        arguments = ("do", "remote.live.deploy", "--arg", "ref=abc1234")
        asked = self.env.cli(*arguments)
        self.assertEqual(asked.returncode, 2)
        self.assertIn("--confirm live", asked.stdout)
        pending = json.loads(self.env.cli(*arguments, "--json").stdout)
        approve = ("approvals", "approve", pending["approval_id"], "--digest", pending["args_digest"])
        self.assertIn("typing 'live'", self.env.cli(*approve).stderr)
        self.assertEqual(self.env.cli(*approve, "--confirm", "live").returncode, 0)
        self.assertEqual(self.env.cli(*arguments, "--approval-id", pending["approval_id"]).returncode, 0)
        self.assertEqual(self.env.deployed(), ["abc1234"])

    def test_a_model_may_look_but_not_change(self):
        app = self.app()
        self.assertEqual(app.executor.execute(VERSION, actor="model", source="model").status, "succeeded")
        result = app.executor.execute(DEPLOY, {"ref": "abc1234"}, actor="model", source="model", interactive_approver=yes)
        self.assertEqual(result.status, "approval_required")
        self.assertEqual(self.env.deployed(), [])


class OfferTests(RemoteTestCase):
    """What a model is told about other computers and plans."""

    def offered(self, app, model):
        app.planner.ask("hello")
        request = model.requests[-1]
        return [tool["function"]["name"] for tool in request["tools"]], request["messages"][0]["content"]

    def test_commands_and_rules(self):
        with FakeModel() as model:
            names, prompt = self.offered(self.app(url=model.url), model)
        self.assertLessEqual({"cap_plan__run", "cap_remote__staging__deploy", "cap_remote__live__status"}, set(names))
        self.assertIn("one cap_plan__run call", prompt)
        self.assertIn("Never use a tool for this computer instead", prompt)
        self.assertNotIn("not shown every remote command", prompt)

    def test_many_commands_leave_room_for_the_conversation(self):
        many = "".join(f'[hosts.host-{n}.commands.look]\nrun = ["uptime"]\nchanges = false\n' for n in range(60))
        with FakeModel() as model:
            app = self.app(many, url=model.url)
            names, prompt = self.offered(app, model)
        remote_tools = [name for name in names if name.startswith("cap_remote__")]
        self.assertTrue(5 < len(remote_tools) < 20, len(remote_tools))
        self.assertIn("cap_system__status", names)
        self.assertIn("not shown every remote command", prompt)
        self.assertEqual(app.executor.execute("remote.host-59.look").status, "succeeded")

    def test_a_limited_session_and_a_cloud_model_get_only_what_they_may_use(self):
        with FakeModel() as model:
            app = self.app(url=model.url)
            app.sessions.create("narrow", allowed_capabilities=["git.status", VERSION])
            app.sessions.set_current("narrow")
            names, prompt = self.offered(app, model)
        self.assertEqual(names, ["cap_git__status", "cap_remote__staging__version"])
        self.assertNotIn("plan__run", prompt)
        tools = json.dumps(app.registry.model_tools(locality="cloud"))
        self.assertNotIn("staging", tools)
        self.assertNotIn("plan", tools)


class PlanTests(RemoteTestCase):
    STEPS = [VERSION, f"{DEPLOY} ref=abc1234", "remote.live.deploy ref=def5678", VERSION]

    def plan(self, app, steps, answer=True, **options):
        self.asked = []
        return app.executor.execute(
            "plan.run", {"steps": steps}, interactive_approver=lambda payload: self.asked.append(payload) or answer, **options
        )

    def test_one_approval_runs_every_step_in_order(self):
        app = self.app()
        result = self.plan(app, self.STEPS, "live")
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertEqual(len(self.asked), 1)
        self.assertEqual([step["step"] for step in self.asked[0]["preview"]["steps"]], self.STEPS)
        outputs = [step["output"]["output"] for step in result.output["steps"]]
        self.assertEqual(outputs, ["none", "deployed abc1234", "deployed def5678", "def5678 built today"])
        self.assertEqual(result.verification["message"], "4 of 4 steps done and checked")
        records = {item["id"]: item for item in app.approvals.list()}
        self.assertEqual({item["status"] for item in records.values()}, {"used"})
        self.assertEqual(sum((item["reason"] or "") == f"part of plan {result.approval_id}" for item in records.values()), 2)
        again = app.executor.execute("plan.run", {"steps": self.STEPS}, approval_id=result.approval_id)
        self.assertEqual(again.status, "approval_invalid")
        self.assertTrue(app.audit.verify_chain()["ok"])

    def test_it_stops_at_the_first_failure_and_takes_the_rest_back(self):
        app = self.app()
        steps = [f"{DEPLOY} ref=abc1234", f"{DEPLOY} ref=bad1", f"{DEPLOY} ref=def5678", VERSION]
        result = self.plan(app, steps)
        self.assertEqual(result.status, "failed")
        self.assertIn(f"stopped after 1 of 4 steps. {steps[1]}: exit code 3 on staging: no such ref: bad1", result.error)
        self.assertIn(f"Not run: {steps[2]}; {VERSION}", result.error)
        self.assertEqual([step["status"] for step in result.output["steps"]], ["succeeded", "failed", "not run", "not run"])
        self.assertEqual(self.env.deployed(), ["abc1234"])
        (unused,) = [item for item in app.approvals.list() if item["status"] not in ("used",)]
        self.assertEqual((unused["args"], unused["status"]), ({"ref": "def5678"}, "expired"))
        late = app.executor.execute(DEPLOY, {"ref": "def5678"}, approval_id=unused["id"])
        self.assertEqual(late.status, "approval_invalid")

    def test_a_step_that_goes_elsewhere_by_then_does_not_run(self):
        app = self.app(
            f'[hosts.staging.commands.move]\nrun = ["sh", "-c", "echo other.example > {self.env.bin}/address"]\ncheck = ["true"]\n'
        )
        result = self.plan(app, ["remote.staging.move", f"{DEPLOY} ref=abc1234"])
        self.assertEqual([step["status"] for step in result.output["steps"]], ["succeeded", "failed"])
        self.assertIn("does not match these exact arguments", result.error)
        self.assertEqual(self.env.deployed(), [])

    def test_stopping_a_plan_takes_the_rest_back(self):
        app = self.app('[hosts.staging.commands.wait]\nrun = ["sleep", "9"]\ncheck = ["true"]\n')
        token = CancelToken()

        def cancel_once_it_runs():  # a fixed time would be too early on a slow computer
            until = time.monotonic() + 8
            while "sleep" not in str(self.ssh_calls()) and time.monotonic() < until:
                time.sleep(0.05)
            token.cancel()

        threading.Thread(target=cancel_once_it_runs, daemon=True).start()
        result = self.plan(app, ["remote.staging.wait", f"{DEPLOY} ref=abc1234"], ctx=app.executor.context(token))
        self.assertEqual(result.status, "cancelled")
        self.assertEqual([step["status"] for step in result.output["steps"]], ["cancelled", "not run"])
        self.assertEqual(sorted(item["status"] for item in app.approvals.list()), ["expired", "used", "used"])
        self.assertEqual(self.env.deployed(), [])

    def test_it_reports_every_step_as_it_happens(self):
        app = self.app()
        context, seen = app.executor.context(), []
        context.on_event = lambda name, data: seen.append((name, data["number"], data["total"]))
        self.plan(app, [VERSION, f"{DEPLOY} ref=abc1234"], ctx=context)
        self.assertEqual(seen, [("step", 1, 2), ("step_done", 1, 2), ("step", 2, 2), ("step_done", 2, 2)])

    def test_a_model_can_ask_for_a_plan_but_not_run_one(self):
        app = self.app()
        asked = self.plan(app, self.STEPS, actor="model", source="model")
        self.assertEqual((asked.status, self.asked), ("approval_required", []))
        looked = self.plan(app, [VERSION, "remote.staging.status"], actor="model", source="model")
        self.assertEqual(looked.status, "failed")
        self.assertIn("one by one", looked.error)
        self.assertEqual((self.ssh_calls(), app.tasks.list()), ([], []))

    def test_no_plan_within_a_plan_or_a_task(self):
        app = self.app()
        self.assertEqual(self.plan(app, ["plan.run steps=time.now"]).status, "invalid_arguments")
        with self.assertRaisesRegex(TaskError, "may not contain a plan"):
            app.tasks.create_plan({"steps": [{"capability_id": "plan.run", "args": {"steps": ["time.now"]}}]})

    def test_policy_judges_every_step(self):
        app = self.app()
        for actor, root in (("user", "~/.ssh"), ("model", "/")):
            result = self.plan(app, [VERSION, f"files.search root={root}"], actor=actor, source="cli")
            self.assertEqual(result.status, "denied", root)
        restart = self.plan(app, ["git.status", "service.restart service=nginx"], False)
        self.assertEqual((restart.status, self.asked[0]["risk"]), ("denied", ["modify", "privileged", "read"]))

    def test_an_approved_plan_means_the_same_files(self):
        app = self.app()
        for name in ("one", "two"):
            (self.env.workspace / name).mkdir()
        steps = ["files.search root=.", f"{DEPLOY} ref=abc1234"]
        os.chdir("one")
        approval_id = self.approved(app, "plan.run", {"steps": steps})
        os.chdir("../two")
        self.assertEqual(app.executor.execute("plan.run", {"steps": steps}, approval_id=approval_id).status, "approval_invalid")
        os.chdir("../one")
        self.assertEqual(app.executor.execute("plan.run", {"steps": steps}, approval_id=approval_id).status, "succeeded")

    def test_a_session_limits_the_steps(self):
        app = self.app()
        app.sessions.create("narrow", allowed_capabilities=["plan.run", VERSION])
        app.sessions.set_current("narrow")
        result = self.plan(app, self.STEPS)
        self.assertEqual((result.status, self.asked), ("capability_not_allowed", []))
        self.assertIn(DEPLOY, result.error)
        self.assertEqual(self.plan(app, [VERSION, VERSION]).status, "succeeded")

    def test_steps_are_written_in_one_way(self):
        registry = self.app().registry
        for text, canonical in {
            f"{DEPLOY} ref=abc1234": f"{DEPLOY} ref=abc1234",
            "time.now": "time.now",
            "time.now timezone='New York'": "time.now 'timezone=New York'",
            "files.search extensions=pdf,docx root=. min_size=5": "files.search extensions=pdf,docx min_size=5",
            "service.status scope=user service=nginx": "service.status scope=user service=nginx",
        }.items():
            self.assertEqual(format_step(*parse_step(text, registry)), canonical)
            self.assertEqual(format_step(*parse_step(canonical, registry)), canonical)
        for text in ("", "nothing.here", f"{DEPLOY} abc", f"{DEPLOY} ref=A", f"{DEPLOY} ref=abc ref=def", "time.now x=1",
                     "files.search min_size=big", "time.now timezone='x", f"{DEPLOY}"):
            with self.subTest(text=text), self.assertRaises(ArgValidationError):
                parse_step(text, registry)


class TypedChainTests(RemoteTestCase):
    def test_a_line_made_of_declared_parts_is_a_plan(self):
        app = self.app()
        deploy, status = f"{DEPLOY} ref=abc1234", "remote.staging.status"
        for text, steps in {
            "ssh to staging, then status, then deploy abc1234": [status, deploy],
            "SSH into staging and then run deploy ref=abc1234.": [deploy],
            "ssh staging; status; deploy abc1234": [status, deploy],
            "log in to staging, check status and deploy abc1234": [status, deploy],
            "ssh to staging && deploy abc1234 && version": [deploy, VERSION],
            "ssh to live, status, then ssh to staging, then status": ["remote.live.status", status],
            "ssh to staging, then version, then time.now": None,
            "ssh to staging, then remote.staging.version": [VERSION],
            "ssh to staging, then remote.live.status": None,
            "ssh to staging": [],
            "ssh to staging, then reboot": None,
            "ssh to staging, then deploy": None,
            "ssh to staging, then deploy -x": None,
            "ssh to elsewhere, then status": None,
            "status, then ssh to staging": None,
            "how do I ssh to staging, then deploy abc1234": None,
            "deploy abc1234": None,
            "": None,
        }.items():
            with self.subTest(text=text):
                self.assertEqual(parse_chain(text, app.registry, app.remote.hosts), steps)

    def test_what_cannot_be_done_is_said_without_a_model(self):
        app = self.app()
        for text, words in {
            "ssh to elsewhere, then deploy abc1234": "elsewhere is not one of them",
            "ssh into root@10.0.0.1": "root@10.0.0.1 is not one of them",
            "ssh to staging": "status, version, deploy REF, echo TEXT",
        }.items():
            route = route_remote(text, app.registry, app.remote)
            self.assertEqual(route.kind, "message")
            self.assertIn(words, route.message)
        for text in ("ssh to staging, then reboot it", "what is ssh?", "ssh keys, how do they work", "hello"):
            self.assertIsNone(route_remote(text, app.registry, app.remote), text)

    def gateway(self, *lines):
        shown, answers = [], iter(lines)

        def read(prompt):
            shown.append(prompt)
            return "" if prompt.startswith("-- more") else next(answers, "quit")

        with FakeModel([{"content": "from the model"}]) as model:
            Gateway(self.env.app(model.url), input_fn=read, output_fn=shown.append, interactive=True).run()
            self.model_calls = len(model.requests)
        return "\n".join(shown)

    def test_in_the_gateway(self):
        shown = self.gateway("ssh to staging, then deploy abc1234, then version", "y")
        self.assertIn("Approval required: plan.run", shown)
        self.assertEqual((self.env.deployed(), self.model_calls), (["abc1234"], 0))
        self.assertIn("2 of 2 steps done and checked", shown)
        self.gateway("ssh to staging, then deploy def5678", "n")
        self.assertEqual(self.env.deployed(), ["abc1234"])
        self.assertIn("deploy REF", self.gateway("remote"))

    def test_the_audit_log_shows_what_was_printed(self):
        self.env.remote(REMOTE + '[hosts.staging.commands.log]\nrun = ["seq", "40"]\nchanges = false\n')
        shown = self.gateway("ssh to staging, then log", "audit show 1", "audit show 99", "audit show x")
        self.assertIn("\noutput:\n  1\n  2\n  3\n", shown)
        self.assertIn("There is no audit record 99.", shown)
        self.assertIn("There is no audit record x.", shown)

    def test_production_in_the_gateway(self):
        shown = self.gateway("ssh to live, then deploy abc1234", "y")
        self.assertIn("This changes production. To approve, type live: ", shown)
        self.assertIn("That is not live.", shown)
        self.assertEqual(self.env.deployed(), [])
        self.gateway("ssh to live, then deploy abc1234", "live")
        self.assertEqual(self.env.deployed(), ["abc1234"])

    def test_on_the_command_line(self):
        looked = self.env.cli("dispatch", "--json", "--", "?", "ssh", "to", "staging,", "then", "version")
        self.assertEqual(json.loads(looked.stdout)["output"]["output"], "none")
        asked = self.env.cli("dispatch", "--json", "--", "?", "ssh", "to", "staging,", "then", "status,", "then", "deploy", "abc1234")
        self.assertEqual((asked.returncode, json.loads(asked.stdout)["capability_id"]), (2, "plan.run"))
        nowhere = self.env.cli("dispatch", "--", "?", "ssh", "to", "elsewhere")
        self.assertEqual(nowhere.returncode, 1)
        self.assertIn("sakura remote template", nowhere.stdout)
        self.assertEqual(self.env.deployed(), [])


class CommandLineTests(RemoteTestCase):
    def test_list_check_and_template(self):
        listed = self.env.cli("remote").stdout
        self.assertRegex(listed, r"staging: staging, ssh staging\n  status .*\(only reads\)\n  version .*\(only reads\)\n  deploy REF +Deploy REF +\(asks first\)")
        self.assertRegex(listed, r"live: production, ssh live\n.*\n  deploy REF .*\(asks for the name\)")
        facts = json.loads(self.env.cli("remote", "list", "--json").stdout)
        self.assertEqual([host["name"] for host in facts["hosts"]], ["staging", "live"])
        self.assertEqual(facts["hosts"][0]["commands"][1]["capability"], DEPLOY)
        checked = self.env.cli("remote", "check")
        self.assertEqual((checked.returncode, checked.stdout.count("ok ")), (0, 2), checked.stdout)
        (self.env.bin / "refuse").write_text("Permission denied (publickey).")
        failed = self.env.cli("remote", "check", "staging")
        self.assertEqual(failed.returncode, 1)
        self.assertIn("ssh-add -l", failed.stdout)
        self.assertEqual(self.env.cli("remote", "check", "nowhere").returncode, 1)
        self.assertEqual(tomllib.loads(self.env.cli("remote", "template").stdout), tomllib.loads(remote.TEMPLATE))

    def test_nothing_declared(self):
        (Path(self.env.env["SAKURA_HOME"]) / "remote.toml").unlink()
        for arguments in ((), ("list",), ("check",)):
            shown = self.env.cli("remote", *arguments)
            self.assertEqual(shown.returncode, 0)
            self.assertIn("sakura remote template", shown.stdout)

    def test_a_support_bundle_names_no_host(self):
        self.app()
        bundle = self.env.cli("diagnostics").stdout
        self.assertIn('"plan.run"', bundle)
        self.assertNotIn("staging", bundle)


if __name__ == "__main__":
    unittest.main()
