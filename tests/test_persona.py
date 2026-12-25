"""Personas: local skill/persona access, selection, prompt injection and privacy boundaries."""

import os
import tempfile
import unittest
from pathlib import Path

from support import make_app, make_config

from sakura import context, personas
from sakura.config import ConfigError, config_from_dict
from sakura.egress import FakeModel
from sakura.gateway import Gateway
from sakura.instant import answer_now
from sakura.namespace import route_argv


class PersonaCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.persona_dir = self.tmp / "personas"
        self.persona_dir.mkdir()
        analyst = self.persona_dir / "data-analyst"
        analyst.mkdir()
        (analyst / "SKILL.md").write_text(
            """---
name: data-analyst
description: CSV and spreadsheet analysis
---

You are a data analyst. Inspect the schema and a sample before analysing.

## Checklist

State null counts and duplicates before conclusions.

## Curated sources (live, cited)
You are online. Use `curated_search data-analyst "<query>"`.

## Specialist model
Pull a specialist with `consult coder "<question>"`.
""",
            encoding="utf-8",
        )
        (self.persona_dir / "author.md").write_text(
            """---
name: author
description: Creative prose writing
---

You are a careful author. Write vivid prose and continue from the user's text.
""",
            encoding="utf-8",
        )
        self.env = self._env()
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.work)

    def _env(self, extra=None):
        values = {"HOME": str(self.home), "SAKURA_PERSONAS_DIR": str(self.persona_dir)}
        values.update(extra or {})
        return self._patch_env(values)

    def _patch_env(self, values):
        from unittest import mock

        return mock.patch.dict(os.environ, values)

    def app(self, replies=None, *, assistant=None):
        model = FakeModel(replies or [{"content": "answer"}])
        model.__enter__()
        self.addCleanup(model.__exit__)
        settings = make_config(model.url).to_dict()
        if assistant:
            settings["assistant"] = assistant
        app = make_app(self.tmp, config=config_from_dict(settings))
        self.addCleanup(app.close)
        return app, model


class DiscoveryTests(PersonaCase):
    def test_list_show_and_clean_instructions(self):
        store = personas.PersonaStore()
        self.assertEqual([persona.name for persona in store.list()], ["author", "data-analyst"])
        analyst = store.get("Data-Analyst")
        self.assertEqual(analyst.description, "CSV and spreadsheet analysis")
        self.assertIn("You are a data analyst", analyst.instructions)
        self.assertIn("State null counts", analyst.instructions)
        self.assertNotIn("curated_search", analyst.instructions)
        self.assertNotIn("consult", analyst.instructions)
        with self.assertRaises(personas.PersonaError) as caught:
            store.get("data-analist")
        self.assertIn("data-analyst", str(caught.exception))

        app, _model = self.app()
        listed = answer_now(app, "what personas do you have")
        self.assertIsNotNone(listed)
        self.assertEqual(listed.capability_id, "persona.list")
        self.assertIn("data-analyst: CSV and spreadsheet analysis", listed.answer)
        self.assertIn("author: Creative prose writing", listed.answer)
        shown = answer_now(app, "show the data-analyst persona")
        self.assertIsNotNone(shown)
        self.assertEqual(shown.capability_id, "persona.show")
        self.assertIn("Persona: data-analyst", shown.answer)
        self.assertIn("You are a data analyst", shown.answer)
        self.assertNotIn("curated_search", shown.answer)
        self.assertNotIn("consult", shown.answer)
        self.assertTrue(shown.result.verification["passed"])

    def test_routes_and_sensitive_persona_files_are_skipped(self):
        self.assertEqual(route_argv(["?persona", "use", "author"]).kind, "persona")
        self.assertEqual(route_argv(["?persona", "use", "author"]).text, "use author")
        secret_dir = self.home / ".ssh"
        secret_dir.mkdir()
        secret = secret_dir / "SKILL.md"
        secret.write_text("---\nname: secret\ndescription: private\n---\nsecret body\n", encoding="utf-8")
        (self.persona_dir / "secret-link").symlink_to(secret_dir)
        names = [persona.name for persona in personas.PersonaStore().list()]
        self.assertEqual(names, ["author", "data-analyst"])
        self.assertNotIn("secret", names)

    def test_command_lines_list_use_show_active_off_reset(self):
        app, _model = self.app(assistant={"persona": "author"})
        lines, ok = personas.command_lines(app, "")
        self.assertTrue(ok)
        self.assertIn("active: author", "\n".join(lines))
        self.assertIn("* author", "\n".join(lines))
        lines, ok = personas.command_lines(app, "use data-analyst")
        self.assertTrue(ok)
        self.assertIn("Active persona: data-analyst", "\n".join(lines))
        self.assertEqual(personas.selected_name(app.db, app.config), "data-analyst")
        lines, ok = personas.command_lines(app, "active")
        self.assertTrue(ok)
        self.assertIn("Active persona: data-analyst", "\n".join(lines))
        lines, ok = personas.command_lines(app, "show author")
        self.assertTrue(ok)
        self.assertIn("You are a careful author", "\n".join(lines))
        lines, ok = personas.command_lines(app, "use missing")
        self.assertFalse(ok)
        self.assertIn("no persona named", "\n".join(lines))
        self.assertEqual(personas.selected_name(app.db, app.config), "data-analyst")
        lines, ok = personas.command_lines(app, "off")
        self.assertTrue(ok)
        self.assertEqual(personas.selected_name(app.db, app.config), "")
        self.assertEqual(personas.active_persona(app.db, app.config), None)
        lines, ok = personas.command_lines(app, "reset")
        self.assertTrue(ok)
        self.assertEqual(personas.selected_name(app.db, app.config), "author")


