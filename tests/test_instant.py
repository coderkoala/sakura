"""Instant answers without a model: matching rules, answers, and the way back to the model."""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from support import make_app
from test_offline_ux import unreachable_config

from sakura import instant_caps
from sakura.capabilities import CapabilityContext
from sakura.context import estimate_tokens
from sakura.evals import EvalEnv
from sakura.gateway import Gateway
from sakura.asked import measured
from sakura.instant import answer_now, find_match


class InstantCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.enterContext(mock.patch.dict(os.environ, {"HOME": str(self.home)}))
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.work)
        self.app = make_app(self.tmp, config=unreachable_config())
        self.addCleanup(self.app.close)

    def answer(self, text):
        return answer_now(self.app, text)


class MatchingTests(InstantCase):
    def test_a_project_is_no_day(self):
        self.assertIsNone(self.answer("What did I do on the weather station today?"))
        self.assertIsNotNone(self.answer("What did I do today?"))

    def test_percent_and_units_without_a_tool(self):
        for text, wanted in (("15% of 80", "15% of 80 is 12."), ("10 km in miles", "10 km is about 6.21 miles."), ("-10 celsius in fahrenheit", "-10 celsius is 14 fahrenheit."), ("how many feet is 3 meters?", "3 meters is about 9.84 feet.")):
            self.assertEqual(measured(text), wanted)
        for text in ("5 apples in pears", "20 people in Pokhara", "3 km in kg"):
            self.assertIsNone(measured(text), text)

    def test_what_is_only_counted_needs_no_model(self):
        for text, wanted in (("Convert 5 feet 8 inches to centimetres", "5 feet 8 is 173 centimetres."), ("What is half of 750?", "Half of 750 is 375."), ("When is sunset?", "The sun sets")):
            with self.subTest(text):
                found = self.answer(text)
                self.assertTrue(found.answer.startswith(wanted), found.answer)
                self.assertTrue(found.result.ok)
                self.assertIn("counted here", found.provenance)
        self.assertIsNone(self.answer("Convert this file to a table"))

    def test_examples_reach_their_own_capability_with_the_right_arguments(self):
        cases = {
            "how much disk space is free": ("system.status", {}),
            "how much free space is left on my root drive": ("system.status", {}),
            "how much ram is free": ("system.status", {}),
            "how much vram is in use": ("system.status", {}),
            "disk usage": ("system.status", {}),
            "is the disk full": ("system.status", {}),
            "what is using port 8080": ("ports.port", {"port": 8080}),
            "which process is listening on 8080": ("ports.port", {"port": 8080}),
            "which ports are open": ("ports.listening", {}),
            "is nginx running": ("service.status", {"service": "nginx", "scope": "system"}),
            "which branch is this": ("git.status", {"path": "."}),
            "any uncommitted changes": ("git.status", {"path": "."}),
            "is git installed": ("programs.installed", {"program": "git"}),
            "where is my cv": ("lookup.find", {"query": "cv"}),
            "where did i put my tax documents": ("lookup.find", {"query": "tax documents"}),
            "find notes about deploy": ("lookup.find", {"query": "deploy"}),
            "what is my ip address": ("network.status", {}),
            "what's my ip": ("network.status", {}),
            "is the vpn up": ("network.status", {}),
            "how loud is it": ("sound.volume", {}),
            "battery left": ("battery.status", {}),
            "what's the time": ("time.now", {}),
            "what day is it today": ("time.now", {}),
            "what time is it in tokyo": ("time.now", {"timezone": "tokyo"}),
            "what is 15:00 berlin here": ("time.convert", {"when": "15:00", "from_zone": "berlin", "to_zone": "here"}),
            "what is 15:00 berlin in tokyo": ("time.convert", {"when": "15:00", "from_zone": "berlin", "to_zone": "tokyo"}),
            "what is 09:30 new york in kathmandu": ("time.convert", {"when": "09:30", "from_zone": "new york", "to_zone": "kathmandu"}),
            "what programs are running": ("programs.running", {"sort": "cpu"}),
            "what's eating all my RAM": ("programs.running", {"sort": "memory"}),
            "convert this file": ("media.suggest", {}),
            "convert this file to mp3": ("media.suggest", {"format": "mp3"}),
            "how many letters are in strawberry": ("numbers.letters", {"text": "strawberry"}),
            "how many r letters are in strawberry": ("numbers.letters", {"letter": "r", "text": "strawberry"}),
            "how many words are in the quick brown fox": ("numbers.words", {"text": "the quick brown fox"}),
            "what is 17.5% of 23480": ("numbers.percent", {"percent": "17.5%", "value": "23480"}),
            "what is 12 plus 7": ("numbers.arithmetic", {"left": "12", "right": "7", "operation": "plus"}),
            "what is 48271 times 9137": ("numbers.arithmetic", {"left": "48271", "right": "9137", "operation": "times"}),
            "what is the sum of 12 and 34": ("numbers.sum", {"a": "12", "b": "34"}),
            "how many days between 2024-01-01 and 2025-01-01": ("numbers.days", {"start": "2024-01-01", "end": "2025-01-01"}),
            "how many km are in 5 miles": ("numbers.units", {"amount": "5", "from": "miles", "to": "km"}),
        }
        for text, (capability_id, wanted) in cases.items():
            with self.subTest(text=text):
                match = find_match(text, self.app.registry.list())
                self.assertIsNotNone(match, text)
                self.assertEqual(match.capability.id, capability_id, text)
                checked = match.capability.validate(wanted)
                for key, value in wanted.items():
                    self.assertEqual(match.args.get(key), checked.get(key), (text, key))

    def every_declared_example(self, quarter: int) -> None:
        """Each example against every capability is slow, so four tests share them: scripts/check.sh runs those side by side."""
        examples = [(capability, phrase, args) for capability in self.app.registry.list() for phrase, args in capability.examples]
        self.assertGreater(len(examples), 100)
        for capability, phrase, args in examples[quarter::4]:
            with self.subTest(capability=capability.id, phrase=phrase):
                match = find_match(phrase, self.app.registry.list(), require_ready=False)
                self.assertIsNotNone(match)
                self.assertEqual(match.capability.id, capability.id)
                self.assertEqual(match.args, capability.validate(args or {}))

    def test_every_declared_example_reaches_its_own_capability_and_arguments_1(self):
        self.every_declared_example(0)

    def test_every_declared_example_reaches_its_own_capability_and_arguments_2(self):
        self.every_declared_example(1)

    def test_every_declared_example_reaches_its_own_capability_and_arguments_3(self):
        self.every_declared_example(2)

    def test_every_declared_example_reaches_its_own_capability_and_arguments_4(self):
        self.every_declared_example(3)

    def test_two_capabilities_fitting_hands_the_question_to_the_model(self):
        original = self.app.registry.get("time.now")
        duplicate = type(original)(
            id="clock.duplicate",
            description=original.description,
            args={},
            risk=frozenset({"read"}),
            permission="read-only clock",
            idempotency="read-only",
            rollback="none",
            preview_fn=original.preview_fn,
            run_fn=original.run_fn,
            verify_fn=original.verify_fn,
            examples=(("what time is it", {}),),
            answer_fn=original.answer_fn,
        )
        self.assertIsNone(find_match("what time is it", [original, duplicate]))

    def test_the_more_specific_fit_wins_a_generic_phrase(self):
        # A free-name contact card ("who is <name>") must not steal a concrete port question.
        self.assertEqual(
            find_match("who is listening on port 8080", self.app.registry.list()).capability.id,
            "ports.port",
        )

    def test_other_words_for_the_same_thing_are_understood(self):
        self.assertEqual(find_match("what is using the ram", self.app.registry.list()).capability.id, "programs.running")
        self.assertEqual(find_match("how much free space is left on my root drive", self.app.registry.list()).capability.id, "system.status")

    def test_one_unexplained_word_and_look_alikes_go_to_the_model(self):
        look_alikes = (
            "how much free time do I have",
            "why is my disk full",
            "is the internet down because of X",
            "delete this file",
            "how do I free disk space",
            "can you free up disk space",
            "how much disk space does docker use",
            "how much memory does a goldfish have",
            "how much RAM should I buy",
            "what is a port",
            "what is port 443 used for",
            "what is my purpose",
            "is the disk full on the server",
            "what was the disk usage yesterday",
            "how loud is a jet engine",
            "what time is the meeting",
            "what is the best gpu",
            "how long does a battery last on average",
            "is git better than svn",
            "what branch should I use",
            "which ports are open on 10.0.0.5",
            "is the vpn safe",
            "what's using port 8080 and is nginx running",
            "how much space is there between planets",
            "disk full, what should I delete",
            "how strong is the network effect",
            "what is free memory",
            "find notes about deploy and email them to asha",
            "where is my cv and why is it old",
            "is port 8080 the right one for this",
            "kill what is using port 8080",
            "how much is left",
            "is it working",
            "what is running",
            "how is the weather in Paris",
            "show me the running shoes",
            "what day is Dashain",
            "clean the repo",
            "free memory",
            "is the internet good for kids",
            "how many rs are in a dollar",
            "what is 9/11",
        )
        for text in look_alikes:
            with self.subTest(text=text):
                self.assertIsNone(self.answer(text), text)

    def test_all_parts_of_a_list_must_fit_or_the_model_gets_it(self):
        self.assertIsNotNone(self.answer("how much memory and disk is free"))
        self.assertIsNone(self.answer("is the laptop charging and how loud is it"))

    def test_free_names_stop_at_and_because_and_at_four_words(self):
        match = find_match("find notes about alpha beta gamma delta epsilon", self.app.registry.list(), require_ready=False)
        self.assertIsNone(match)
        match = find_match("find notes about deploy", self.app.registry.list())
        self.assertEqual(match.args["query"], "deploy")
        self.assertIsNone(find_match("find notes about deploy and test", self.app.registry.list()))

    def test_commands_need_a_short_form(self):
        self.assertIsNotNone(find_match("disk usage", self.app.registry.list()))
        self.assertIsNone(find_match("time is it", self.app.registry.list()))
        self.assertIsNone(find_match("clean the repo", self.app.registry.list()))
        self.assertIsNone(find_match("delete this file", self.app.registry.list()))

    def test_nothing_found_goes_on_to_the_model(self):
        self.addCleanup(os.chdir, os.getcwd())
        self.assertEqual(self.answer("where is my cv"), None)
        (self.home / "cv.pdf").write_text("cv")
        found = self.answer("where is my cv")
        self.assertIsNotNone(found)
        self.assertIn(str(self.home / "cv.pdf"), found.answer)
        self.assertIsNone(self.answer("where is my mind"))

    def test_five_questions_of_21_december_are_fixed(self):
        (self.home / "cv.pdf").write_text("cv")
        self.app.memory.add("user", "We deploy on Friday", source="cli")
        (self.work / "song.mp3").write_bytes(b"ID3")
        self.assertIn("Disk", self.answer("disk/VRAM free").answer)
        self.assertIn("deploy", self.answer("find notes about deploy").answer)
        self.assertIn("song.mp3", self.answer("convert this file").answer)
        self.assertIn("cv.pdf", self.answer("where is my cv").answer)
        piped = self.answer("why did this fail")
        self.assertIsNone(piped)


