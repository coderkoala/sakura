"""Gateway remember this, search-only remembered answers, and ?continue."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import make_app, make_config

from sakura.config import config_from_dict
from sakura.egress import FakeModel
from sakura.gateway import Gateway
from sakura.namespace import remember_this, route_argv, route_text


class RememberTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.work)

    def app(self, replies):
        model = FakeModel(list(replies))
        model.__enter__()
        self.addCleanup(model.__exit__)
        app = make_app(self.tmp, config=config_from_dict(make_config(model.url).to_dict()))
        self.addCleanup(app.close)
        return app, model

    def gateway(self, app):
        output = []
        gateway = Gateway(app, input_fn=lambda prompt: "", output_fn=output.append, interactive=False)
        return gateway, output

    def test_routes(self):
        self.assertEqual(remember_this(["remember", "this"]), (True, None))
        self.assertEqual(remember_this(["remember", "this", "as", '"staging rotation"']), (True, "staging rotation"))
        self.assertEqual(remember_this(["remember", "that", "x"]), (False, None))
        self.assertEqual((route_argv(["?", "remember", "this"]).kind, route_argv(["?", "remember", "this"]).text), ("remember_last", ""))
        self.assertEqual(route_argv(["?", "remember", "this", "as", "deploy"]).text, "deploy")
        self.assertEqual(route_argv(["?continue", "next", "question"]).text, "next question")
        self.assertEqual(route_argv(["?", "continue"]).kind, "continue")
        self.assertEqual(route_text("?continue why?").text, "why?")

    def test_remember_this_saves_previous_answer_as_search_only_note(self):
        answer = (
            "To rotate the staging database:\n"
            "1. Open the vault page.\n"
            "2. Run `vault rotate staging`.\n"
            "3. Confirm the new credential works.\n"
        )
        app, _model = self.app([{"content": answer}])
        gateway, output = self.gateway(app)
        gateway.handle_line("how do I rotate the staging database?")
        gateway.handle_line('remember this as "staging rotation"')
        text = "\n".join(output)
        self.assertIn("Saved answer as note", text)
        notes = app.memory.list()
        self.assertEqual(len(notes), 1)
        note = notes[0]
        self.assertEqual((note["source"], note["scope"]), ("remember", "user"))
        self.assertTrue(note["content"].startswith("staging rotation\n\n"))
        self.assertIn("Run `vault rotate staging`", note["content"])

        # A fresh app with the same local store does not put the remembered answer in the fixed system prompt,
        # but retrieval finds the relevant line when the question matches.
        model2 = FakeModel([{"content": "Use `vault rotate staging`."}])
        model2.__enter__()
        self.addCleanup(model2.__exit__)
        app2 = make_app(self.tmp, config=config_from_dict(make_config(model2.url).to_dict()))
        self.addCleanup(app2.close)
        app2.planner.ask("hello", stream=False)
        system = model2.requests[0]["messages"][0]["content"]
        self.assertNotIn("Run `vault rotate staging`", system)
        asked = app2.planner.ask("how do I rotate the staging database?", stream=False)
        self.assertEqual(asked.status, "succeeded")
        user = model2.requests[1]["messages"][-1]["content"]
        self.assertIn("local_knowledge", user)
        self.assertIn("vault rotate staging", user)
        self.assertIn("staging rotation", user)
        self.assertTrue(any(source["kind"] == "note" for source in asked.local_sources))

    def test_remember_this_without_an_answer_says_so(self):
        app, _model = self.app([{"content": "ok"}])
        gateway, output = self.gateway(app)
        gateway.handle_line("remember this")
        self.assertIn("There is no answer to remember yet", "\n".join(output))
        self.assertEqual(app.memory.list(), [])

    def test_question_mark_route_remember_this_works_in_gateway(self):
        app, _model = self.app([{"content": "Use the blue button."}])
        gateway, output = self.gateway(app)
        gateway.handle_line("how do I continue?")
        gateway.handle_line("? remember this")
        self.assertIn("Saved answer as note", "\n".join(output))
        self.assertEqual(app.memory.list()[0]["content"], "Use the blue button.")

    def test_continue_loads_latest_saved_conversation_and_asks_in_it(self):
        app, model = self.app([{"content": "The next step is Friday."}])
        cid = "conv_saved"
        app.conversations.append(cid, "user", "When is the deploy?", created_at="2026-12-24T10:00:00+00:00")
        app.conversations.append(cid, "assistant", "The deploy is Thursday.", created_at="2026-12-24T10:00:01+00:00")
        gateway, output = self.gateway(app)
        gateway.handle_line("?continue")
        text = "\n".join(output)
        self.assertIn("Back in the conversation", text)
        self.assertIn("When is the deploy?", text)
        self.assertEqual(gateway.conversation_id, cid)
        output.clear()
        gateway.handle_line("?continue and tomorrow?")
        self.assertIn("The next step is Friday.", "\n".join(output))
        request = model.requests[-1]["messages"]
        rendered = str(request)
        self.assertIn("When is the deploy?", rendered)
        self.assertIn("The deploy is Thursday.", rendered)
        self.assertIn("and tomorrow?", rendered)
        # New turns stay in the live session, not auto-written to the saved record.
        self.assertEqual(len(app.conversations.get_messages(cid)), 2)

    def test_continue_without_a_saved_conversation_is_clear(self):
        app, _model = self.app([{"content": "ok"}])
        gateway, output = self.gateway(app)
        gateway.handle_line("?continue next?")
        self.assertIn("There is no earlier conversation", "\n".join(output))
        self.assertEqual(app.conversations.list_conversations(), [])


if __name__ == "__main__":
    unittest.main()
