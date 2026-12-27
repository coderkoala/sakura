import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from support import make_app

from sakura.contacts import city_today
from sakura.gateway import Gateway
from sakura.gateway_render import one_yes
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

    def request(self, tool, **args):
        asked = self.app.executor.execute(tool, args, actor="model", source="model")
        self.assertEqual(asked.status, "approval_required", asked.error)
        return asked

    def test_only_what_can_be_undone(self):
        self.assertTrue(one_yes(self.app, self.request("calendar.cancel", what="dentist").approval_id))
        self.assertTrue(one_yes(self.app, self.request("goals.add", title="Read").approval_id))
        self.assertFalse(one_yes(self.app, self.request("memory.forget", what="blood group").approval_id))
        self.assertFalse(one_yes(self.app, self.request("shell.run", command="ls").approval_id))
        self.assertFalse(one_yes(self.app, "none"))

    def gateway(self, typed, asked):
        out = []
        gateway = Gateway(self.app, input_fn=lambda prompt: typed, output_fn=out.append, interactive=True)
        gateway.screen, gateway.emit_block = True, lambda lines: out.extend(lines) or True
        paused = mock.Mock(approval_id=asked.approval_id, lookups=None)
        results = [PlanResult("approval_required", paused=paused), PlanResult("succeeded", answer="fine")]
        with mock.patch("sakura.gateway.ask_on_screen", lambda *args, **more: results.pop(0)):
            gateway._run_planner(None)
        return "\n".join(map(str, out)), len(results)

    def test_the_card_comes_at_once_and_one_y_runs_it(self):
        said, left = self.gateway("y", self.request("calendar.cancel", what="dentist"))
        self.assertIn("Take 'Dentist'", said.replace("\n", " "))
        self.assertEqual((self.app.calendar.list_events(), left), ([], 0))

    def test_no_and_another_question_decline(self):
        for typed in ("n", "", "ok maybe later then what"):
            with mock.patch.object(Gateway, "handle_line") as line:
                self.gateway(typed, self.request("calendar.cancel", what="dentist"))
            self.assertEqual(line.call_count, int(len(typed) > 1), typed)
            self.assertEqual(len(self.app.calendar.list_events()), 1)
            self.assertEqual(self.app.approvals.list("pending"), [])

    def test_two_for_the_rest(self):
        asked = self.request("memory.forget", what="blood group")
        said, left = self.gateway("y", asked)
        self.assertEqual((len(self.app.memory.list()), left), (1, 1))
        self.assertEqual(self.app.approvals.get(asked.approval_id)["status"], "pending")