class AnswerTests(InstantCase):
    def test_time_and_time_zone_answers_need_no_model(self):
        now = self.answer("what time is it")
        self.assertEqual(now.capability_id, "time.now")
        self.assertIn("It is", now.answer)
        self.assertIn(str(time.localtime().tm_year), now.answer)
        tokyo = self.answer("what time is it in tokyo")
        self.assertIn("Asia/Tokyo", tokyo.answer)

    def test_clock_times_convert_between_time_zones_without_a_model(self):
        berlin = self.answer("what is 15:00 berlin in tokyo")
        self.assertEqual(berlin.capability_id, "time.convert")
        self.assertIn("Asia/Tokyo", berlin.answer)
        self.assertIn("23:00" if time.localtime().tm_mon in (11, 12, 1, 2) else "22:00", berlin.answer)
        local = self.answer("what is 15:00 berlin here")
        self.assertEqual(local.capability_id, "time.convert")
        self.assertIn("Europe/Berlin", local.answer)
        self.assertIsNone(self.answer("what is 99:99 berlin here"))

    def test_ports_answers_read_proc_and_skip_hidden_owners(self):
        proc = self.tmp / "proc"
        (proc / "net").mkdir(parents=True)
        row = "   0: 00000000:{port} 00000000:0000 0A 00000000:00000000 00:00000000 00000000  1000        0 {inode} 1 0 100 0 0 10 0\n"
        (proc / "net/tcp").write_text(
            "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
            + row.format(port=f"{8080:04X}", inode="111")
            + row.format(port=f"{22:04X}", inode="222")
            + row.format(port=f"{4444:04X}", inode="333").replace(" 0A ", " 01 ")
        )
        owner = proc / "123"
        (owner / "fd").mkdir(parents=True)
        (owner / "comm").write_text("python3\n")
        os.symlink("socket:[111]", owner / "fd/3")
        with mock.patch.object(instant_caps, "PROC", proc):
            answer = self.answer("what is using port 8080")
            self.assertIn("python3", answer.answer)
            self.assertIn("123", answer.answer)
            hidden = self.answer("anything listening on port 22")
            self.assertIn("not visible", hidden.answer)
            nothing = self.answer("what is on port 9999")
            self.assertIn("Nothing is listening", nothing.answer)
            assert_hidden = self.answer("what is on port 4444")
            self.assertIn("Nothing is listening", assert_hidden.answer)
            listing = self.answer("which ports are listening")
            self.assertIn("8080", listing.answer)
            self.assertIn("22", listing.answer)
            self.assertNotIn("4444", listing.answer)

    def test_installed_programs_follow_path(self):
        bindir = self.tmp / "bin"
        bindir.mkdir()
        program = bindir / "ffmpeg"
        program.write_text("#!/bin/sh\n")
        program.chmod(0o755)
        capability = self.app.registry.get("programs.installed")
        ctx = CapabilityContext(env={"PATH": str(bindir)})
        args = capability.validate({"program": "ffmpeg"})
        output = capability.run(ctx, args)
        self.assertTrue(capability.verify(ctx, args, output).passed)
        self.assertIn(str(program), capability.answer_fn(ctx, args, output))
        args = capability.validate({"program": "nope"})
        output = capability.run(ctx, args)
        self.assertTrue(capability.verify(ctx, args, output).passed)
        self.assertIn("not installed", capability.answer_fn(ctx, args, output))

    def test_lookup_shows_files_notes_and_document_lines(self):
        (self.home / "cv.pdf").write_text("curriculum vitae")
        (self.home / ".ssh").mkdir()
        (self.home / ".ssh" / "cv-secret").write_text("secret")
        (self.home / "cv.secret.age").write_text("secret")
        outside = self.tmp / "outside-cv-secret.txt"
        outside.write_text("outside")
        (self.home / "cv-link.txt").symlink_to(outside)
        self.app.memory.add("user", "Deploy happens on Friday", source="cli")
        notes = self.tmp / "notes"
        notes.mkdir()
        (notes / "runbook.md").write_text("Deploy notes\nRun the deploy script after tests.\n")
        self.app.documents.add(notes)
        cv = self.answer("where is my cv")
        self.assertIn(str(self.home / "cv.pdf"), cv.answer)
        self.assertNotIn(".ssh", cv.answer)
        self.assertNotIn("secret.age", cv.answer)
        self.assertNotIn("cv-link", cv.answer)
        deploy = self.answer("find notes about deploy")
        self.assertIn("Deploy happens on Friday", deploy.answer)
        self.assertIn("runbook.md", deploy.answer)
        self.assertNotIn("report.md", deploy.answer)
        capability = self.app.registry.get("lookup.find")
        ctx = self.app.executor.context()
        args = capability.validate({"query": "cv"})
        output = capability.run(ctx, args)
        self.assertTrue(capability.verify(ctx, args, output).passed)
        changed = json.loads(json.dumps(output))
        changed["results"][0]["path"] = str(self.home / "invented.pdf")
        self.assertFalse(capability.verify(ctx, args, changed).passed)

    def test_convert_this_file_only_prints_a_quoted_command(self):
        (self.work / "song.mp3").write_bytes(b"ID3")
        answer = self.answer("convert this file")
        self.assertIn('"song.mp3"', answer.answer)
        self.assertIn("?music convert", answer.answer)
        self.assertIn("Nothing was run", answer.answer)
        self.assertFalse((self.work / "song.ogg").exists())
        target = self.answer("convert this file to mp3")
        self.assertIn("to mp3", target.answer)
        empty = self.tmp / "empty"
        empty.mkdir()
        os.chdir(empty)
        self.assertIn("No media files", self.answer("convert this file").answer)

    def test_numbers_count_dates_units_and_refuse_9_over_11(self):
        cases = {
            "how many letters are in strawberry": "10 letters",
            "how many r letters are in strawberry": "3 letter",
            "how many r's are in strawberry": "3 letter",
            "how many words are in the quick brown fox": "4 words",
            "what is 17.5% of 23480": "4109",
            "what is 20 percent of 80": "16",
            "what is 12 plus 7": "19",
            "what is 12 minus 5": "7",
            "what is 12 times 7": "84",
            "what is 12 divided by 4": "3",
            "what is the sum of 12 and 34": "46",
            "how many days between 2024-01-01 and 2025-01-01": "366 days",
            "how many minutes are in 2 hours": "120 minutes",
            "here": None,
        }
        for text, wanted in cases.items():
            if wanted is None:
                continue
            with self.subTest(text=text):
                answer = self.answer(text)
                self.assertIsNotNone(answer, text)
                self.assertIn(wanted, answer.answer, text)
        self.assertIsNone(self.answer("what is 9/11"))
        unit = self.answer("how many km are in 5 miles")
        self.assertIn("8.046", unit.answer)

    def test_system_and_other_answer_formatters(self):
        status = self.app.registry.get("system.status")
        ctx = self.app.executor.context()
        lines = status.answer_fn(ctx, {}, {
            "filesystems": [
                {"mount": "/", "total_bytes": 100 * 1024**3, "free_bytes": 40 * 1024**3, "used_bytes": 60 * 1024**3},
                {"mount": "/home", "total_bytes": 50 * 1024**3, "free_bytes": 10 * 1024**3, "used_bytes": 40 * 1024**3},
            ],
            "memory": {"total_bytes": 16 * 1024**3, "available_bytes": 4 * 1024**3, "swap_total_bytes": 8 * 1024**3, "swap_free_bytes": 6 * 1024**3},
            "gpus": [],
        })
        joined = "\n".join(lines)
        self.assertIn("Disk /:", joined)
        self.assertIn("Disk /home:", joined)
        self.assertIn("swap", joined)
        self.assertIn("No NVIDIA GPU found", joined)
        with_gpu = status.answer_fn(ctx, {}, {"filesystems": [], "memory": {}, "gpus": [{"name": "RTX", "memory_total_mib": 8000, "memory_free_mib": 7000, "memory_used_mib": 1000}]})
        self.assertIn("RTX", "\n".join(with_gpu))
        for cap_id, args, output, wanted in (
            ("battery.status", {}, {"percent": 50, "state": "discharging", "plugged_in": False, "hours_left": 2.0}, "Battery: 50%"),
            ("network.status", {}, {"online": "yes", "connections": [{"kind": "Wi-Fi", "name": "Home", "device": "wlan0", "address": "192.168.1.2", "signal_percent": 70}]}, "192.168.1.2"),
            ("sound.volume", {}, {"percent": 40, "muted": True}, "muted"),
            ("git.status", {}, {"branch_header": "main", "entries": [], "clean": True}, "working tree clean"),
            ("service.status", {}, {"service": "nginx", "active": True, "active_state": "active", "sub_state": "running", "load_state": "loaded"}, "nginx is active"),
        ):
            with self.subTest(cap=cap_id):
                said = self.app.registry.get(cap_id).answer_fn(ctx, args, output)
                self.assertIn(wanted, "\n".join(said) if isinstance(said, list) else said)

    def test_instant_answers_are_fast_and_audited_through_executor(self):
        started = time.monotonic()
        answer = self.answer("what time is it")
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertTrue(answer.result.verification["passed"])
        record = self.app.audit.get(answer.result.audit_id)
        self.assertEqual((record["capability_id"], record["actor"], record["source"]), ("time.now", "user", "deterministic"))


