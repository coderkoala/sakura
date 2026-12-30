"""The loop around the model: when it goes on, when it stops, and what it does with a call or a reply that went wrong."""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from support import make_app, write_executable
from test_conversation import Model, answer, tool
from test_streaming import stream_config, text_events

from sakura import context, reasoning
from sakura.planner import MORE_ROUNDS


def call(capability_id, **args):
    return tool("cap_" + capability_id.replace(".", "__"), args)


class LoopCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.tmp)  # a model may only name files in the folder that the user is in

    def start(self, *replies):
        """An app whose model says these things one after the other, the last of them for good. A number is a pause before the next."""
        replies = list(replies)

        def reply(body, number):
            said = replies[min(number, len(replies)) - 1]
            if isinstance(said, tuple) and isinstance(said[0], float):
                time.sleep(said[0])
                said = said[1]
            return said

        self.model = Model(reply)
        self.addCleanup(self.model.close)
        app = make_app(self.tmp, config=stream_config(self.model.base_url))
        self.addCleanup(app.close)
        return app

    def folder(self):
        return Path(tempfile.mkdtemp(dir=self.tmp)).name

    def folders(self, count):
        return [call("files.search", root=self.folder()) for _ in range(count)]

    def ask(self, app, text="look around", **options):
        return app.planner.ask(text, stream=False, **options)

    def approve(self, app, asked):
        """The user says yes: what came of it, and how the model went on."""
        self.assertEqual(asked.status, "approval_required", asked.error)
        record = app.approvals.get(asked.approval["approval_id"])
        app.approvals.approve(record["id"], record["args_digest"])
        outcome = app.executor.execute(record["capability_id"], record["args"], source="deterministic", approval_id=record["id"])
        return outcome, app.planner.carry_on(asked.paused, outcome, stream=False)

    def told(self, number=-1):
        """What the model was given after its newest call, in this request."""
        return self.model.requests[number]["messages"][-1]["content"]


