"""The loop around the model: when it goes on, when it stops, and what it does with a call or a reply that went wrong."""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from support import make_app, write_executable
from test_conversation import Model, answer, tool
from test_streaming import stream_config, text_events

from sakura import context
from sakura.planner import MORE_ROUNDS


def call(capability_id, **args):
    return tool("cap_" + capability_id.replace(".", "__"), args)


class LoopTests(unittest.TestCase):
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
        app = self.start((0.4, first), (0.4, second), answer("Two folders, both empty."))
        done = self.ask(app, timeout_s=1.5)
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

    # ---- a call that failed ---------------------------------------------------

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
        write_executable(self.tmp / "bin" / "wpctl", """#!/bin/sh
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


if __name__ == "__main__":
    unittest.main()