class EntryPointTests(unittest.TestCase):
    def test_gateway_answers_instantly_without_a_model(self):
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            app = make_app(tmp, config=unreachable_config())
            self.addCleanup(app.close)
            said = []
            gateway = Gateway(app, input_fn=lambda prompt: "", output_fn=said.append, interactive=False)
            gateway.handle_line("what time is it")
            text = "\n".join(said)
            self.assertIn("It is", text)
            self.assertNotIn("model_unavailable", text)

    def test_words_that_point_at_something_are_no_city_and_no_list(self):
        with tempfile.TemporaryDirectory() as folder:
            app = make_app(Path(folder), config=unreachable_config())
            self.addCleanup(app.close)
            for asked in ("What is the time in the video?", "What is on the other list?", "How many letters does my name have?"):
                self.assertIsNone(answer_now(app, asked), asked)
            for asked in ("What is the time in Lisbon?", "What is the time in the Netherlands?", "How many letters does strawberry have?"):
                self.assertIsNotNone(answer_now(app, asked), asked)

    def test_sakura_ask_always_asks_the_model(self):
        with tempfile.TemporaryDirectory() as folder:
            env = EvalEnv(Path(folder))
            with env.active():
                proc = env.cli("ask", "what time is it", "--json")
        self.assertEqual(proc.returncode, 3)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["status"], "model_unavailable")
        self.assertNotIn("It is", proc.stdout)

    def test_cli_dispatch_answers_instantly_without_a_model(self):
        with tempfile.TemporaryDirectory() as folder:
            env = EvalEnv(Path(folder))
            with env.active():
                proc = env.cli("dispatch", "--", "?", "what", "time", "is", "it")
                piped = env.cli("dispatch", "--json", "--", "?", "what", "is", "12", "plus", "7")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("It is", proc.stdout)
        self.assertNotIn("model_unavailable", proc.stdout)
        payload = json.loads(piped.stdout)
        self.assertEqual((payload["kind"], payload["status"], payload["capability_id"]), ("instant", "succeeded", "numbers.arithmetic"))
        self.assertIn("19", payload["answer"])

    def test_examples_and_messages_stay_small(self):
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            app = make_app(tmp)
            self.addCleanup(app.close)
            self.assertLessEqual(estimate_tokens(app.planner.shelf.offer("which one is left?")), 350)


if __name__ == "__main__":
    unittest.main()