class LoopTests(LoopCase):
    # ---- going on, and stopping ---------------------------------------------

    def test_it_goes_on_as_long_as_it_gets_further(self):
        app = self.start(*self.folders(7), answer("I looked in all seven."))
        done = self.ask(app)
        self.assertEqual((done.status, done.answer, len(done.steps)), ("succeeded", "I looked in all seven.", 7))

    def test_going_round_in_circles_is_stopped(self):
        app = self.start(call("time.now"))
        done = self.ask(app)
        self.assertEqual((done.status, len(self.model.requests)), ("max_steps_exceeded", app.config.planner_max_steps + 1))

    def test_failures_do_not_buy_more_rounds(self):
        app = self.start(*[call("files.search", root=f"gone{number}") for number in range(20)])
        self.assertEqual((self.ask(app).status, len(self.model.requests)), ("max_steps_exceeded", app.config.planner_max_steps))

    def test_there_is_an_end_to_progress_too(self):
        app = self.start(*self.folders(30))
        self.assertEqual((self.ask(app).status, len(self.model.requests)), ("max_steps_exceeded", app.config.planner_max_steps + MORE_ROUNDS))

    def test_the_last_round_can_only_answer(self):
        app = self.start(*self.folders(30))
        done = self.ask(app)
        self.assertEqual([request.get("tool_choice") for request in self.model.requests], [None] * (len(self.model.requests) - 1) + ["none"])
        self.assertTrue(self.told().endswith(context.LAST_RESULT))
        self.assertNotIn(context.LAST_RESULT, self.told(-2))
        self.assertTrue(self.model.requests[-1]["tools"], "without them the server would have to read the whole prompt again")
        self.assertEqual(len(done.steps), len(self.model.requests) - 1, "what the model asks for in the last round is not run")

    def test_when_the_time_is_nearly_over_it_answers(self):
        first, second, *_ = self.folders(3)
        # The first round leaves time for more, the second does not, also when a busy computer adds most of a second to each.
        app = self.start((0.6, first), (1.8, second), answer("Two folders, both empty."))
        done = self.ask(app, timeout_s=4.5)
        self.assertEqual((done.status, done.answer), ("succeeded", "Two folders, both empty."))
        self.assertEqual([request.get("tool_choice") for request in self.model.requests], [None, None, "none"])

    def test_a_call_written_as_text_is_not_an_answer(self):
        """With no tools to call, the model may write the call down instead. The real one does."""
        markup = "<tool_call>\n<function=cap_time__now>\n</function>\n</tool_call>"
        for streamed in (True, False):
            for text, wanted in ((f"Eleven folders. {markup}", "Eleven folders."), (markup, "They are empty.")):
                folders = [call("files.search", root=self.folder()) for _ in range(11)]
                said = []
                events = lambda text: text_events([text[start:start + 5] for start in range(0, len(text), 5)]) if streamed else answer(text)  # noqa: E731
                app = self.start(*folders, events(text), events("They are empty."))
                done = app.planner.ask("look around", stream=streamed, on_text=said.append)
                self.assertEqual((done.status, done.answer), ("succeeded", wanted))
                if streamed:
                    self.assertEqual("".join(said).strip(), wanted)
        app = self.start(answer(f"Qwen writes {markup}, and so on."))  # with tools at hand, it is only something to explain
        self.assertIn("and so on", self.ask(app, "how does Qwen write a call?").answer)

    def test_the_last_shell_command_is_shown_to_the_local_model_without_its_output(self):
        with mock.patch.dict(os.environ, {"SAKURA_LAST_COMMAND": "make test", "SAKURA_LAST_STATUS": "2"}):
            app = self.start(answer("Something failed."))
            done = self.ask(app, "why did that fail?")
        self.assertEqual(done.status, "succeeded", done.error)
        user = self.model.requests[0]["messages"][1]["content"]
        self.assertIn("From Sakura's shell, not the user", user)
        self.assertIn("the last shell command was 'make test' and exited with code 2", user)
        self.assertIn("Its output was not shared", user)

    # ---- a call that failed ---------------------------------------------------

    def test_what_was_declined_is_not_proposed_for_something_else(self):
        note = {"content": "The wifi password is on the fridge."}
        app = self.start(call("memory.save", **note), answer("Why did the tent cross the road?"), call("memory.save", **note))
        waiting = app.executor.execute("memory.save", note, actor="model", source="model")
        app.approvals.deny(waiting.approval_id, app.approvals.get(waiting.approval_id)["args_digest"])
        done = self.ask(app, "Tell me a joke.")
        self.assertEqual((done.status, done.answer), ("succeeded", "Why did the tent cross the road?"), done.error)
        self.assertIn("the user declined exactly this", self.told())
        self.assertEqual(self.ask(app, "Save the wifi note after all.").status, "approval_required")

    def test_the_weather_does_not_swallow_the_rest(self):
        """"That feed is off" was the whole answer to a request with three more things in it."""
        from sakura.planner import more_than_that

        for text in ("I'm leaving on Friday, remind me to pack, make a packing list with a jacket, and tell me the weather there", "What's the weather in Pokhara and remind me to pack an umbrella", "How is the weather and what is on my shopping list"):
            self.assertTrue(more_than_that(text), text)
        for text in ("How is the weather in Pokhara and will it rain on Friday", "Who is the prime minister of Nepal and how old is he", "What is the weather today, and do I need an umbrella?", "Remind me to call Hari and to tell Asha"):
            self.assertFalse(more_than_that(text), text)
        app = self.start(answer("Noted. The weather feed is off."))
        self.assertEqual((self.ask(app, "Tell me the weather and remind me to call Hari at five").answer, len(self.model.requests)), ("Noted. The weather feed is off.", 1))
        self.assertIn("that feed is off", self.ask(app, "How is the weather?").answer)
        self.assertEqual(len(self.model.requests), 1)

    def test_thinking_has_an_end(self):
        """Once the model thought for 97 seconds, and nobody who speaks waits that long."""
        app = self.start(answer("Yes."))
        for provider in app.config.providers.values():
            object.__setattr__(provider, "type", "llama_cpp")
        for aloud, most in ((True, 700), (False, 1800)):
            self.ask(app, aloud=aloud)
            self.assertEqual(self.model.requests[-1].get("reasoning_budget_tokens"), most)
        reasoning.set_effort(app.db, "high")  # the owner wants more of it
        self.ask(app, aloud=True)
        self.assertNotIn("reasoning_budget_tokens", self.model.requests[-1])
        for kind, body in (("openai_compatible", {}), ("llama_cpp", {"reasoning_budget_tokens": 50})):  # another server may not know the word, and a limit of the owner's stays
            self.assertIsNone(reasoning.with_an_end(None, SimpleNamespace(type=kind, extra_body=body), True))

    def test_a_second_plan_after_a_yes(self):
        """The first plan ran, and the next one ended the conversation with a fault inside."""
        plan = lambda *steps: call("plan.run", steps=list(steps))  # noqa: E731
        app = self.start(plan("memory.save content=one", "memory.save content=two"), plan("memory.save content=three", "memory.save content=four"), answer("All four are kept."))
        _, second = self.approve(app, self.ask(app, "Keep one and two, then three and four."))
        self.assertEqual(second.status, "approval_required", second.error)
        _, done = self.approve(app, second)
        self.assertEqual((done.status, done.answer), ("succeeded", "All four are kept."))
        for tool_, args in (("files.write", {"path": "note.txt", "text": "hello"}), ("drafts.write", {"to": "a@example.org", "subject": "Hi", "body": "Hello"})):
            app = self.start(call("memory.save", content="one"), call(tool_, **args), answer("Done."))
            _, second = self.approve(app, self.ask(app, "Keep that, then write it."))
            self.assertIn(second.status, ("approval_required", "succeeded"), second.error)

    def test_the_same_files_again_are_no_step_forward(self):
        """The real model added one filter after the other to a search that had found the one file, until it had no steps left."""
        folder = Path(self.folder())
        (folder / "invoice.txt").write_text("due on January 12")
        searches = [call("files.search", root=str(folder), name_contains="invoice", **more) for more in ({}, {"max_depth": 1}, {"max_depth": 1, "limit": 10})]
        app = self.start(*searches, answer("It is there."))
        self.assertEqual(self.ask(app).status, "succeeded")
        self.assertIn("To read it, call cap_use with files.read and its path", self.told())
        self.assertNotIn("Do not search for it again", self.model.requests[1]["messages"][-1]["content"])
        app = self.start(*[call("files.search", root=str(folder), name_contains="invoice", limit=each) for each in range(1, 30)])
        self.assertEqual((self.ask(app).status, len(self.model.requests)), ("max_steps_exceeded", app.config.planner_max_steps + 2))

    def test_a_call_that_failed_is_not_run_again(self):
        gone = call("files.search", root="gone")
        app = self.start(gone, gone, answer("There is no such folder."))
        done = self.ask(app)
        self.assertEqual([step["status"] for step in done.steps], ["failed", "not_repeated"])
        self.assertIn("already failed", self.told())
        self.assertIn(done.steps[0]["error"], self.told())
        self.assertEqual(len(app.audit.list()), 1)

    def test_after_a_change_it_may_be_tried_again(self):
        (self.tmp / "bin").mkdir()
        write_executable(self.tmp / "bin" / "wpctl", r"""#!/bin/sh
f="$(dirname "$0")/volume"; [ -f "$f" ] || echo 40 > "$f"
case "$1" in get-volume) printf 'Volume: 0.%s\n' "$(cat "$f")";; set-volume) echo "${3%\%}" > "$f";; esac
""")
        gone = call("files.search", root="gone")
        with mock.patch.dict(os.environ, PATH=f"{self.tmp / 'bin'}:{os.environ['PATH']}"):
            app = self.start(gone, call("sound.set_volume", percent=25), gone, answer("done"))
            outcome, done = self.approve(app, self.ask(app))
        self.assertEqual((outcome.status, [step["status"] for step in done.steps]), ("succeeded", ["failed"]), "it was run, not refused")

    def test_what_the_user_approved_and_failed_is_not_asked_for_again(self):
        convert = call("media.convert", input=str(self.tmp / "song.wav"), format="opus")
        (self.tmp / "song.wav").write_text("this is no sound")
        app = self.start(convert, convert, answer("That file is no sound."))
        outcome, done = self.approve(app, self.ask(app, "convert song.wav to opus"))
        self.assertEqual((outcome.status, done.status, [step["status"] for step in done.steps]), ("failed", "succeeded", ["not_repeated"]))

    # ---- a reply without anything in it -----------------------------------------

    def test_an_empty_reply_gets_a_second_try(self):
        for finish, words in (("stop", "was empty"), ("length", "ran out of room")):
            app = self.start(answer("", finish), answer("Here it is."))
            done = self.ask(app, "a hard question", save=True)
            self.assertEqual((done.status, done.answer, len(self.model.requests)), ("succeeded", "Here it is.", 2))
            self.assertIn(words, self.told())
            self.assertEqual([row["content"] for row in app.conversations.get_messages(done.conversation_id)], ["a hard question", "Here it is."])

    def test_only_one(self):
        app = self.start(answer(""))
        self.assertEqual((self.ask(app).status, len(self.model.requests)), ("no_answer", 2))

    def test_also_after_the_last_round(self):
        app = self.start(*self.folders(app_rounds := 11), answer(""), answer("Eleven folders."))
        done = self.ask(app)
        self.assertEqual((done.status, done.answer, len(done.steps)), ("succeeded", "Eleven folders.", app_rounds))
        self.assertEqual([request.get("tool_choice") for request in self.model.requests[-2:]], ["none", "none"])

    def test_what_was_written_before_a_card_belongs_to_the_answer(self):
        """The user has read it, so a later question may be about it."""
        (self.tmp / "song.wav").write_text("this is no sound")
        listed = "Two files are big:\n\n- song.wav\n- manual.pdf\n\nNow the first one:"
        app = self.start(
            tool("cap_files__search", {"root": "."}, "I'll look first."),
            tool("cap_media__convert", {"input": "song.wav", "format": "opus"}, listed),
            answer("That one is no sound."), answer("The PDF."),
        )
        _, done = self.approve(app, self.ask(app, "List the big files, then convert the song to opus", save=True))
        self.assertEqual(done.answer, f"{listed}\n\nThat one is no sound.", "and not the line that only says what comes next")
        self.ask(app, "Which one is left?", conversation_id=done.conversation_id, save=True)
        self.assertIn("manual.pdf", json.dumps(self.model.requests[-1]["messages"]))


