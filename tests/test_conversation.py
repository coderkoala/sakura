"""What the model is shown across a conversation, and what happens at the edges of its context."""

import json
import os
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from support import make_app, write_executable
from test_streaming import stream_config, text_events

from sakura import context
from sakura.config import ROLE_NAMES, config_from_dict
from sakura.context import CLAIMS, Prompt, earlier_turns, estimate_tokens, message_tokens, recent_messages
from sakura.conversations import ConversationStore
from sakura.gateway import Gateway
from sakura.proc import CancelToken


def answer(text, finish="stop"):
    return {
        "choices": [{"message": {"content": text}, "finish_reason": finish}],
        "usage": {"prompt_tokens": 3, "completion_tokens": 2},
    }


def tool(name, arguments, text=""):
    call = {"id": "c1", "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}
    return {"choices": [{"message": {"content": text, "tool_calls": [call]}, "finish_reason": "tool_calls"}]}


def too_long(tokens, limit):
    error = {"code": 400, "message": f"request ({tokens} tokens) exceeds the available context size ({limit} tokens)"}
    return 400, {"error": {**error, "type": "exceed_context_size_error"}}


class Model:
    """A loopback model server. `reply(body, n)` returns JSON, SSE events, or (status, JSON)."""

    def __init__(self, reply):
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def _json(self, status, payload):
                raw = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                self._json(200, {"data": [{"id": "model-a"}]})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append(body)
                spec = reply(body, len(outer.requests))
                if isinstance(spec, tuple):
                    self._json(*spec)
                elif isinstance(spec, dict):
                    self._json(200, spec)
                else:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    try:
                        for _, event in spec:
                            text = event if event == "[DONE]" else json.dumps(event)
                            self.wfile.write(f"data: {text}\n\n".encode())
                    except (BrokenPipeError, ConnectionResetError):
                        pass  # the answer was stopped

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, args=(0.02,), daemon=True).start()
        self.base_url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class ConversationTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.conversation = ConversationStore.new_id()

    def start(self, reply, config=None):
        model = Model(reply)
        self.addCleanup(model.close)
        app = make_app(self.tmp, config=(config or stream_config)(model.base_url))
        self.addCleanup(app.close)
        return app, model

    def ask(self, app, text, **kwargs):
        kwargs.setdefault("save", True)
        return app.planner.ask(text, conversation_id=self.conversation, **kwargs)


class HistoryTests(ConversationTestCase):
    def test_each_request_starts_with_the_previous_one(self):
        # The model server only re-reads what comes after the first difference.
        app, model = self.start(lambda body, n: answer(f"answer {n}"))
        for text in ("my dog is called Momo", "what is my dog called?", "and yours?"):
            self.assertTrue(self.ask(app, text).ok)
        first, second, third = (request["messages"] for request in model.requests)
        self.assertEqual([m["role"] for m in third], ["system", "user", "assistant", "user", "assistant", "user"])
        self.assertEqual(second[: len(first)], first)
        self.assertEqual(third[: len(second)], second)
        self.assertEqual(second[2]["content"], "answer 1")
        self.assertRegex(first[1]["content"], r"^\[[A-Z][a-z]{2} \d{4}-\d\d-\d\d \d\d:\d\d\] my dog is called Momo$")

    def test_conversations_do_not_mix_and_one_off_asks_have_no_history(self):
        app, model = self.start(lambda body, n: answer("ok"))
        self.ask(app, "secret of the first conversation")
        app.planner.ask("a one-off question")
        app.planner.ask("another conversation", conversation_id=ConversationStore.new_id())
        for request in model.requests[1:]:
            self.assertEqual([m["role"] for m in request["messages"]], ["system", "user"])
            self.assertNotIn("secret of the first", json.dumps(request))

    def test_deleting_a_conversation_removes_it_from_the_prompt(self):
        app, model = self.start(lambda body, n: answer("ok"))
        self.ask(app, "forget this sentence")
        app.conversations.delete(self.conversation)
        self.ask(app, "hello again")
        self.assertNotIn("forget this sentence", json.dumps(model.requests[1]))

    def test_an_unanswered_question_is_not_answered_later(self):
        app, model = self.start(lambda body, n: (500, {"error": "boom"}) if n == 1 else answer("ok"))
        self.assertEqual(self.ask(app, "broken").status, "model_unavailable")
        self.ask(app, "next")
        self.assertEqual(model.requests[1]["messages"][2], {"role": "assistant", "content": context.NO_ANSWER})

    def test_a_cloud_model_gets_only_the_question(self):
        def config(url):
            cloud = {"type": "cloud_openai_compatible", "base_url": url, "locality": "cloud", "api_key_env": "X_KEY"}
            local = {"type": "openai_compatible", "base_url": url, "locality": "local"}
            entry = {"provider": "fake", "model": "model-a", "context_length": 4096, "context_extended": 8192}
            return config_from_dict({"models": {
                "providers": {"fake": local, "cloud": cloud},
                "catalog": {"model-a": entry},
                "roles": {role: "model-a" for role in ROLE_NAMES},
            }})

        app, model = self.start(lambda body, n: answer("ok"), config)
        app.memory.add("user", "my door code is 4711")
        self.ask(app, "a private local question")
        result = self.ask(app, "public question", explicit_provider="cloud")
        self.assertTrue(result.ok, result.error)
        sent = model.requests[1]["messages"]
        self.assertEqual([m["role"] for m in sent], ["system", "user"])
        self.assertEqual(sent[1]["content"], "public question")
        text = json.dumps(sent)
        for private in ("private local question", "4711", os.getcwd(), context.socket.gethostname(), "time zone"):
            self.assertNotIn(private, text)


