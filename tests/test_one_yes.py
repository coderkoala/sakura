import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from support import make_app

from sakura import gateway as gateway_module
from sakura.contacts import city_today
from sakura.gateway import Gateway
from sakura.gateway_render import may_stand, undoable
from sakura.planner import PlanResult


class OneYesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = make_app(Path(tmp.name).resolve())
        self.addCleanup(self.app.close)
        day = city_today() + timedelta(days=2)
        self.app.calendar.add_event("Dentist", f"{day}T10:30:00", f"{day}T11:00:00")
        self.app.memory.add("user", "blood group B+", source="cli")
        self.out: list[str] = []
        self.gateway = Gateway(self.app, input_fn=lambda prompt: "", output_fn=self.out.append, interactive=True)
        self.gateway.screen = True

    def request(self, tool, **args):
        asked = self.app.executor.execute(tool, args, actor="model", source="model")
        self.assertEqual(asked.status, "approval_required", asked.error)
        return asked

    def ask(self, keys, *requests):
        """The model asks for these one after the other, and the owner has these keys to press. Returns how many cards were shown."""
        keys, results = list(keys), [PlanResult("approval_required", paused=mock.Mock(approval_id=each.approval_id, lookups=None)) for each in requests]
        results.append(PlanResult("succeeded", answer="fine"))
        before = len(keys)
        with mock.patch.object(gateway_module, "ask_on_screen", lambda *args, **more: results.pop(0)), \
                mock.patch.object(gateway_module, "read_answer", lambda ask: (keys.pop(0), "")), mock.patch("sys.stdout"):
            self.gateway._run_planner(None)
        return before - len(keys)

    def test_what_can_be_undone_and_what_may_stand(self):
        for tool, args, back in (("calendar.cancel", {"what": "dentist"}, True), ("goals.add", {"title": "Read"}, True), ("memory.forget", {"what": "blood group"}, False), ("shell.run", {"command": "ls"}, False),
                                 ("nepal.abroad", {"city": "Paris"}, False)):
            asked = self.request(tool, **args).approval_id
            self.assertEqual((undoable(self.app, asked), may_stand(self.app, asked)), (back, back), tool)
        self.assertFalse(undoable(self.app, "none") or may_stand(self.app, "none"))

    def test_one_key_runs_it_also_when_there_is_no_way_back(self):
        self.ask("y", self.request("calendar.cancel", what="dentist"))
        self.assertEqual(self.app.calendar.list_events(), [])
        self.ask("y", self.request("memory.forget", what="blood group"))
        self.assertEqual(len(self.app.memory.list()), 0)

    def test_q_w_and_e(self):
        with mock.patch.object(Gateway, "handle_line") as line:
            self.ask("w", self.request("calendar.cancel", what="dentist"))
            self.ask("e", self.request("calendar.cancel", what="dentist"))
        line.assert_not_called()
        self.assertEqual((len(self.app.calendar.list_events()), self.app.approvals.list("pending")), (1, []))
        self.ask("q", self.request("calendar.cancel", what="dentist"))
        self.assertEqual(self.app.calendar.list_events(), [])

    def test_no_and_another_sentence_decline(self):
        for typed in ("n", "\n", "", "\x1b", "ok maybe later then what\n"):
            with mock.patch.object(Gateway, "handle_line") as line:
                self.ask([typed], self.request("calendar.cancel", what="dentist"))
            self.assertEqual(line.call_count, int(len(typed) > 1), repr(typed))
            self.assertEqual((len(self.app.calendar.list_events()), self.app.approvals.list("pending")), (1, []))

    def test_a_holds_for_this_tool_and_this_conversation(self):
        self.assertEqual(self.ask("a", self.request("goals.add", title="Read"), self.request("goals.add", title="Run")), 1)
        self.assertEqual(len(self.app.goals.list()), 2)
        self.assertEqual(self.ask("n", self.request("calendar.cancel", what="dentist")), 1)
        self.gateway._start_over()
        self.assertEqual(self.ask("n", self.request("goals.add", title="Swim")), 1)

    def test_a_is_no_answer_where_it_is_not_offered(self):
        with mock.patch.object(Gateway, "handle_line"):
            self.ask(["a"], self.request("memory.forget", what="blood group"))
        self.assertEqual((len(self.app.memory.list()), self.gateway._standing), (1, set()))

    def test_new_words_from_here_are_asked_about(self):
        asked = self.request("goals.add", title="Read")
        record = {**self.app.approvals.get(asked.approval_id), "preview": {"not typed by you": "kathmandu"}}
        self.gateway._standing.add("goals.add")
        self.assertFalse(self.gateway._stands(record))
        self.gateway._words.add("kathmandu")
        self.assertTrue(self.gateway._stands(record))
        self.gateway._stood = gateway_module.STANDING_RUNS
        self.assertFalse(self.gateway._stands(record))

    def test_the_card_says_when_there_is_no_way_back(self):
        for tool, args, said in (("memory.forget", {"what": "blood group"}, True), ("calendar.cancel", {"what": "dentist"}, False)):
            asked = self.request(tool, **args)
            record = self.app.approvals.get(asked.approval_id)
            card = "\n".join(self.gateway._card({**record, "approval_id": asked.approval_id, "risk": asked.policy["risks"] if "risks" in asked.policy else asked.policy.get("risk", [])}))
            self.assertEqual("cannot be undone" in card, said, card)
