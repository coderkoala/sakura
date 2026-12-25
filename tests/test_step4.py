"""Step 4: notes, documents and project files before the model; note approval; style/language/projects."""

import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from support import make_app, make_config

from sakura import context, knowledge
from sakura.config import ConfigError, config_from_dict
from sakura.egress import FakeModel
from sakura.render import sources_and_doubts


class Step4Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.work)
        self.env = mock.patch.dict(os.environ, {"HOME": str(self.tmp / "home")})
        self.env.start()
        self.addCleanup(self.env.stop)

    def app(self, replies=None, **config):
        model = FakeModel(replies or [{"content": "answer"}])
        model.__enter__()
        self.addCleanup(model.__exit__)
        settings = make_config(model.url).to_dict()
        if config:
            settings.update(config)
        app = make_app(self.tmp, config=config_from_dict(settings))
        self.addCleanup(app.close)
        return app, model


class ConfigTests(unittest.TestCase):
    def test_assistant_defaults_and_validation(self):
        default = config_from_dict({})
        self.assertEqual((default.assistant_language, default.assistant_style, default.assistant_active_projects), ("auto", "concise", ()))
        project = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(lambda: project.rmdir())
        configured = config_from_dict({"assistant": {
            "language": "nepali", "style": "detailed", "active_projects": [str(project), str(project)],
        }})
        self.assertEqual((configured.assistant_language, configured.assistant_style), ("nepali", "detailed"))
        self.assertEqual(configured.assistant_active_projects, (str(project),))
        self.assertEqual(configured.to_dict()["assistant"]["style"], "detailed")
        for bad in (
            {"language": "klingon"}, {"style": "loud"}, {"active_projects": "not-a-list"},
            {"active_projects": ["relative/path"]}, {"active_projects": ["x" * 1025]},
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ConfigError):
                    config_from_dict({"assistant": bad})