class SessionPrivacyTests(ConversationTestCase):
    """Sessions are live only: nothing goes into the conversation store without an explicit request."""

    def test_planner_does_not_save_by_default(self):
        app, model = self.start(lambda body, n: answer("ok"))
        result = app.planner.ask("hello")
        self.assertTrue(result.ok, result.error)
        self.assertIsNone(result.conversation_id)
        self.assertEqual(app.conversations.list_conversations(), [])

    def test_gateway_keeps_turns_in_memory_and_does_not_save_them(self):
        app, model = self.start(lambda body, n: answer(f"answer {n}"))
        gateway = Gateway(app, input_fn=lambda prompt: "", output_fn=lambda text: None, interactive=False)
        gateway.handle_line("my name is Asha")
        gateway.handle_line("what is my name?")
        self.assertEqual([m["role"] for m in model.requests[1]["messages"]], ["system", "user", "assistant", "user"])
        self.assertIn("my name is Asha", json.dumps(model.requests[1]["messages"]))
        self.assertEqual(app.conversations.list_conversations(), [])

        fresh = Gateway(app, input_fn=lambda prompt: "", output_fn=lambda text: None, interactive=False)
        fresh.handle_line("hello again")
        self.assertNotIn("my name is Asha", json.dumps(model.requests[2]["messages"]))
        self.assertEqual(app.conversations.list_conversations(), [])

    def test_remember_saves_a_note_not_the_session(self):
        app, _ = self.start(lambda body, n: answer("ok"))
        gateway = Gateway(app, input_fn=lambda prompt: "", output_fn=lambda text: None, interactive=False)
        gateway.handle_line("remember that I like tea")
        self.assertEqual(app.memory.count(), 1)
        self.assertEqual(app.conversations.list_conversations(), [])

    def test_gateway_resume_loads_a_saved_conversation_without_saving_new_turns(self):
        app, model = self.start(lambda body, n: answer("ok"))
        cid = "conv_saved"
        app.conversations.append(cid, "user", "the old question")
        app.conversations.append(cid, "assistant", "the old answer")
        gateway = Gateway(app, input_fn=lambda prompt: "", output_fn=lambda text: None, interactive=False)
        gateway.resume(cid)
        # The prompt names the folder and the computer, and long names leave no room for old turns in this small context.
        with mock.patch("os.getcwd", return_value="/tmp"), mock.patch.object(context.socket, "gethostname", return_value="pc"):
            gateway.handle_line("a new follow-up")
        self.assertIn("the old question", json.dumps(model.requests[0]["messages"]))
        self.assertEqual(len(app.conversations.get_messages(cid)), 2)


