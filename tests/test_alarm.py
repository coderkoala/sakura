"""An alarm rings until it is answered. Nothing here reaches a loudspeaker."""

import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sakura import alarm, desk, said
from sakura.instant import answer_now
from sakura.hotkey import HotkeySession
from sakura.planner import PlanResult
from support import RING_HERE, make_app, write_executable


class AlarmTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)

    def fire(self, **more):
        job = self.app.jobs.submit_reminder("Wake up", nag_seconds=600, alarm=True, **more)
        with mock.patch.object(self.app.jobs, "announce") as announce:
            self.app.jobs.worker(once=True)
        self.assertTrue(announce.call_args.kwargs["through"])
        return job["id"]

    def bell(self, rounds):
        def work(go_on):
            while go_on():
                rounds.append(time.monotonic())
                time.sleep(0.01)
        return lambda app, job_id: alarm.Bell(app, job_id, work)

    def test_it_rings_until_the_button_and_comes_again_when_nobody_answers(self):
        for pressed, left in (("done", 0), ("", 1), ("10m", 1)):
            with self.subTest(pressed):
                job, rounds = self.fire(), []

                def press(pop_up, pressed=pressed, rounds=rounds):  # when it has rung, however slow the machine is
                    until = time.monotonic() + 10
                    while len(rounds) < 2 and time.monotonic() < until:
                        time.sleep(0.01)
                    return pressed

                desk.ask_reminder(self.app, job, ask=press, bell=self.bell(rounds))
                self.assertGreater(len(rounds), 1)
                self.assertEqual(alarm.ringing(self.app.db), "")
                waiting = self.app.jobs.list("scheduled")
                self.assertEqual((len(waiting), all(each["payload"]["alarm"] for each in waiting)), (left, True))
                for each in waiting:
                    self.app.jobs.cancel(each["id"])

    def test_it_goes_on_when_the_pop_up_cannot_be_shown(self):
        job, rounds = self.fire(), []

        def work(go_on):
            while go_on() and len(rounds) < 20:
                rounds.append(1)
                time.sleep(0.01)

        desk.ask_reminder(self.app, job, ask=lambda pop_up: desk.UNSEEN, bell=lambda app, job_id: alarm.Bell(app, job_id, work))
        self.assertEqual(len(rounds), 20, "nobody turned it off")

    def test_it_rings_without_a_unit_and_without_a_screen(self):
        fake, empty = self.tmp / "bin", {"PATH": str(self.tmp / "bin"), "DISPLAY": "", "WAYLAND_DISPLAY": ""}
        fake.mkdir()
        for unit, code in (("", 0), ("1", 1)):  # not started by systemd, and by systemd that fails
            with self.subTest(unit):
                write_executable(fake / "systemd-run", f"#!/bin/sh\nexit {code}\n")
                with mock.patch.dict("os.environ", {**empty, "SAKURA_SYSTEMD_RUN": unit}), mock.patch.object(self.app.jobs, "_ring_here") as here:
                    job = self.app.jobs.submit_reminder("Wake up", alarm=True)
                    self.app.jobs.submit_reminder("tea")
                    self.app.jobs.worker(once=True)
                self.assertEqual([call.args[0][1:] for call in here.call_args_list], [["remind", "--ask", job["id"]]])
        started = write_executable(self.tmp / "started", f"#!/bin/sh\nsleep 0.2\necho $1 > {self.tmp}/said\n")
        self.assertTrue(RING_HERE([str(started), "rang"], {"PATH": "/usr/bin:/bin", "SAKURA_SYSTEMD_RUN": "1"}))
        self.assertEqual((self.tmp / "said").read_text(), "rang\n", "under systemd the worker waits for it")
        self.assertFalse(RING_HERE([str(self.tmp / "nothing")], {}))

    def test_a_timer_ends_to_the_second(self):
        """Every worker of the minute waits for what is due in it, and no longer."""
        now = [time.time() // 60 * 60 + 60]
        ran = []

        def sleep(seconds):
            self.assertLessEqual(seconds, 1)
            now[0] += seconds

        def due(seconds):
            return self.app.jobs.submit_reminder("tea", due_at=datetime.fromtimestamp(now[0] + seconds, timezone.utc).isoformat())["id"]

        def run_pending(max_jobs=None):
            ran.append(round(now[0] % 60))
            self.app.jobs.cancel(ids.pop(0))
            return [1]

        self.assertEqual(self.app.jobs._to_the_second(lambda: now[0], sleep), 0)
        ids = [due(16), due(40)]
        later = due(75)
        with mock.patch.object(self.app.jobs, "run_pending", run_pending):
            self.assertEqual(self.app.jobs._to_the_second(lambda: now[0], sleep), 2)
        self.assertEqual((ran, round(now[0] % 60)), ([16, 40], 40))
        self.assertEqual([each["id"] for each in self.app.jobs.list("scheduled")], [later])

    def test_stop_said_elsewhere_ends_the_sound(self):
        job, rounds = self.fire(), []

        def ask(pop_up):
            time.sleep(0.05)
            self.assertTrue(alarm.stop(self.app))
            time.sleep(0.1)
            ended = len(rounds)
            time.sleep(0.1)
            self.assertEqual(len(rounds), ended)
            return ""

        desk.ask_reminder(self.app, job, ask=ask, bell=self.bell(rounds))
        self.assertEqual(self.app.jobs.list("scheduled"), [])
        self.assertFalse(alarm.stop(self.app))

    def test_the_sound_gets_louder_and_the_volume_goes_back(self):
        heard, orders, turns = self.tmp / "heard", [], iter([True, True, False])
        alarm.ring(lambda: next(turns), sound=lambda rate: [sys.executable, "-c", "import sys; open(sys.argv[1],'ab').write(sys.stdin.buffer.read())", str(heard)], louder=lambda: orders.append("up") or (lambda: orders.append("back")))
        self.assertEqual(orders, ["up", "back"])
        self.assertEqual(heard.read_bytes(), alarm.rings(0.25) + alarm.rings(0.4))
        with mock.patch.object(alarm, "_wpctl", side_effect=lambda *args: orders.append(args) or "Volume: 0.10 [MUTED]"):
            alarm._louder()()
        self.assertEqual([each[2] for each in orders if each[0] in ("set-volume", "set-mute")], ["0.6", "0", "0.10", "1"])

    def test_words(self):
        for text, when in (("Wake me up at six.", "at 6:00 am"), ("Set an alarm for six thirty tomorrow morning.", "tomorrow at 6:30 am"), ("Set an alarm for 7 p.m.", "at 7 pm"), ("Set an alarm for twenty minutes.", "+20m")):
            self.assertEqual(said.alarm(text)["when"], when, text)
        self.assertEqual(said.alarm("Wake me up every morning at six.")["every"], "day")
        for text in ("Set an alarm for seven.", "Wake me up when it is over.", "Wake me up at six and play music."):
            self.assertIsNone(said.alarm(text), text)


class QuickAnswerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = make_app(Path(tmp.name).resolve())
        self.addCleanup(self.app.close)

    def ask(self, text, aloud=True):
        waiting = self.app.executor.execute("money.spent", {"amount": "20", "what": "tea"}, actor="model", source="model")
        paused = PlanResult("approval_required", approval={"approval_id": waiting.approval_id})
        paused.paused = SimpleNamespace(lookups=None)
        session = HotkeySession(self.app, approval_callback=lambda payload: True, aloud=aloud)
        with mock.patch.object(self.app.planner, "ask", return_value=paused), mock.patch.object(self.app.planner, "carry_on", return_value=PlanResult("succeeded", answer="from the model")):
            return session.ask(text), session

    def test_one_thing_is_answered_without_the_model(self):
        result, session = self.ask("Please note twenty for tea")
        self.assertEqual(result.answer, "Noted: 20 NPR for tea.")
        self.assertEqual(session.history.get_messages(session.conversation_id)[-1]["metadata"]["tools"], ["money.spent"])

    def test_more_than_one_thing_goes_on_and_so_does_the_window(self):
        self.assertEqual(self.ask("Note twenty for tea and remind me of the milk")[0].answer, "from the model")
        for text in ("Note all of my expenses", "Note twenty for tea. Tell me the total", "Note twenty for tea\nmilk 30", "Note these", "Note twenty for tea, milk 30"):
            self.assertEqual(self.ask(text, aloud=False)[0].answer, "from the model", text)

    def test_a_typed_request_does_not_wait_for_the_model_either(self):
        self.assertEqual(self.ask("Please note twenty for tea", aloud=False)[0].answer, "Noted: 20 NPR for tea.")

    def test_a_piece_of_work_is_not_left_after_its_first_step(self):
        session = HotkeySession(self.app, approval_callback=lambda payload: True)
        done = SimpleNamespace(ok=True, output={}, args={"amount": "20", "what": "tea"})
        ask = lambda tool, steps: session._said_at_once("fix the failing test", {"capability_id": tool}, done, self.app.executor.context(), steps)
        self.assertIsNone(ask("files.edit", []))
        self.assertIsNone(ask("repos.commit", []))
        self.assertIsNone(ask("money.spent", [{"status": "succeeded", "capability_id": "money.spent"}]))

    def test_good_morning_is_the_day_and_no_check_up(self):
        said = answer_now(self.app, "Good morning!")
        self.assertTrue(said.answer.startswith("Good morning. Nothing is planned for today"), said.answer)
        self.assertIsNone(answer_now(self.app, "How do you say good morning in Nepali and French?"))

    def test_the_calendar_is_offered_for_a_day_and_the_way_to_change_it_afterwards(self):
        shelf = self.app.planner.shelf
        self.assertIn("calendar.add_event", shelf.offer("Put dinner with Ramesh on Friday at seven"))
        self.assertNotIn("calendar.add_event", shelf.offer("What is the capital of France"))
        self.assertIn("calendar.move", shelf.offer("Make it four", ["calendar.add_event"]))
        self.assertIn("money.correct", shelf.offer("Sorry, that was four hundred", ["money.spent"]))
        self.assertIn("- money.forget ", shelf.offer("That's wrong, delete it", ["money.spent", "spending.summary"], roomy=True))
        self.assertIn("- money.forget ", shelf.offer("The 450 for lunch is wrong, take it out", ["spending.summary"], roomy=True))
        self.assertNotIn("money.forget", shelf.offer("Cancel lunch on Friday", ["calendar.add_event"], roomy=True))


if __name__ == "__main__":
    unittest.main()