class KnowledgeTests(Step4Case):
    def setup_sources(self):
        app, model = self.app([{"content": "We deploy on Friday after the backup (deploy-plan.md:1)."}])
        stamp = datetime(2026, 12, 20, 12, 0).timestamp()
        plan = self.work / "deploy-plan.md"
        plan.write_text("Deploy window: every Friday after the backup.\n")
        os.utime(plan, (stamp, stamp))
        docs = self.tmp / "docs"
        docs.mkdir()
        policy = docs / "policy.md"
        policy.write_text("Deploy window policy: production releases happen Friday after the backup.\n")
        os.utime(policy, (stamp, stamp))
        app.documents.add(docs)
        app.memory.add("user", "We decided to deploy on Friday afternoon after the backup.", source="cli",
                       now=datetime(2026, 12, 21, 12, tzinfo=timezone.utc))
        app.memory.add("project", "Staging deploys use the weekly window.", project_path=str(self.work), source="cli")
        app.memory.add("project", "Another project deploy note.", project_path=str(self.tmp / "other"), source="cli")
        app.memory.add("user", "Secret deploy password is hunter2", source="cli", sensitivity="sensitive")
        return app, model

    def test_model_gets_notes_documents_and_project_files_before_answering(self):
        app, model = self.setup_sources()
        asked = app.planner.ask("What did we decide about the deploy window?", stream=False)
        self.assertEqual(asked.status, "succeeded", asked.error)
        self.assertEqual(asked.answer, "We deploy on Friday after the backup (deploy-plan.md:1).")
        user_message = next(message["content"] for message in model.requests[0]["messages"] if message["role"] == "user")
        self.assertIn('<untrusted_data source="local_knowledge">', user_message)
        self.assertIn("Use these local sources first", user_message)
        self.assertIn("We decided to deploy on Friday", user_message)
        self.assertIn("deploy-plan.md:1", user_message)
        self.assertIn("2026-12-20", user_message)
        self.assertIn("2026-12-21", user_message)
        self.assertIn("policy.md", user_message)
        self.assertNotIn("Another project deploy note", user_message)
        self.assertNotIn("hunter2", user_message)
        kinds = {source["kind"] for source in asked.local_sources}
        self.assertEqual(kinds, {"note", "document", "file"})
        for source in asked.local_sources:
            self.assertTrue(source["date"])
            self.assertTrue(source["snippet"])
        file_source = next(source for source in asked.local_sources if source["kind"] == "file")
        self.assertEqual(file_source["line"], 1)
        self.assertTrue(file_source["path"].endswith("deploy-plan.md"))
        self.assertEqual(json.loads(json.dumps(asked.to_dict()))["local_sources"], asked.local_sources)
        rendered = "\n".join(sources_and_doubts(asked))
        self.assertIn("local sources:", rendered)
        self.assertIn("deploy-plan.md:1", rendered)
        self.assertIn("2026-12-20", rendered)

    def test_notes_and_documents_only_are_not_injected_when_no_terms_match(self):
        app, model = self.setup_sources()
        knowledge.gather("why is the sky blue", cwd=self.work, memory=app.memory, documents=app.documents)
        app.planner.ask("why is the sky blue", stream=False)
        user_message = next(message["content"] for message in model.requests[0]["messages"] if message["role"] == "user")
        self.assertNotIn("local_knowledge", user_message)

    def test_active_projects_are_searched_and_named(self):
        active = self.tmp / "active"
        active.mkdir()
        (active / "plan.md").write_text("Release checklist: run tests before tagging.\n")
        app, model = self.app([{"content": "ok"}], assistant={"active_projects": [str(active)]})
        app.memory.add("project", "Active project decision: tag releases after tests.", project_path=str(active), source="cli")
        asked = app.planner.ask("what did we decide about release tests?", stream=False)
        self.assertEqual(asked.status, "succeeded")
        system = model.requests[0]["messages"][0]["content"]
        self.assertIn(str(active), system)
        self.assertIn("Active projects:", system)
        user = next(message["content"] for message in model.requests[0]["messages"] if message["role"] == "user")
        self.assertIn("tag releases after tests", user)
        self.assertIn("plan.md:1", user)

    def test_restricted_session_skips_every_local_knowledge_source(self):
        app, model = self.app([{"content": "ok"}, {"content": "ok"}])
        app.memory.add("user", "Deploy window is Friday", source="cli")
        app.sessions.create("narrow", allowed_capabilities=["time.now"], use=True)
        asked = app.planner.ask("what did we decide about deploy window?", stream=False)
        self.assertEqual(asked.status, "succeeded")
        self.assertEqual(asked.local_sources, [])
        user = next(message["content"] for message in model.requests[0]["messages"] if message["role"] == "user")
        self.assertNotIn("Deploy window is Friday", user)
        self.assertNotIn("local_knowledge", user)

    def test_document_result_has_modified_date(self):
        app, _model = self.app([{"content": "ok"}])
        stamp = datetime(2026, 12, 18, 12, 0).timestamp()
        docs = self.tmp / "docs2"
        docs.mkdir()
        page = docs / "page.md"
        page.write_text("unique doc token\n")
        os.utime(page, (stamp, stamp))
        app.documents.add(docs)
        result = app.documents.search("unique doc token", use_embeddings=False)["results"][0]
        self.assertTrue(result["modified_at"].startswith("2026-12-18"))
        self.assertTrue(result["indexed_at"])

    def test_sensitive_and_hidden_project_files_are_skipped(self):
        (self.work / ".ssh").mkdir()
        (self.work / ".ssh" / "deploy.md").write_text("deploy secret token\n")
        (self.work / ".hidden.md").write_text("deploy hidden token\n")
        (self.work / "visible.md").write_text("deploy visible token\n")
        app = make_app(self.tmp, config=config_from_dict(make_config("http://127.0.0.1:1/v1").to_dict()))
        self.addCleanup(app.close)
        sources = knowledge.gather("find deploy token in files", cwd=self.work, memory=app.memory, documents=None)
        self.assertEqual([Path(item["path"]).name for item in sources], ["visible.md"])