class FactsTests(ConversationTestCase):
    def test_the_model_is_told_what_it_could_not_know(self):
        app, model = self.start(lambda body, n: answer("ok"))
        with mock.patch.dict(os.environ, {"TZ": "Asia/Kathmandu"}):
            time.tzset()
            self.addCleanup(time.tzset)
            self.ask(app, "hello")
        system = model.requests[0]["messages"][0]["content"]
        for fact in ("model-a", "Asia/Kathmandu (UTC+05:45)", os.getcwd(), context.socket.gethostname(), "remember <text>"):
            self.assertIn(fact, system)

    def test_only_the_users_own_ordinary_notes_are_shown(self):
        app, model = self.start(lambda body, n: answer("ok"))
        past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        app.memory.add("user", "prefers short answers")
        app.memory.add("user", "a hidden thing", sensitivity="sensitive")
        app.memory.add("user", "an old thing", expires_at=past)
        app.memory.add("user", "an imported thing", source="import")
        app.memory.add("project", "about this folder", project_path=os.getcwd())
        app.memory.add("project", "about another folder", project_path=str(self.tmp / "elsewhere"))
        self.ask(app, "hello")
        system = model.requests[0]["messages"][0]["content"]
        self.assertIn("- prefers short answers", system)
        self.assertIn("- about this folder", system)
        for absent in ("a hidden thing", "an old thing", "an imported thing", "about another folder"):
            self.assertNotIn(absent, system)

    def test_notes_stay_within_their_allowance_and_a_restricted_session_gets_none(self):
        app, model = self.start(lambda body, n: answer("ok"))
        for number in range(60):
            app.memory.add("user", f"note {number} " + "word " * 20)
        self.ask(app, "hello")
        system = model.requests[0]["messages"][0]["content"]
        self.assertIn("note 59 ", system)
        self.assertNotIn("note 0 ", system)
        self.assertIn("older notes left out", system)
        app.sessions.create("narrow", allowed_capabilities=["time.now"])
        self.ask(app, "hello")
        self.assertNotIn("note 59 ", model.requests[1]["messages"][0]["content"])


class BudgetTests(ConversationTestCase):
    def test_history_is_cut_in_steps_and_never_over_budget(self):
        turns, starts = [], []
        for number in range(60):
            turns.append([
                {"role": "user", "content": f"question {number} " + "words " * 30},
                {"role": "assistant", "content": f"answer {number} " + "words " * 30},
            ])
            kept = recent_messages(turns, 1000)
            self.assertLessEqual(sum(map(message_tokens, kept)), 1000)
            self.assertEqual(kept[-1], turns[-1][-1])
            starts.append(kept[0]["content"].split()[1])
        changes = sum(before != after for before, after in zip(starts, starts[1:]))
        self.assertLess(changes, 20, "the start of the prompt moved on nearly every message")

    def test_one_huge_message_does_not_push_everything_else_out(self):
        turns = [
            [{"role": "user", "content": "first"}, {"role": "assistant", "content": "x" * 50000}],
            [{"role": "user", "content": "second"}, {"role": "assistant", "content": "fine"}],
        ]
        kept = recent_messages(turns, 1000)
        self.assertEqual(len(kept), 4)
        self.assertIn(context.SHORTENED, kept[1]["content"])

    def test_two_large_results_still_fit(self):
        rows = [{"path": f"/srv/pkg-{i}/index-{i * 7919}.js", "size_bytes": i * 104729} for i in range(400)]
        prompt = Prompt(system="rules", user="list", tools=[], context_length=8192)
        for number in range(3):
            prompt.add_calls("", [{"id": f"c{number}", "function": {"name": "f", "arguments": "{}"}}])
            prompt.add_result(f"c{number}", "capability:files.search", rows, 12000)
        messages = prompt.messages()
        self.assertLess(sum(map(message_tokens, messages)) + prompt.answer_tokens(messages), 8192)
        for message in messages[2:]:
            if message["role"] == "tool":
                self.assertTrue(message["content"].endswith("</untrusted_data>"))

    def test_estimates_are_not_low_for_ordinary_text(self):
        # Real counts from the Qwen4 tokenizer on this text.
        self.assertGreaterEqual(estimate_tokens("The quick brown fox explains how systemd restarts a failed unit after "
                                                "five seconds, and why that matters for your deploy. " * 3), 73)
        self.assertGreaterEqual(estimate_tokens("मलाई भोलि बिहान सात बजे सम्झाउनुहोस् कि म अफिस जानु पर्छ र कागजात लिनु पर्छ।"), 39)

    def test_a_refused_request_is_retried_smaller(self):
        sizes = []

        def reply(body, n):
            sizes.append(sum(len(m.get("content") or "") for m in body["messages"]))
            return too_long(5000, 4096) if len(sizes) == 1 else answer("ok")

        app, model = self.start(reply)
        for number in range(3):
            app.conversations.append(self.conversation, "user", f"earlier {number}")
            app.conversations.append(self.conversation, "assistant", "long " * 50)
        result = self.ask(app, "new question")
        self.assertTrue(result.ok, result.error)
        self.assertEqual(len(sizes), 2)
        self.assertLess(sizes[1], sizes[0])
        self.assertIn("new question", model.requests[1]["messages"][-1]["content"])

    def test_a_message_that_can_never_fit_says_so(self):
        for stream in (True, False):
            app, model = self.start(lambda body, n: too_long(20000, 4096))
            result = self.ask(app, "x" * 60000, stream=stream)
            self.assertEqual(result.status, "request_too_long")
            self.assertIn("4096 tokens", result.error)
            self.assertLessEqual(len(model.requests), 3)  # a long paste is shortened once more before she gives up