class PromptTests(PersonaCase):
    def test_selected_persona_is_added_only_to_local_prompt(self):
        app, model = self.app([{"content": "ok"}, {"content": "ok"}])
        lines, ok = personas.command_lines(app, "use data-analyst")
        self.assertTrue(ok, lines)
        first = app.planner.ask("hello", stream=False)
        self.assertEqual(first.status, "succeeded", first.error)
        system = model.requests[0]["messages"][0]["content"]
        self.assertIn("Active persona: data-analyst — CSV and spreadsheet analysis", system)
        self.assertIn("You are a data analyst", system)
        self.assertIn("State null counts", system)
        self.assertNotIn("curated_search", system)
        self.assertNotIn("consult", system)
        self.assertIn("never overrides Sakura's rules", system)
        self.assertIn("You are Sakura", system)
        lines, ok = personas.command_lines(app, "off")
        self.assertTrue(ok)
        second = app.planner.ask("hello again", stream=False)
        self.assertEqual(second.status, "succeeded", second.error)
        system2 = model.requests[1]["messages"][0]["content"]
        self.assertNotIn("Active persona:", system2)
        self.assertNotIn("You are a data analyst", system2)

    def test_config_default_persona_and_one_off_override(self):
        self.assertEqual(config_from_dict({}).assistant_persona, "")
        configured = config_from_dict({"assistant": {"persona": "data-analyst"}})
        self.assertEqual(configured.assistant_persona, "data-analyst")
        self.assertEqual(configured.to_dict()["assistant"]["persona"], "data-analyst")
        for bad in ("bad name!", "x" * 65, 3, "a/b"):
            with self.subTest(bad=bad):
                with self.assertRaises(ConfigError):
                    config_from_dict({"assistant": {"persona": bad}})
        app, model = self.app([{"content": "a"}, {"content": "b"}, {"content": "c"}], assistant={"persona": "author"})
        asked = app.planner.ask("write a line", stream=False)
        self.assertEqual(asked.status, "succeeded", asked.error)
        self.assertIn("You are a careful author", model.requests[0]["messages"][0]["content"])
        override = app.planner.ask("analyse data", stream=False, persona="data-analyst")
        self.assertEqual(override.status, "succeeded", override.error)
        system = model.requests[1]["messages"][0]["content"]
        self.assertIn("You are a data analyst", system)
        self.assertNotIn("You are a careful author", system)
        off = app.planner.ask("plain", stream=False, persona="off")
        self.assertEqual(off.status, "succeeded", off.error)
        self.assertNotIn("Active persona:", model.requests[2]["messages"][0]["content"])

    def test_unknown_one_off_persona_is_rejected_before_model_call(self):
        app, model = self.app()
        asked = app.planner.ask("hello", stream=False, persona="does-not-exist")
        self.assertEqual(asked.status, "invalid_request")
        self.assertIn("no persona named", asked.error)
        self.assertEqual(model.requests, [])

    def test_cloud_prompt_never_includes_persona(self):
        persona = personas.PersonaStore().get("data-analyst").as_prompt()
        cloud = context.system_prompt(
            "rules",
            model="cloud-model",
            locality="cloud",
            cwd="/work",
            persona=persona,
        )
        self.assertNotIn("Active persona", cloud)
        self.assertNotIn("You are a data analyst", cloud)
        self.assertNotIn("State null counts", cloud)

    def test_gateway_persona_command_changes_later_prompts(self):
        app, model = self.app([{"content": "ok"}])
        output = []
        gateway = Gateway(app, input_fn=lambda prompt: "", output_fn=output.append, interactive=False)
        gateway.handle_line("?persona use author")
        self.assertIn("Active persona: author", "\n".join(output))
        asked = app.planner.ask("hello", stream=False)
        self.assertEqual(asked.status, "succeeded", asked.error)
        self.assertIn("You are a careful author", model.requests[0]["messages"][0]["content"])

    def test_cli_ask_has_persona_option(self):
        from sakura.cli import build_parser

        args = build_parser().parse_args(["ask", "--persona", "data-analyst", "hello"])
        self.assertEqual(args.persona, "data-analyst")


if __name__ == "__main__":
    unittest.main()
