"""The Discord bot: who gets an answer, what is remembered, and long answers. The part that knows Discord is tested when discord.py is there."""

import asyncio
import importlib.util
import json
import stat
import sys
import tempfile
import unittest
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
        self.module = load("bot")
        self.bot = self.module.Bot(brain.Settings.from_env(ENV), self.folder)
        self.bot._connection.user = SimpleNamespace(id=SELF)
        self.asked, self.sent, self.typed, self.says = [], [], 0, "Hello."

        async def model(before, question):
            self.asked.append(([each["content"] for each in before], question))
            if isinstance(self.says, Exception):
                raise self.says
            return self.says

        self.bot.ask_model = model

    def say(self, text, who=OWNER, guild=None, mentions=(), reply_to=None, bot=False, channel=5):
        async def send(answer, **_more):
            self.sent.append(answer)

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
        asyncio.run(self.bot.on_message(SimpleNamespace(author=author, webhook_id=None, content=text, guild=guild, mentions=list(mentions), reference=reference, channel=place, reply=send)))
        return self.sent[before:]

    def test_only_the_owner_and_friends_get_an_answer(self):
        self.assertEqual(self.say("hi"), ["Hello."])
        self.assertEqual(self.say("hi", FRIEND, channel=6), ["Hello."])
        self.assertEqual(self.say("hi", OTHER), [])
        self.assertEqual(self.say("hi", OTHER, guild=1, mentions=[self.bot.user]), [])
        self.assertEqual(self.say("hi", OWNER, bot=True), [])
        self.assertEqual((len(self.asked), self.typed), (2, 2))

    def test_in_a_server_only_when_spoken_to(self):
        self.assertEqual(self.say("hi all", guild=1), [])
        self.assertEqual(self.say("same here", guild=1, reply_to=FRIEND), [])
        self.assertEqual(self.say("and why?", guild=1, reply_to=SELF), ["Hello."])
        self.assertEqual(self.say(f"<@{SELF}> hi", FRIEND, guild=1, mentions=[self.bot.user]), ["Hello."])
        self.assertEqual(self.asked[-1], (["name1: and why?", "Hello."], "name2: hi"))

    def test_the_owner_approves_and_revokes(self):
        self.assertIn("gets answers now", self.say(f"!approve {OTHER}")[0])
        self.assertEqual(self.say("hi", OTHER), ["Hello."])
        self.assertIn("no more answers", self.say(f"!revoke <@{OTHER}>")[0])
        self.assertEqual(self.say("hi", OTHER), [])
        self.assertIn("user ID", self.say("!approve bob")[0])
        self.assertEqual(json.loads(self.file.read_text()), {"approved": [], "revoked": [str(OTHER)]})

    def test_a_friend_cannot_use_commands(self):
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

    def test_when_the_model_does_not_answer(self):
        self.says = self.module.ModelError("status 500: secret details")
        [answer] = self.say("hi")
        self.assertNotIn("secret", answer)
        self.assertEqual(self.bot.memory.before(5), [])

    def test_a_long_answer_comes_in_several_messages(self):
        self.says = "word " * 1000
        self.assertEqual([len(each) <= 2000 for each in self.say("tell me")], [True] * 3)


if __name__ == "__main__":
    unittest.main()