class AnswerTests(ConversationTestCase):
    def test_a_cut_off_answer_is_marked(self):
        app, _ = self.start(lambda body, n: text_events(["half an ans"], finish="length"))
        result = self.ask(app, "tell me a lot")
        self.assertTrue(result.ok)
        self.assertTrue(result.truncated)
        self.assertTrue(result.to_dict()["truncated"])

    def test_no_text_is_not_success(self):
        for finish, words in (("length", "used up its answer length"), ("stop", "empty answer")):
            app, _ = self.start(lambda body, n: answer("", finish))
            result = self.ask(app, "hard question")
            self.assertEqual(result.status, "no_answer")
            self.assertIn(words, result.error)

    def test_streams_ask_for_token_counts(self):
        app, model = self.start(lambda body, n: text_events(["hi"], usage={"completion_tokens": 7}))
        self.assertEqual(self.ask(app, "hello").usage["completion_tokens"], 7)
        self.assertEqual(model.requests[0]["stream_options"], {"include_usage": True})
        self.ask(app, "hello", stream=False)
        self.assertNotIn("stream_options", model.requests[1])

    def test_progress_events_and_a_break_between_parts(self):
        def reply(body, n):
            return tool("cap_time__now", {}, "Let me look.") if n == 1 else answer("It is noon.")

        app, _ = self.start(reply)
        events, chunks = [], []
        result = self.ask(app, "time?", on_text=chunks.append, on_event=lambda name, data: events.append((name, data)))
        self.assertTrue(result.ok, result.error)
        self.assertEqual("".join(chunks), "Let me look.\n\nIt is noon.")
        self.assertEqual([name for name, _ in events], ["model", "tool", "tool_done", "model"])
        self.assertEqual(events[1][1]["capability_id"], "time.now")
        self.assertEqual(events[2][1]["status"], "succeeded")

    def test_ctrl_c_stops_a_running_tool(self):
        fake = self.tmp / "bin"
        fake.mkdir()
        write_executable(fake / "systemctl", "#!/bin/sh\nexec sleep 30\n")
        app, _ = self.start(lambda body, n: tool("cap_service__status", {"service": "nginx"}))
        token = CancelToken()

        def on_event(name, data):
            if name == "tool":
                threading.Timer(0.2, token.cancel).start()

        started = time.monotonic()
        with mock.patch.dict(os.environ, {"PATH": f"{fake}:{os.environ['PATH']}"}):
            result = self.ask(app, "nginx?", cancel_token=token, on_event=on_event)
        self.assertEqual(result.status, "cancelled")
        self.assertEqual(result.steps[0]["status"], "cancelled")
        self.assertLess(time.monotonic() - started, 3)