class FindingTests(LoopCase):
    """A search that finds nothing is where a small model gives up. It has to say what comes close, and what was not looked at."""

    def run_as_model(self, app, capability_id, **args):
        done = app.executor.execute(capability_id, args, actor="model", source="model")
        self.assertEqual(done.status, "succeeded", done.error)
        return done.output

    def names(self, paths):
        return sorted(str(Path(path).relative_to(self.tmp)) for path in paths)

    def test_a_note_is_found_by_some_of_the_words(self):
        app, notes = self.start(answer("")), self.tmp / "notes"
        notes.mkdir()
        (notes / "evenings.md").write_text("After nine in the evening the music stays at 25 percent, because of the neighbours.\n")
        (notes / "bike.md").write_text("The chain was changed in the evening. The next service is due after 1,500 km.\n")
        (notes / "event.md").write_text("The events at the library are better than the music.\n")
        app.documents.add(notes)
        for query, wanted in (("music volume evening loud", ["evenings.md"]), ("how loud may music be in the evenings", ["evenings.md"]), ("changing chains", ["bike.md"])):
            found = self.run_as_model(app, "docs.search", query=query)
            self.assertEqual([Path(item["path"]).name for item in found["results"]], wanted, query)
            self.assertIn("some of them", found["note"])
        exact = self.run_as_model(app, "docs.search", query="music evening")
        self.assertEqual(([Path(item["path"]).name for item in exact["results"]], exact.get("note")), (["evenings.md"], None))
        for nothing in ("volcano eruption", "what is the of", "!!! library OR (events"):
            found = app.documents.search(nothing)
            self.assertEqual([Path(item["path"]).name for item in found["results"]], ["event.md"] if "library" in nothing else [], nothing)

    def test_a_remembered_note_too(self):
        app = self.start(answer(""))
        app.memory.add("user", "Maya is allergic to peanuts", source="cli")
        app.memory.add("user", "The spare key is with Maya's brother", source="cli")
        found = self.run_as_model(app, "memory.search", query="is Maya allergic to anything")
        self.assertEqual([row["content"] for row in found["results"]], ["Maya is allergic to peanuts"])
        app.memory.add("user", "Maya's allergic code for the clinic door is 4711", source="cli", sensitivity="sensitive")
        found = app.memory.search("Maya's code for the clinic")
        self.assertEqual({row["sensitivity"] for row in found}, {"normal"}, "a sensitive note stays out, and pushes no other out")

    def test_folders_are_found_by_name(self):
        for name in ("projects/kite/.git", "projects/atlas/.git", "Music/live", "a/b/c/d/e/f"):
            (self.tmp / name).mkdir(parents=True)
        (self.tmp / "Music" / "intro.wav").write_text("x")
        app = self.start(answer(""))
        self.assertEqual(self.names(self.run_as_model(app, "files.search", name_contains=".git")["folders"]), ["projects/atlas/.git", "projects/kite/.git"])
        found = self.run_as_model(app, "files.search", name_contains="music", extensions=["wav"])
        self.assertEqual((self.names(found["folders"]), found["results"]), (["Music"], []))
        self.assertNotIn("folders", self.run_as_model(app, "files.search"))

    def test_a_search_says_what_comes_close_and_what_it_left_out(self):
        for name in ("Music/intro.wav", "Music/rain.wav", "Documents/rent.pdf"):
            (self.tmp / name).parent.mkdir(exist_ok=True)
            (self.tmp / name).write_text("x")
        app = self.start(answer(""))
        found = self.run_as_model(app, "files.search", name_contains="intro.mp3")
        self.assertEqual((found["results"], self.names(found["close"])), ([], ["Music/intro.wav"]))
        found = self.run_as_model(app, "files.search", name_contains="intro", extensions=["mp3"])
        self.assertEqual((found["results"], self.names(found["close"])), ([], ["Music/intro.wav"]))
        found = self.run_as_model(app, "files.search", name_contains="intro")
        self.assertEqual((len(found["results"]), "close" in found, "not searched" in found), (1, False, False))
        (self.tmp / "a/b/c/d/e").mkdir(parents=True)
        self.assertIn("deeper than 4", self.run_as_model(app, "files.search", name_contains="deep")["not searched"])
        (self.tmp / ".ssh").mkdir()
        (self.tmp / ".ssh" / "introduction.mp3").write_text("x")
        found = self.run_as_model(app, "files.search", name_contains="introduction.mp3")
        self.assertNotIn(".ssh", str(found))

    def test_its_check_looks_at_those_too(self):
        (self.tmp / "Music").mkdir()
        (self.tmp / "intro.wav").write_text("x")
        app = self.start(answer(""))
        capability, context = app.registry.get("files.search"), app.executor.context()
        for args, name in (({"name_contains": "music"}, "folders"), ({"name_contains": "intro.mp3"}, "close")):
            done = app.executor.execute("files.search", args, actor="user", source="cli")
            self.assertTrue(capability.verify_fn(context, done.args, done.output).passed)
            for wrong in ([str(self.tmp / "gone")], ["/etc"], done.output[name] * 2 + ["/usr"]):
                self.assertFalse(capability.verify_fn(context, done.args, {**done.output, name: wrong}).passed, (name, wrong))

    def test_a_missing_file_is_answered_with_its_neighbours(self):
        (self.tmp / "intro.wav").write_text("x")
        app = self.start(answer(""))
        asked = app.executor.execute("media.convert", {"input": "intro.mp3", "format": "opus"}, actor="model", source="model")
        self.assertIn("intro.wav", asked.error)

    def test_the_folder_that_a_model_may_use_is_named(self):
        app = self.start(answer(""))
        denied = app.executor.execute("files.search", {"root": "/usr"}, actor="model", source="model")
        self.assertEqual(denied.status, "denied")
        self.assertIn(str(self.tmp), denied.error)


if __name__ == "__main__":
    unittest.main()