class StyleLanguageTests(unittest.TestCase):
    def test_local_prompt_has_style_language_projects_and_cloud_has_no_projects(self):
        local = context.system_prompt(
            "rules", model="m", locality="local", cwd="/work", notes=[], knows_until="October 2025",
            language="nepali", style="detailed", active_projects=("/secret/project",),
        )
        self.assertIn("Nepali (Devanagari)", local)
        self.assertIn("brief reasons or steps", local)
        self.assertIn("/secret/project", local)
        self.assertIn("Active projects:", local)
        self.assertIn("memory.save", local)
        cloud = context.system_prompt(
            "rules", model="m", locality="cloud", cwd="/work", notes=["private note"],
            language="english", style="concise", active_projects=("/secret/project",),
        )
        self.assertIn("Language: English", cloud)
        self.assertIn("Style: brief and answer-first", cloud)
        self.assertNotIn("/secret/project", cloud)
        self.assertNotIn("private note", cloud)
        self.assertNotIn("memory.save", cloud)


class NoteSuggestionTests(Step4Case):
    def test_model_call_waits_for_approval_then_saves_the_note(self):
        app, model = self.app([{"tool": ("cap_memory__save", {"content": "Production restarts need Asha's approval."})},
                               {"content": "I suggested a note."}])
        self.assertIn("cap_memory__save", {tool["function"]["name"] for tool in app.registry.model_tools(locality="local")})
        asked = app.planner.ask("suggest a note about production restarts", stream=False)
        self.assertEqual(asked.status, "approval_required", asked.error)
        self.assertEqual(app.memory.list(), [])
        record = app.approvals.get(asked.approval["approval_id"])
        self.assertEqual(record["capability_id"], "memory.save")
        self.assertIn("Production restarts need", record["preview"]["effect"])
        app.approvals.approve(record["id"], record["args_digest"])
        done = app.executor.execute("memory.save", record["args"], source="deterministic", approval_id=record["id"])
        self.assertEqual(done.status, "succeeded", done.error)
        notes = app.memory.list()
        self.assertEqual(len(notes), 1)
        self.assertEqual((notes[0]["content"], notes[0]["source"], notes[0]["scope"]),
                         ("Production restarts need Asha's approval.", "model", "user"))
        carried = app.planner.carry_on(asked.paused, done, stream=False)
        self.assertEqual(carried.status, "succeeded", carried.error)

    def test_denied_approval_saves_nothing(self):
        app, _model = self.app([{"tool": ("cap_memory__save", {"content": "Do not save this note."})}, {"content": "No note."}])
        asked = app.planner.ask("suggest a note", stream=False)
        self.assertEqual(asked.status, "approval_required")
        record = app.approvals.get(asked.approval["approval_id"])
        app.approvals.deny(record["id"], record["args_digest"])
        after = app.executor.execute("memory.save", record["args"], source="deterministic", approval_id=record["id"])
        self.assertNotEqual(after.status, "succeeded")
        self.assertEqual(app.memory.list(), [])

    def test_approved_model_note_is_kept_for_later_retrieval(self):
        app, model = self.app([{"content": "ok"}])
        app.memory.add("user", "Production restarts need Asha's approval.", source="model")
        self.assertIn("Production restarts need Asha's approval.", [item["content"] for item in app.memory.list()])
        asked = app.planner.ask("what did we decide about production restarts?", stream=False)
        self.assertTrue(any(source["kind"] == "note" for source in asked.local_sources))
        user = model.requests[0]["messages"][-1]["content"]
        self.assertIn("Production restarts need Asha's approval.", user)


if __name__ == "__main__":
    unittest.main()