class CarryOnTests(ConversationTestCase):
    """After the user approved what the model asked for, the same request goes on."""

    def setUp(self):
        super().setUp()
        fake = self.tmp / "bin"
        fake.mkdir()
        write_executable(
            fake / "systemctl",
            f'#!/bin/sh\ncase "$*" in *restart*) echo "$*" >> {self.tmp}/restarts;; *is-active*) echo active;; '
            "*) printf 'LoadState=loaded\\nActiveState=active\\nSubState=running\\n';; esac\n",
        )
        self.enterContext(mock.patch.dict(os.environ, {"PATH": f"{fake}:{os.environ['PATH']}"}))

    @staticmethod
    def two_calls():
        """One reply that asks for a restart and, without waiting for it, for the time."""
        reply = tool("cap_service__restart", {"service": "nginx"})
        reply["choices"][0]["message"]["tool_calls"].append(
            {"id": "c2", "type": "function", "function": {"name": "cap_time__now", "arguments": "{}"}}
        )
        return reply

    def approve(self, app, asked):
        record = app.approvals.get(asked.paused.approval_id)
        app.approvals.approve(record["id"], record["args_digest"])
        return app.executor.execute(record["capability_id"], record["args"], approval_id=record["id"])

    def test_it_goes_on_with_the_result(self):
        replies = [tool("cap_system__status", {}), self.two_calls(), tool("cap_time__now", {}), answer("Restarted at noon.")]
        app, model = self.start(lambda body, n: replies[n - 1] if n <= 4 else answer("ok"))
        asked = self.ask(app, "check, restart nginx, then tell me the time")
        self.assertEqual((asked.status, asked.paused.approval_id), ("approval_required", asked.approval["approval_id"]))
        self.assertNotIn("paused", asked.to_dict())
        finished = app.planner.carry_on(asked.paused, self.approve(app, asked))
        self.assertEqual((finished.status, finished.answer), ("succeeded", "Restarted at noon."))
        self.assertEqual([step["capability_id"] for step in finished.steps], ["time.now"])
        before, after = model.requests[1]["messages"], model.requests[2]["messages"]
        self.assertEqual(after[: len(before)], before)  # what was read before is still there, and in the server's cache
        call, result = after[len(before):]
        self.assertEqual([entry["id"] for entry in call["tool_calls"]], ["c1"])  # the call that never ran is not mentioned
        self.assertEqual((result["role"], result["tool_call_id"]), ("tool", "c1"))
        self.assertTrue(result["content"].startswith("<untrusted_data"))
        self.assertIn('"status": "succeeded"', result["content"])
        self.assertEqual((self.tmp / "restarts").read_text(), "restart nginx\n")
        # Saved are the user's one question, what became of the request, and the answer.
        self.ask(app, "thanks")
        shown = model.requests[-1]["messages"][1:]
        self.assertEqual([message["role"] for message in shown], ["user", "assistant", "assistant", "user"])
        self.assertIn("It ran and succeeded", shown[1]["content"])
        self.assertEqual(shown[2]["content"], "Restarted at noon.")
        self.assertEqual(app.conversations.recent_questions(), ["check, restart nginx, then tell me the time", "thanks"])

    def test_a_second_call_after_the_yes_in_a_talk_that_has_a_past(self):
        """What was said before is held against the call. It lay there in turns, and she fell over it."""
        replies = [answer("Hello Asha."), self.two_calls(), tool("cap_service__restart", {"service": "Ashwa"}), tool("cap_time__now", {}), answer("Done.")]
        app, model = self.start(lambda body, n: replies[min(n, 5) - 1])
        self.ask(app, "Say hello to Asha")
        asked = self.ask(app, "restart nginx, then tell me the time")
        finished = app.planner.carry_on(asked.paused, self.approve(app, asked))
        self.assertEqual((finished.status, finished.answer), ("succeeded", "Done."))
        self.assertIn("the user said 'Asha'", model.requests[3]["messages"][-1]["content"], "also a name from before the yes")

    def test_a_failure_is_passed_on_and_a_second_request_waits_too(self):
        redis = tool("cap_service__restart", {"service": "redis"})
        app, model = self.start(lambda body, n: [self.two_calls(), redis, answer("It keeps failing.")][min(n, 3) - 1])
        write_executable(self.tmp / "bin" / "systemctl", "#!/bin/sh\necho no such unit >&2; exit 5\n")
        asked = self.ask(app, "restart nginx")
        again = app.planner.carry_on(asked.paused, self.approve(app, asked))
        self.assertEqual(again.status, "approval_required")
        self.assertNotEqual(again.paused.approval_id, asked.paused.approval_id)
        self.assertIn("no such unit", model.requests[1]["messages"][-1]["content"])
        finished = app.planner.carry_on(again.paused, self.approve(app, again))
        self.assertEqual(finished.answer, "It keeps failing.")
        self.assertEqual(len(app.conversations.recent_questions()), 1)

    def test_what_did_not_run_is_not_said_to_have_run(self):
        lie = 'I asked to run reminder.set {"message": "Call Asha"}. The user approved, so it ran.'
        app, model = self.start(lambda body, n: answer(lie) if n == 1 else tool("cap_time__now", {}) if n == 2 else answer("It is noon."))
        said = []
        result = app.planner.ask("remind me to call Asha", on_text=said.append)
        self.assertEqual((result.status, result.answer), ("succeeded", "It is noon."))
        self.assertIn("nothing has run", "".join(said))
        self.assertIn("nothing has run", str(model.requests[1]["messages"][-1]["content"]))
        app, model = self.start(lambda body, n: answer(lie))
        result = app.planner.ask("remind me to call Asha")
        self.assertEqual((result.status, len(model.requests)), ("no_answer", 2))

    def test_a_claim_without_a_tool_is_marked(self):
        app, model = self.start(lambda body, n: answer("I've set the reminder.") if n == 1 else answer("It is a sunny day."))
        self.assertIn("changed nothing", app.planner.ask("remind me").unchecked)
        self.assertNotIn("changed nothing", app.planner.ask("how is it").unchecked or "")
        app, model = self.start(lambda body, n: tool("cap_time__now", {}) if n == 1 else answer("I've moved it to noon."))
        self.assertIn("changed nothing", app.planner.ask("move it").unchecked)

    def test_claims_in_nepali(self):
        for text in ("रिमाइन्डर सेट गरें।", "ठिक छ, म भोलि सम्झाउनेछु।", "यो नोट मेटाएँ।", "रिमाइन्डर सेट गरिदिएको छु।", "I'll remind you tomorrow."):
            self.assertTrue(CLAIMS.search(text), text)
        for text in ("के म सेट गरूँ?", "यो हप्ता एउटा मात्र कुरा छ।", "तपाईंले थप गरेको छैन।", "कति बजे सम्झाउने?", "Shall I set it?", "Should I set it for 9?", "If I set it, it rings."):
            self.assertFalse(CLAIMS.search(text), text)

    def test_after_an_approval_the_claim_is_true(self):
        app, model = self.start(lambda body, n: self.two_calls() if n == 1 else answer("Done, I've restarted it. I moved on."))
        asked = self.ask(app, "restart nginx")
        finished = app.planner.carry_on(asked.paused, self.approve(app, asked))
        self.assertNotIn("changed nothing", finished.unchecked or "")

    def test_a_long_result_is_cut_to_fit(self):
        app, model = self.start(lambda body, n: self.two_calls() if n == 1 else answer("ok"))
        asked = self.ask(app, "restart nginx")
        result = self.approve(app, asked)
        result.output = {"output": "word " * 20000}
        app.planner.carry_on(asked.paused, result)
        request = model.requests[-1]
        shown = request["messages"][-1]["content"]
        self.assertIn('"status": "succeeded"', shown)  # the outcome comes first, so it is never what is cut off
        self.assertIn("service nginx is active", shown)
        self.assertTrue(shown.endswith("...[truncated]\n</untrusted_data>"))
        used = sum(map(message_tokens, request["messages"])) + estimate_tokens(json.dumps(request["tools"]))
        self.assertLess(used + request["max_tokens"], app.config.role_context_length("primary"))

    def test_only_the_question_that_was_just_asked(self):
        app, model = self.start(lambda body, n: self.two_calls() if n in (1, 3, 5) else answer(f"answer {n}"))
        gateway = Gateway(
            app, input_fn=lambda prompt: "" if "more" in prompt else "y", output_fn=lambda text: None, interactive=True
        )

        def say(*lines):
            before = len(model.requests)
            for line in lines:
                gateway.handle_line(line)
            return len(model.requests) - before

        self.assertEqual(say("restart nginx", "approve"), 2)  # asked, and went on
        self.assertEqual(say("restart nginx", "what is new?", "approve"), 2)  # asked twice; the first is over
        self.assertEqual(say("restart nginx", "new", "approve"), 1)
        self.assertEqual((self.tmp / "restarts").read_text(), "restart nginx\n" * 3)

    def test_yes_and_no_right_after_the_question(self):
        app, model = self.start(lambda body, n: self.two_calls() if "restart nginx" in str(body["messages"][-1]["content"]) else answer(f"answer {n}"))
        answers, asked, shown = [], [], []

        def typed(prompt):
            if "more" in prompt:
                return ""
            asked.append(prompt)
            return answers.pop(0)

        gateway = Gateway(app, input_fn=typed, output_fn=shown.append, interactive=True)
        restarts = self.tmp / "restarts"
        gateway.handle_line("restart nginx")
        answers.append("n")
        gateway.handle_line("y")  # a yes opens the card and approves nothing by itself
        self.assertEqual((len(asked), restarts.exists()), (1, False))
        self.assertIn("args digest", "\n".join(shown))
        gateway.handle_line("restart nginx")
        before = len(model.requests)
        gateway.handle_line("No.")
        self.assertEqual((len(model.requests), len(asked), app.approvals.list("pending")), (before, 1, []))
        gateway.handle_line("restart nginx")
        answers.append("y")
        gateway.handle_line("हुन्छ")
        self.assertEqual(restarts.read_text(), "restart nginx\n")
        before = len(model.requests)
        gateway.handle_line("ok")  # nothing was asked now: it is a word to the model
        self.assertEqual((len(model.requests), len(asked)), (before + 1, 2))


