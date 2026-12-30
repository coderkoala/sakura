"""The Discord bot: who gets an answer, what is remembered, and long answers. The part that knows Discord is tested when discord.py is there."""

import asyncio
import importlib.util
import json
import os
import stat
import sys
import tempfile
import unittest
from datetime import datetime
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

BOT = Path(__file__).resolve().parents[1] / "discord-bot"
OWNER, FRIEND, OTHER, SELF = 100000000000000001, 100000000000000002, 100000000000000003, 100000000000000009
ENV = {"DISCORD_TOKEN": "t", "OWNER_ID": str(OWNER), "ALLOWED_USER_IDS": f" {FRIEND}, ", "LLM_BASE_URL": "http://127.0.0.1:1/v1/", "LLM_MODEL": "m"}


def load(name):
    spec = importlib.util.spec_from_file_location(name, BOT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


brain = load("brain")
reminders = load("reminders")
play = load("play")
sys.modules["sakura_side"], sys.modules["voice"] = load("sakura_side"), load("voice")
HAS_DISCORD = all(importlib.util.find_spec(name) for name in ("discord", "aiohttp", "dotenv"))


class Here(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.file = self.folder / "allowlist.json"


class BrainTests(Here):
    def test_settings(self):
        found = brain.Settings.from_env(ENV)
        self.assertEqual((found.owner, found.allowed, found.base_url, found.history), (OWNER, {FRIEND}, "http://127.0.0.1:1/v1", 10))
        for wrong in ({"DISCORD_TOKEN": ""}, {"OWNER_ID": "me"}, {"ALLOWED_USER_IDS": f"{FRIEND},bob"}, {"LLM_BASE_URL": "localhost"}, {"LLM_MODEL": " "}, {"HISTORY_MESSAGES": "-1"}):
            with self.subTest(wrong), self.assertRaises(brain.SettingsError):
                brain.Settings.from_env({**ENV, **wrong})

    def test_what_the_owner_says_outlasts_a_restart(self):
        def again():
            return brain.Allowlist(self.file, OWNER, frozenset({FRIEND}))

        self.assertEqual([again().allows(each) for each in (OWNER, FRIEND, OTHER)], [True, True, False])
        self.assertTrue(again().approve(OTHER))
        self.assertFalse(again().approve(OTHER))
        self.assertTrue(again().revoke(FRIEND), "somebody in .env can be revoked too")
        self.assertEqual([again().allows(each) for each in (OWNER, FRIEND, OTHER)], [True, False, True])
        self.assertTrue(again().approve(FRIEND))
        self.assertEqual(again().everybody(), [FRIEND, OTHER])
        with self.assertRaises(ValueError):
            again().revoke(OWNER)
        self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)

    def test_a_broken_list_lets_nobody_in(self):
        for text in ("{", "[]", '{"approved": 5}', '{"revoked": ["bob"]}'):
            self.file.write_text(text)
            with self.subTest(text), self.assertRaises(brain.SettingsError):
                brain.Allowlist(self.file, OWNER, frozenset())

    def test_nothing_changes_when_it_cannot_be_written(self):
        kept = brain.Allowlist(self.file, OWNER, frozenset({FRIEND}))
        with mock.patch.object(brain.os, "replace", side_effect=OSError("full")), self.assertRaises(OSError):
            kept.approve(OTHER)
        self.assertFalse(kept.allows(OTHER))

    def test_ids(self):
        self.assertEqual([brain.user_id(each) for each in (f" {OWNER} ", f"<@{OWNER}>", f"<@!{OWNER}>")], [OWNER] * 3)
        self.assertEqual([brain.user_id(each) for each in ("", "bob", "123", f"{OWNER} {FRIEND}", f"<@&{OWNER}>")], [None] * 5)

    def test_the_last_messages_are_remembered(self):
        memory = brain.Memory(4)
        for number in range(3):
            memory.add(1, f"q{number}", f"a{number}")
        self.assertEqual([each["content"] for each in memory.before(1)], ["q1", "a1", "q2", "a2"])
        self.assertEqual(memory.before(2), [])
        odd = brain.Memory(3)
        odd.add(1, "q0", "a0")
        odd.add(1, "q1", "a1")
        self.assertEqual([each["content"] for each in odd.before(1)], ["q1", "a1"], "it begins with what somebody said")
        memory.add(2, "q", "a")
        memory.clear(1)
        self.assertEqual((memory.before(1), len(memory.before(2))), ([], 2))
        memory.clear()
        self.assertEqual(memory.before(2), [])

    def test_the_persona_is_kept(self):
        path = self.folder / "persona.json"
        self.assertEqual(brain.Persona(path).text, brain.PERSONA)
        brain.Persona(path).set(" Speak like a pirate. ")
        self.assertEqual(brain.Persona(path).text, "Speak like a pirate.")
        for wrong in (" ", "x" * 4001):
            with self.assertRaises(ValueError):
                brain.Persona(path).set(wrong)
        brain.Persona(path).reset()
        self.assertEqual(brain.Persona(path).text, brain.PERSONA)

    def test_long_answers_are_cut(self):
        self.assertEqual(brain.pieces("short"), ["short"])
        self.assertEqual(brain.pieces("  "), [])
        self.assertEqual([len(each) for each in brain.pieces("x" * 2000)], [2000])
        words = " ".join(f"word{number}" for number in range(1500))
        cut = brain.pieces(words)
        self.assertGreater(len(cut), 1)
        self.assertTrue(all(len(each) <= 2000 for each in cut))
        self.assertEqual(" ".join(cut), words)
        self.assertEqual("".join(brain.pieces("y" * 5000)), "y" * 5000)

    def test_code_stays_code_in_every_message(self):
        code = "\n".join(f"    line {number}" for number in range(400))
        cut = brain.pieces(f"Here:\n```python\n{code}\n```\nThat is all.")
        self.assertGreater(len(cut), 2)
        for each in cut:
            self.assertLessEqual(len(each), 2000)
            self.assertEqual(each.count("```") % 2, 0, each[-80:])
        self.assertTrue(cut[1].startswith("```python\n    line"), cut[1][:40])
        for length in range(1960, 2010):  # wherever the code ends, no message is an empty block
            for each in brain.pieces(f"```py\n{'z' * length}\n```\nDone."):
                self.assertLessEqual(len(each), 2000)
                self.assertEqual(each.count("```") % 2, 0)
                self.assertNotRegex(each, r"^```\w*\n```$")

    def test_what_a_model_thinks_is_left_out(self):
        def reply(text):
            return {"choices": [{"message": {"content": text}}]}

        self.assertEqual(brain.answer_in(reply("<think>hm\nhm</think>\n\nYes.")), "Yes.")
        for each in (reply("<think>never done"), reply(None), {}, [], {"choices": []}):
            self.assertEqual(brain.answer_in(each), "")


@unittest.skipUnless(HAS_DISCORD, "discord.py is not installed")
class BotTests(Here):
    def setUp(self):
        super().setUp()
        load("anywhere")
        self.module = load("bot")
        self.bot = self.module.Bot(brain.Settings.from_env(ENV), self.folder)
        self.bot._connection.user = SimpleNamespace(id=SELF)
        self.asked, self.sent, self.typed, self.says = [], [], 0, "Hello."

        async def model(before, question, persona):
            self.asked.append(([each["content"] for each in before], question, persona))
            if isinstance(self.says, Exception):
                raise self.says
            return self.says

        self.bot.ask_model = model

    def say(self, text, who=OWNER, guild=None, mentions=(), reply_to=None, bot=False, channel=5):
        async def send(answer=None, **more):
            self.sent.append(answer if answer is not None else more["file"].filename)
            self.rung = more.get("allowed_mentions")

        @asynccontextmanager
        async def typing():
            self.typed += 1
            yield

        place = SimpleNamespace(id=channel, send=send, typing=typing)
        reference = None
        if reply_to is not None:
            earlier = mock.Mock(spec=self.module.discord.Message)
            earlier.author = SimpleNamespace(id=reply_to)
            reference = SimpleNamespace(message_id=1, channel_id=channel, resolved=earlier)
        author = SimpleNamespace(id=who, bot=bot, display_name=f"name{who % 10}")
        before = len(self.sent)
        asyncio.run(self.bot.on_message(SimpleNamespace(author=author, webhook_id=None, content=text, guild=guild, mentions=list(mentions), reference=reference, channel=place, reply=send, id=77, attachments=[])))
        return self.sent[before:]

    def test_only_the_owner_and_friends_get_an_answer(self):
        self.assertEqual(self.say("hi"), ["Hello."])
        self.knows("Hi is a greeting.")
        self.assertEqual(self.say("hi", FRIEND, channel=6), ["Hello."])
        self.assertEqual(self.say("hi", OTHER), [])
        self.assertEqual(self.say("hi", OTHER, guild=1, mentions=[self.bot.user]), [])
        self.assertEqual(self.say("hi", OWNER, bot=True), [])
        self.assertEqual((len(self.asked), self.typed), (2, 2))

    def test_in_a_server_only_when_spoken_to(self):
        self.knows("Something.")
        self.assertEqual(self.say("hi all", FRIEND, guild=1), [])
        self.assertEqual(self.say("same here", FRIEND, guild=1, reply_to=FRIEND), [])
        self.assertEqual(self.say("hi all", guild=1, channel=8), [], "not every text is for her")
        for text, meant in (("Sakura, how are things?", "how are things?"), ("hey sakura how are things", "how are things"), ("how are things, Sakura?", "how are things?"), ("I like sakura trees", "I like sakura trees")):
            self.assertEqual(self.say(text, guild=1, channel=8), ["Hello."], text)
            self.assertTrue(self.asked[-1][1].endswith(f": {meant}"), self.asked[-1][1])
        self.assertEqual(self.say("same here", guild=1, channel=8, reply_to=SELF), ["Hello."])
        self.say("!listen", guild=1, channel=8)
        self.assertEqual(self.say("hi all", guild=1, channel=8), ["Hello."])
        self.say("!quiet", guild=1, channel=8)
        self.assertEqual(self.say("hi all", guild=1, channel=8), [])
        self.assertEqual(self.say("and why?", guild=1, reply_to=SELF), ["Hello."])
        self.assertEqual(self.say(f"<@{SELF}> hi", FRIEND, guild=1, mentions=[self.bot.user]), ["Hello."])
        self.assertEqual(self.asked[-1][:2], (["name1: and why?", "Hello."], "name2: hi"))

    def test_the_owner_approves_and_revokes(self):
        self.knows("Something.")
        self.assertIn("gets answers now", self.say(f"!approve {OTHER}")[0])
        self.assertEqual(self.say("hi", OTHER), ["Hello."])
        self.assertIn("no more answers", self.say(f"!revoke <@{OTHER}>")[0])
        self.assertEqual(self.say("hi", OTHER), [])
        self.assertIn("user ID", self.say("!approve bob")[0])
        self.assertEqual(json.loads(self.file.read_text()), {"approved": [], "revoked": [str(OTHER)]})

    def test_a_friend_cannot_use_commands(self):
        self.knows("Something.")
        for text in (f"!approve {OTHER}", "!persona You are mean", "!clear all"):
            self.say(text, FRIEND)
        self.assertFalse(self.bot.allowlist.allows(OTHER))
        self.assertEqual(self.bot.persona.text, brain.PERSONA)
        self.assertEqual(len(self.bot.memory.before(5)), 6)

    def test_clear_and_persona(self):
        self.say("hi")
        self.say("!clear")
        self.say("hi")
        self.assertEqual(self.asked[-1][0], [])
        self.say("!persona\nYou speak for me.\nBe short.")
        self.assertEqual(self.bot.persona.text, "You speak for me.\nBe short.")
        self.assertIn("Be short.", self.say("!persona")[0])

    def knows(self, *passages):
        self.bot.library = SimpleNamespace(look=lambda question: list(passages))

    def test_friends_only_hear_what_the_library_says(self):
        for reply in ("NOTHING", "Nothing.", "**NOTHING**"):
            self.knows("[wikipedia: Tea]\nTea is a drink.")
            self.says = reply
            self.assertIn(self.say("what is Kai doing on Friday?", FRIEND)[0], [each.format(owner="my person") for each in brain.NOTHING_FOUND])
        self.assertIn("Tea is a drink.", self.asked[-1][2])
        self.assertEqual(self.bot.memory.before(5), [])
        self.knows()
        asked = len(self.asked)
        self.say("hi there", FRIEND)
        self.assertEqual(len(self.asked), asked, "without a passage the model is not even asked")

    def test_friends_and_the_web(self):
        self.knows()
        looked = []
        self.bot.web = SimpleNamespace(look=lambda question: looked.append(question) or ["[Page: https://a.example]\nNews."])
        self.assertEqual(self.say("what is new in Python?", FRIEND), ["Hello."])
        self.say("nice day", FRIEND)
        self.say("!web off")
        self.say("what is new in Rust?", FRIEND)
        self.assertEqual(looked, ["what is new in Python?"])

    def test_friends_have_a_limit(self):
        self.bot.asked = brain.Turns(2)
        self.knows("Something.")
        self.assertEqual([self.say("why?", FRIEND)[0] for _ in range(2)], ["Hello."] * 2)
        self.assertIn("a lot of questions", self.say("why?", FRIEND)[0])
        self.assertEqual(self.say("why?"), ["Hello."])

    def connected(self, ask):
        from concurrent.futures import ThreadPoolExecutor

        thread = ThreadPoolExecutor(1)
        self.addCleanup(thread.shutdown)
        self.bot.assistant = SimpleNamespace(thread=thread, ask=ask, forget=lambda which=None: None, web=True)

    def test_the_whole_assistant_is_for_the_owner_in_direct_messages(self):
        got = []

        def ask(conversation, text, aloud, approve, refuse):
            got.append(text)
            return sys.modules["sakura_side"].Said("Nothing on Friday.")

        self.connected(ask)
        self.assertEqual(self.say("my Friday?"), ["Nothing on Friday."])
        self.assertEqual(self.say("my Friday? @", guild=1, channel=8, mentions=[self.bot.user]), ["Hello."])
        self.say("!assistant on", guild=1, channel=8)
        self.assertEqual(self.say("my Friday? @", guild=1, channel=8, mentions=[self.bot.user]), ["Nothing on Friday."])
        self.knows("Something.")
        self.say("my Friday?", FRIEND, guild=1, channel=8, mentions=[self.bot.user])
        self.say("my Friday?", FRIEND)
        self.assertEqual(got, ["my Friday?", "my Friday? @"], "never for a friend")

    def test_only_a_plain_yes_of_the_owner_counts(self):
        async def run(*answers, guild=None):
            place = SimpleNamespace(id=5, send=mock.AsyncMock())
            asked = asyncio.ensure_future(self.bot.ask_owner(SimpleNamespace(channel=place, guild=guild), "Do it."))
            await asyncio.sleep(0)
            for text, who, called in answers:
                await self.bot.on_message(SimpleNamespace(author=SimpleNamespace(id=who, bot=False, display_name="n"), webhook_id=None, content=text, guild=guild, id=1, attachments=[], channel=place,
                                                          mentions=[self.bot.user] if called else [], reference=None, reply=mock.AsyncMock()))
            await asyncio.sleep(0)
            done = asked.done() and asked.result()
            asked.cancel()
            return done

        self.bot.converse = mock.AsyncMock()
        self.assertTrue(asyncio.run(run(("Yes!", OWNER, True))))
        self.assertFalse(asyncio.run(run(("no", OWNER, True))))
        self.assertFalse(asyncio.run(run(("yes", FRIEND, True), ("yes but later", OWNER, True))))
        self.assertFalse(asyncio.run(run(("yes", OWNER, False), guild=1)), "said to somebody else in a server")
        self.assertTrue(asyncio.run(run(("yes", OWNER, True), guild=1)))

    def test_a_flying_kiss(self):
        friend = SimpleNamespace(id=FRIEND)
        [sent] = self.say(f"send a flying kiss to <@{FRIEND}>", guild=1, mentions=[friend])
        self.assertIn(f"<@{FRIEND}>", sent)
        self.assertIn("https://klipy.com/gifs/happy-valentines-37", sent)
        self.assertEqual((self.rung.users, self.rung.everyone), ([friend], False))
        self.say("!teach hug https://klipy.com/gifs/a-hug")
        self.assertIn("a-hug", self.say(f"hug <@{FRIEND}>", mentions=[friend])[0])
        self.say("!teach hug off")
        self.assertEqual(self.say("hug"), ["Hello."])
        self.assertIsNone(self.bot.gestures.meant("what does flying kiss mean"))
        self.knows("Something.")
        self.assertEqual(self.say(f"flying kiss <@{OTHER}>", FRIEND, mentions=[SimpleNamespace(id=OTHER)]), ["Hello."], "friends do not send them")

    def test_an_answer_as_a_voice_message(self):
        sent = []

        async def request(route, form):
            sent.append(json.loads(form[0]["value"]))

        self.bot.http = SimpleNamespace(request=request)
        with mock.patch.object(sys.modules["voice"], "message", lambda text: (b"OggS", 1.5, "AAAA")):
            self.assertEqual(self.say("tell me a joke, vm"), [], "it was heard, so it is not written too")
            self.assertEqual(self.asked[-1][1], "tell me a joke")
            self.assertEqual((sent[0]["flags"], sent[0]["attachments"][0]["duration_secs"]), (8192, 1.5))
            asked = len(self.asked)
            self.say("voice please")
            self.assertEqual((len(sent), len(self.asked)), (2, asked), "the last answer once more")
        with mock.patch.object(sys.modules["voice"], "message", side_effect=RuntimeError("no voice")):
            self.assertEqual(self.say("a joke, vm"), ["Hello."])

    def called(self, who=OWNER, guild=9):
        """A command from a place where the bot is no member."""
        shown = []

        async def send(text=None, **more):
            shown.append((text, more.get("ephemeral")))
            state["done"] = True
            if (view := more.get("view")) is not None:
                view.said = self.press
                view.stop()

        async def defer(**more):
            state["done"] = True

        state = {"done": False}
        person = SimpleNamespace(id=who, display_name=f"name{who}")
        return shown, SimpleNamespace(user=person, channel_id=70, guild_id=guild, followup=SimpleNamespace(send=send),
                                      response=SimpleNamespace(is_done=lambda: state["done"], send_message=send, defer=defer))

    def test_commands_everywhere(self):
        anywhere, friend = self.bot.anywhere, SimpleNamespace(id=FRIEND)
        self.assertEqual({each.name for each in anywhere.tree.get_commands()}, {"sakura", "private", "kiss", "gesture", "draw", "tease", "catchup", "settings", "remind", "reminders", "quiz", "poll", "decide", "roll", "ask8", "countdown", "focus",
                                                                              "mood", "friend", "birthday", "scores", "note", "today",
                                                                              "Ask Sakura about it", "Translate", "Draft a reply", "Save to my notes", "Remind me about it", "Flying kiss"})
        for each in anywhere.tree.get_commands():
            made = each.to_dict(anywhere.tree)
            self.assertEqual((sorted(made["contexts"]), sorted(made["integration_types"])), ([0, 1, 2], [0, 1]))
        got = []

        def ask(conversation, text, aloud, approve, refuse):
            got.append((text, approve("Set it.")))
            return sys.modules["sakura_side"].Said("Set.")

        self.connected(ask)
        shown, call = self.called()
        asyncio.run(anywhere.asked(call, "hello"))
        self.assertIn("/private", self.asked[-1][2])
        self.assertNotIn("/private", self.bot.voice["instructions"] if "instructions" in self.bot.voice else str(self.bot.voice))
        self.assertEqual((shown, got), ([("> hello\nHello.", False)], []), "in public never the assistant")
        for self.press in (True, False):
            shown, call = self.called()
            asyncio.run(anywhere.in_private(call, "remind me"))
            self.assertEqual({hidden for _text, hidden in shown}, {True})
        self.assertEqual(got, [("remind me", True), ("remind me", False)])
        shown, call = self.called()
        asyncio.run(anywhere.gesture(call, "Flying Kiss", friend))
        self.assertIn(f"<@{FRIEND}>", shown[0][0])
        for who in (FRIEND, OTHER):
            for run in (lambda call: anywhere.in_private(call, "x"), lambda call: anywhere.gesture(call, "flying kiss", friend), lambda call: anywhere.draw(call, "a hill", "square"),
                        lambda call: anywhere.friend(call, friend, "is late", False), lambda call: anywhere.birthday(call, friend, "5 march"), lambda call: anywhere.focus(call, 25, ""),
                        lambda call: anywhere.quiz(call, "", 10), lambda call: anywhere.decide(call, "a or b"), lambda call: anywhere.tease(call, friend, "roast"), lambda call: anywhere.catchup(call, 20), lambda call: anywhere.read(call, SimpleNamespace(content="x"), "")):
                shown, call = self.called(who)
                asyncio.run(run(call))
                self.assertEqual(shown, [("That is only for my person. 😌", True)])
        asked = len(self.asked)
        shown, call = self.called(OTHER)
        asyncio.run(anywhere.asked(call, "hello"))
        self.assertEqual((shown[0][1], len(self.asked), len(got)), (True, asked, 2))

    def test_a_reminder_pings_where_it_was_asked_for(self):
        from datetime import timedelta

        self.assertEqual(self.say("remind me in 10 minutes to stretch", guild=1, channel=8), [], "she was not called")
        [said] = self.say("sakura remind me in 10 minutes to stretch", guild=1, channel=8)
        self.assertIn("I will ping you", said)
        self.assertEqual(self.asked, [], "no model is needed")
        self.assertIn("stretch", self.say("my reminders")[0])
        place, now = SimpleNamespace(send=mock.AsyncMock()), datetime.now()
        self.bot.to_owner = mock.AsyncMock()
        with mock.patch.object(self.bot, "get_channel", lambda which: place if which == 8 else None):
            asyncio.run(self.bot.ring(now + timedelta(minutes=9)))
            place.send.assert_not_awaited()
            asyncio.run(self.bot.ring(now + timedelta(minutes=11)))
            asyncio.run(self.bot.ring(now + timedelta(minutes=12)))
        place.send.assert_awaited_once()
        self.assertIn(f"<@{OWNER}> stretch", place.send.await_args[0][0])
        self.assertEqual([each.id for each in place.send.await_args[1]["allowed_mentions"].users], [OWNER])
        [which] = self.bot.pings.rang
        for who, expected in ((OTHER, 0), (OWNER, 1)):
            press = SimpleNamespace(type=self.module.discord.InteractionType.component, data={"custom_id": f"remind:{which}:10"}, user=SimpleNamespace(id=who), message=SimpleNamespace(content="x"),
                                    response=SimpleNamespace(send_message=mock.AsyncMock(), edit_message=mock.AsyncMock()))
            asyncio.run(self.bot.on_interaction(press))
            self.assertEqual(len(self.bot.pings.set), expected)
        self.assertIn("When?", self.say("remind me to buy milk")[0])

    def test_she_asks_again_once_when_ignored(self):
        from datetime import timedelta

        now = datetime.now()
        self.bot.to_owner = mock.AsyncMock()
        for text, more in (("stretch", 2), ("drink", 1)):  # the second one is answered
            self.bot.to_owner.reset_mock()
            self.bot.pings.add(now.timestamp() - 1, text, 0, [OWNER])
            asyncio.run(self.bot.ring(now))
            if text == "drink":
                self.assertEqual(self.say("done!"), ["Good. I am proud of you. 💗"])
            for minutes in (9, 11, 30):
                asyncio.run(self.bot.ring(now + timedelta(minutes=minutes)))
            self.assertEqual(self.bot.to_owner.await_count, more, text)
        self.assertEqual(self.say("done"), ["Hello."], "nothing waits any more")

    def test_what_she_knows_about_friends_is_for_teasing(self):
        friend, anywhere = SimpleNamespace(id=FRIEND, display_name="Mina"), self.bot.anywhere
        asyncio.run(anywhere.friend(self.called()[1], friend, "always late", False))
        asyncio.run(anywhere.tease(self.called()[1], friend, "roast"))
        self.assertIn("always late", self.asked[-1][1])
        for number in ("", " That was number 2."):
            shown, call = self.called()
            asyncio.run(anywhere.gesture(call, "flying kiss", friend))
            self.assertIn(f"counting them.{number}\n", shown[0][0])
        asyncio.run(anywhere.friend(self.called()[1], friend, "", True))
        self.assertEqual(self.bot.friends.about(FRIEND), [])

    def test_a_birthday_comes_every_year(self):
        shown, call = self.called()
        asyncio.run(self.bot.anywhere.birthday(call, SimpleNamespace(id=FRIEND, display_name="Mina"), "5 march"))
        [one] = self.bot.pings.coming()
        first = datetime.fromtimestamp(one["at"])
        self.assertEqual((first.month, first.day, first.hour, shown[0][1]), (3, 5, 9, True))
        self.bot.to_owner = mock.AsyncMock()
        asyncio.run(self.bot.ring(first))
        [again] = self.bot.pings.coming()
        self.assertEqual(datetime.fromtimestamp(again["at"]).year, first.year + 1)
        self.assertNotIn("view", self.bot.to_owner.await_args[1])

    def test_a_quiz(self):
        self.knows("Tea is a drink.")
        self.says = '{"question": "What is tea?", "right": "a drink", "wrong": ["a car", "a hat", "a town"], "why": "It is drunk."}'
        shown, call = self.called()
        edited = []

        async def send(text, view=None, wait=False):
            async def edit(content, **_more):
                edited.append(content)

            right = view.asked["right"]
            for who, number in ((OWNER, right), (FRIEND, (right + 1) % 4), (FRIEND, right)):
                await view.children[number].callback(SimpleNamespace(user=SimpleNamespace(id=who), response=SimpleNamespace(send_message=mock.AsyncMock())))
            return SimpleNamespace(edit=edit)

        call.followup.send = send
        with mock.patch.object(self.module.asyncio, "sleep", mock.AsyncMock()):
            asyncio.run(self.bot.anywhere.quiz(call, "tea", 10))
        self.assertIn(f"Right: <@{OWNER}> 🎉", edited[0], "the first tap counts")
        self.assertEqual(self.bot.friends.best("quiz"), [(OWNER, 1)])

    def test_guarding_the_door_and_moods(self):
        self.bot.change_presence = mock.AsyncMock()
        self.knows("Something.")
        asyncio.run(self.bot.anywhere.focus(self.called()[1], 25, "the report"))
        self.assertIn("guarding the door", self.say("why?", FRIEND)[0])
        self.assertEqual(self.say("why?"), ["Hello."])
        self.bot.feel("pirate")
        self.say("why?")
        self.assertIn("pirate", self.asked[-1][2])
        self.assertIn("pirate", self.bot.voice["instructions"])

    def test_catching_up(self):
        def line(text):
            return SimpleNamespace(content=text, author=SimpleNamespace(display_name="Mina"))

        async def history(limit):
            for text in ("third", "", "second", "first"):
                yield line(text)

        shown, call = self.called()
        call.channel = SimpleNamespace(history=history)
        asyncio.run(self.bot.anywhere.catchup(call, 20))
        self.assertEqual(self.asked[-1][1], "Mina: first\nMina: second\nMina: third\n")
        self.assertEqual(shown, [("The last 3 messages:\nHello.", True)])
        shown, call = self.called()
        call.channel = None
        asyncio.run(self.bot.anywhere.catchup(call, 20))
        self.assertIn("where I am a member", shown[0][0])

    def test_the_settings_panel(self):
        async def run():
            panel = self.module.sys.modules["anywhere"].SettingsPanel(self.bot)
            _shown, call = self.called()
            call.response.edit_message = mock.AsyncMock()
            await panel.children[0].callback(call)
            return [each.label for each in panel.children[:2]], await panel.interaction_check(self.called(FRIEND)[1])

        self.assertEqual(asyncio.run(run()), (["Internet: off", "Reminders of the computer: off"], False))
        self.assertFalse(self.bot.places.kept["web"])

    def test_what_is_hidden_stays_out_of_public_answers(self):
        _shown, call = self.called()
        message = SimpleNamespace(content="a secret plan", author=SimpleNamespace(display_name="Mina"))
        asyncio.run(self.bot.anywhere.about(call, message))
        _shown, call = self.called()
        asyncio.run(self.bot.anywhere.asked(call, "hello"))
        self.assertEqual(self.asked[-1][0], [])

    def test_small_talk_is_not_searched(self):
        looked = []
        self.bot.web = SimpleNamespace(look=lambda question: looked.append(question) or ["[Page]\nNews."])
        for text in ("how are you?", "what should I wear?", "who won the cup?"):
            self.say(text, guild=1, channel=8, mentions=[self.bot.user])
        self.assertEqual(looked, ["who won the cup?"])

    def test_when_the_model_does_not_answer(self):
        self.says = self.module.ModelError("status 500: secret details")
        [answer] = self.say("hi")
        self.assertNotIn("secret", answer)
        self.assertEqual(self.bot.memory.before(5), [])

    def test_a_long_answer_comes_in_several_messages(self):
        self.says = "word " * 1000
        self.assertEqual([len(each) <= 2000 for each in self.say("tell me")], [True] * 3)


class SmallThingsTests(Here):
    def test_the_card_keeps_every_argument(self):
        from sakura.hotkey import approval_text

        side = sys.modules["sakura_side"]
        payload = {"capability_id": "note.add", "preview": {"effect": "save a note"}, "args": {"text": "tea", "tags": ["a"]}, "reasons": ["modify"], "args_digest": "abc"}
        card = side.short(approval_text(payload))
        for part in ("Save a note.", "Reasons: modify", '"text": "tea"', '"tags"'):
            self.assertIn(part, card)
        self.assertNotIn("Digest", card)

    def test_a_picture_she_drew_comes_along(self):
        side = sys.modules["sakura_side"]
        asked = {"capability_id": "pictures.make", "args": {"words": "a hill"}, "preview": {}}

        class Session:
            def __init__(self, app):
                pass

            def ask(self, text):
                if self.approval_callback(asked):
                    (side.PICTURES / "hill.png").write_bytes(b"x")
                return SimpleNamespace(answer="Drawn.", error="")

        app = SimpleNamespace(web=SimpleNamespace(enabled=True), planner=SimpleNamespace())
        with mock.patch.object(side, "PICTURES", self.folder), mock.patch("sakura.hotkey.HotkeySession", Session), mock.patch("sakura.talk.by_voice", lambda *_: (True, "")):
            (self.folder / "old.png").write_bytes(b"x")
            os.utime(self.folder / "old.png", (1, 1))
            helper = side.Assistant(lambda: app, "")
            self.addCleanup(helper.thread.shutdown)
            self.assertEqual(helper.ask(1, "draw", False, lambda card: False, print).pictures, [])
            self.assertEqual([each.name for each in helper.ask(1, "draw", False, lambda card: True, print).pictures], ["hill.png"])

    def test_when_a_voice_is_wanted(self):
        voice = sys.modules["voice"]
        for text, rest in (("vm: what now?", "what now?"), ("what now? vm", "what now?"), ("tell me a joke as a voice message", "tell me a joke"), ("voice please", ""), ("send it as a vm", "")):
            self.assertEqual(voice.wanted(text), (True, rest), text)
        self.assertEqual(voice.wanted("what now?"), (False, "what now?"))

    def test_dice_options_and_quiz_answers(self):
        for text in ("d6", "2d20+3", "", "3W6"):
            self.assertIn("🎲", play.roll(text), text)
        for text in ("5", "0d6", "d1", "99d6", "hello"):
            self.assertEqual(play.roll(text), "", text)
        self.assertEqual(play.choices("tea, coffee or water?"), ["tea", "coffee", "water"])
        self.assertIsNone(play.quiz_in('{"question": "x", "right": "a", "wrong": ["a", "b", "c"]}'))
        self.assertIsNone(play.quiz_in("no idea"))

    def test_times_of_reminders(self):
        now = datetime(2026, 12, 30, 20, 52)
        for text, at, what in (("in 10 minutes to stretch", "30 21:02", "stretch"), ("to call Mina tomorrow at 9", "31 09:00", "call Mina"), ("at 9 to log off", "30 21:00", "log off"),
                               ("friday at 5 to go", "01 17:00", "go"), ("in an hour and a half about the oven", "30 22:22", "the oven"), ("on 5 january at 10 to pay rent", "05 10:00", "pay rent"),
                               ("to rest tonight", "30 21:52", "rest"), ("every monday at 9 to post", "04 09:00", "post"), ("every 2 hours to drink", "30 22:52", "drink")):
            found = reminders.understood(text, now)
            self.assertIsNotNone(found, text)
            self.assertEqual((f"{found[0]:%d %H:%M}", found[2]), (at, what), text)
        for text in ("to buy milk", "at 25:00 to go", "to send 2 mails", "every minute to blink"):
            self.assertIsNone(reminders.understood(text, now), text)
        self.assertIsNone(reminders.wish("remind me on my computer at 5 to go"))
        self.assertEqual(reminders.wish("can you remind <@123456789012345678> at 5 to go")[0], [123456789012345678])

    def test_reminders_survive_and_repeat(self):
        now, path = datetime(2026, 12, 30, 20, 52), self.folder / "reminders.json"
        kept = reminders.Reminders(path)
        at, every, what = reminders.understood("every day at 8 to take my medicine", now)
        kept.add(at.timestamp(), what, 0, [OWNER], every)
        kept = reminders.Reminders(path)
        [one] = kept.due(at.timestamp() + 1)
        kept.done(one, at)
        [again] = reminders.Reminders(path).coming()
        self.assertEqual(datetime.fromtimestamp(again["at"]), datetime(2027, 1, 1, 8, 0))

    def test_the_week_is_written_out(self):
        self.assertIn("Today is Wednesday, 30 December 2026. Then come Thursday 31 December, Friday 1 January,", brain.days(datetime(2026, 12, 30)))

    def test_reminders_come_once(self):
        due = brain.Due()
        self.assertEqual(due.look([("a", 90, "old"), ("b", 110, "tea")], 100), [])
        self.assertEqual(due.look([("b", 110, "tea")], 105), [])
        self.assertEqual(due.look([("b", 200, "tea")], 111), ["tea"])
        self.assertEqual(due.look([("b", 200, "tea")], 120), [])

    def test_gifs(self):
        self.assertEqual(brain.take_gif("Yay! [gif: happy dance]"), ("Yay!", "happy dance"))
        self.assertEqual([brain.wanted_gif(each) for each in ("send me a gif of a cat", "!gif cat", "what is a gif?")], ["a cat", "cat", ""])
        listed = {"data": [{"url": "https://evil.example/x"}, {"url": "https://giphy.com/gifs/cat-1"}, {"url": None}]}
        self.assertEqual(brain.gif_in(listed, lambda found: found[0]), "https://giphy.com/gifs/cat-1")
        self.assertEqual(brain.gif_in({"data": "x"}, None), "")

    def test_what_is_switched_is_kept(self):
        path = self.folder / "places.json"
        first = brain.Places(path)
        self.assertEqual((first.kept["web"], first.kept["reminders"], first.kept["morning"]), (True, False, ""))
        first.set("listen", OTHER, True)
        first.change("web", False)
        first.change("morning", "07:30")
        again = brain.Places(path)
        self.assertEqual((again.has("listen", OTHER), again.kept["web"], again.kept["morning"]), (True, False, "07:30"))

    def test_setup_leaves_no_public_links(self):
        setup = load("setup_bot")
        for kept in ({}, {"0": {"oauth2_install_params": {"scopes": ["bot"]}}, "1": {}}, {"0": {}, "1": {}}):
            self.assertEqual(setup.installs({"integration_types_config": kept}), {"0": {}, "1": {}})

    def test_setup_fills_the_template(self):
        setup = load("setup_bot")
        path = self.folder / ".env"
        setup.write_env(path, {"DISCORD_TOKEN": "a=b", "OWNER_ID": "5"})
        found = setup.read_env(path)
        self.assertEqual((found["DISCORD_TOKEN"], found["OWNER_ID"], found["HISTORY_MESSAGES"]), ("a=b", "5", "10"))
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()