class ClockTests(unittest.TestCase):
    def test_saved_times_become_the_same_stamp(self):
        when = datetime(2026, 12, 23, 7, 49, 55, tzinfo=timezone.utc)
        with mock.patch.dict(os.environ, {"TZ": "Asia/Kathmandu"}):
            time.tzset()
            self.addCleanup(time.tzset)
            turns = earlier_turns([{"role": "user", "content": "hi", "created_at": when.isoformat()}])
            self.assertEqual(turns[0][0]["content"], "[Wed 2026-12-23 13:34] hi")

    def test_time_now_in_other_zones(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = make_app(Path(tmp))
            self.addCleanup(app.close)

            def run(zone):
                return app.executor.execute("time.now", {"timezone": zone})

            for zone, name, offset in (("Asia/Kathmandu", "Asia/Kathmandu", "+05:45"), ("tokyo", "Asia/Tokyo", "+09:00")):
                result = run(zone)
                self.assertEqual(result.status, "succeeded", result.error)
                self.assertEqual((result.output["timezone"], result.output["utc_offset"]), (name, offset))
            twice = ["America/Louisville", "America/Kentucky/Louisville"]  # not every system still has the old name
            with mock.patch("sakura.builtins.timezone_names", return_value=twice):
                self.assertIn("did you mean", run("louisville").error)
            self.assertEqual(run("Atlantis").status, "failed")
            self.assertEqual(run("../../etc/passwd").status, "invalid_arguments")
            with mock.patch("sakura.builtins.utc_offset", return_value="+00:00"), mock.patch(
                "sakura.builtins.ZoneInfo", return_value=timezone.utc
            ):
                self.assertEqual(run("Asia/Tokyo").status, "verification_failed")


if __name__ == "__main__":
    unittest.main()
