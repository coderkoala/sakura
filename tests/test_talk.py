"""Talking: what counts as being called, what is read out, how a yes is taken, and the pipe to the program for speech."""

from __future__ import annotations

import json
import math
import contextlib
import io
import os
import re
import struct
import sys
import tempfile
import threading
import time
import unittest
from collections import deque
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from support import make_app

from sakura import alarm, desk, doing, ears, everyday, music, records, rules_cli, said, stopwatch, talk, talk_cli, told
from sakura.contacts import city_today
from sakura.builtins import _resolve_timezone
from sakura.capabilities import CapabilityError
from sakura.cli import build_parser
from sakura.phonebox import board_of
from sakura.config import ConfigError, config_from_dict
from sakura.conversations import MemoryConversationStore
from sakura.context import system_prompt
from sakura.feeds import feed_for
from sakura.gateway import Gateway
from sakura.hotkey import approval_text
from sakura.instant import answer_now
from sakura.jobs import next_time
from sakura.planner import PlanResult
from sakura.proc import CancelToken
from sakura.web import may_be_outdated


class CalledTests(unittest.TestCase):
    def test_whether_an_alarm_is_set(self):
        for text in ("do i have an alarm set", "is my alarm set", "are any alarms set for tomorrow", "when is my alarm"):
            self.assertTrue(everyday.ALARM.fullmatch(text), text)
        for text in ("do i have an alarm clock", "is my alarm too loud"):
            self.assertFalse(everyday.ALARM.fullmatch(text), text)

    def test_her_name_as_the_recogniser_writes_it(self):
        for text, asked in (
            ("Hey Sakura, what is due this week?", "What is due this week?"), ("Okay, Secura. Turn the volume down.", "Turn the volume down."),
            ("Hei Sekira what is due?", "What is due?"), ("Sakura, stop.", "Stop."), ("Hey Sakura.", ""), ("Secura", ""), ("Hey, secure.", ""), ("Hey Sarkora, what is due?", "What is due?"), ("Sakhara", ""), ("Salkora.", ""), ("Sau Cora, stop", "Stop"),
            ("Um, hey Sakura, um, how late is it?", "How late is it?"), ("What is due today, Sakura?", "What is due today"), ("Sakura<unk>45 plus 3", "45 plus 3"),
        ):
            with self.subTest(text):
                self.assertEqual(talk.called(text), asked)

    def test_talk_in_the_room_is_not_for_her(self):
        for text in ("", "Hey Sarah, could you pass me the sugar?", "The cherry trees, called sakura, bloom in spring.", "Soccer is on.", "Hey, soccer!", "Sarkar is late with the budget.", "Hey Sarkar, come here.", "So cure it.", "Sack her.", "Secure the door.",
                     "Security update", "I told Sakura", "He said the security update is ready.", "Hey, second time today", "Sugar?"):
            with self.subTest(text):
                self.assertIsNone(talk.called(text))

    def test_another_name(self):
        self.assertEqual(talk.called("Hey Jarvis, lights", "jarvis"), "Lights")
        self.assertIsNone(talk.called("Hey Sakura, lights", "jarvis"))

    def test_only_a_plain_yes_is_a_yes(self):
        for said in ("Yes.", "Yes, please.", "Okay, do it.", "Go ahead!", "yeah sure"):
            self.assertIs(talk.answer_of(said), True, said)
        for said in ("No.", "No, stop.", "Don't.", "Wait, what?", "Cancel that", "No yes", "Stop"):
            self.assertIs(talk.answer_of(said), False, said)
        for said in ("", "Yes but at ten", "Yesterday", "New shop.", "What?", "Okay so I told him", "Sure it is"):
            self.assertIsNone(talk.answer_of(said), said)

    def test_how_it_should_be_instead(self):
        for said in ("No, at ten.", "Yes, but on Friday.", "No, I said fifteen.", "Actually, make it eleven", "On Thursday.", "Wait, not tomorrow, on Friday", "Sorry, 400", "No, with Asha"):
            self.assertTrue(talk.amends(said), said)
            self.assertIsNot(talk.answer_of(said), True, said)
        for said in ("No.", "No, thanks.", "Yes, please.", "Don't.", "Wait, what?", "No, stop.", "Cancel that", "What?", "Yes, do it", "He went to the shop", ""):
            self.assertFalse(talk.amends(said), said)


class OverATelevisionTests(unittest.TestCase):
    def test_called_in_the_middle(self):
        self.assertEqual(talk.called("It was really something. Hey Sakura, what is due today?"), "What is due today?")
        self.assertEqual(talk.called("The secure. Okay Sekura turn it down"), "Turn it down")
        for other in ("I met Sakura yesterday, she is fine.", "He said hey Sarah, could you pass me the sugar?", "Hey, second time today that the security printer is broken.", "The Sakura trees are nice.", "We planted a Sakura in the garden."):
            self.assertIsNone(talk.called(other), other)


class SpokenTests(unittest.TestCase):
    def test_what_only_the_eye_wants_is_left_out(self):
        for text, said in (
            ("**Bills**\n- Internet, Rs 1,500\n- Water\n", "Bills. Internet, 1,500 rupees. Water."), ("Rain [1][2] at 21°C, 40%", "Rain at 21 degrees, 40 percent."),
            ("See [the page](https://a.example/x?y=1)", "See the page."), ("https://www.ekantipur.com/news/1 has it", "ekantipur.com has it."),
            ("Due 2026-12-30", "Due Wednesday 30 December."), ("At 2026-12-30T19:05:00", "At Wednesday 30 December at 19:05."),
            ("Done\nprovenance: deterministic capability (x.y)", "Done."), ("451.6 GiB free (47% used)", "452 gigabytes free."), ("In /home/me/papers/tax.pdf", "In tax.pdf."),
            ("```\nrm x\n```", "There is code on the screen."), ("| a | b |\n|---|---|\n| 1 | 2 |", "a b. 1 2."), ("नमस्ते।", "नमस्ते।"), ("note 1: The passport is in the drawer\nnotes.txt:9: the passport", "The passport is in the drawer."), ("NPR 450.00 lunch [ 1]", "450 rupees lunch."),
        ):
            with self.subTest(text):
                self.assertEqual(talk.spoken(text), said)

    def test_sentences_and_a_portion(self):
        parts = talk.pieces("One. Two is here. " + "Three goes on and on. " * 20)
        self.assertEqual(parts[:2], ["One.", "Two is here."])
        now, rest = talk.portion(parts)
        self.assertLessEqual(len(" ".join(now).split()), talk.MOST_WORDS)
        self.assertEqual(now + rest, parts)
        long = "word " * 60 + "end."
        self.assertEqual(talk.portion(["Short opening.", long]), (["Short opening.", long], []))

    def test_a_yes_hears_every_value(self):
        said = talk.approval_words({"preview": {"effect": "Move report.pdf"}, "args": {"source": "report.pdf", "target": "/home/me/old (2024)/report.pdf", "force": False}})
        self.assertEqual(said, "Move report.pdf. target: /home/me/old (2024)/report.pdf.")
        said = talk.approval_words({"preview": {"effect": "run 2 steps", "steps": [{"effect": "add milk", "step": "todo.add milk"}, {"effect": "add rice", "step": "todo.add rice"}]}})
        self.assertIn("1: add milk. step: todo.add milk. 2: add rice. step: todo.add rice", said)

    def test_what_the_recogniser_runs_together(self):
        self.assertEqual(talk.tidy("What's$200 in rupees?"), "What's $200 in rupees?")
        self.assertEqual(talk.spoken("Cancelled: Run!. It is over?."), "Cancelled: Run! It is over?")

    def test_an_id_is_not_read_out_where_the_effect_names_the_thing(self):
        effect = "take 'Haircut' on Thursday 31 December, 11:00 to 12:00 out of the calendar"
        for value in ("85c31c6fa2d2", "85c31c6fa2d2@sakura.local", "85c31c6fa2d2@sakura.local#20261231T051500Z"):
            self.assertEqual(talk.approval_words({"capability_id": "calendar.cancel", "preview": {"effect": effect}, "args": {"what": value, "all": True}}), f"{effect}.")
            self.assertIn("85c31c6fa2d2", talk.approval_words({"capability_id": "drafts.delete", "preview": {"effect": "delete a draft"}, "args": {"what": value}}))
        steps = [{"effect": effect, "step": "calendar.cancel what=x"}, {"effect": "note it", "step": "memory.save content=x"}]
        said = talk.approval_words({"capability_id": "plan.run", "preview": {"steps": steps}}, [{"what": "Haircut, Thursday 31 December, 11:00 [85c31c6fa2d2@sakura.local]"}, {"content": "85c31c6fa2d2"}])
        self.assertEqual(said, f"1: {effect}. 2: note it. content: 85c31c6fa2d2.")
        self.assertEqual(talk.spoken("A cake in sight. \U0001F382\u2764\uFE0F"), "A cake in sight.")
        self.assertIn("what: dentist", talk.approval_words({"capability_id": "calendar.cancel", "preview": {"effect": effect}, "args": {"what": "dentist"}}))

    def test_what_is_worked_out_is_not_said_twice(self):
        for tool, effect, args, said in (
            ("reminder.set", "remind you on Tuesday 29 December, 09:00: tea", {"message": "tea", "when": "tomorrow 9am"}, "remind you on Tuesday 29 December, 09:00: tea."),
            ("radio.switch", "turn Wi-Fi on. It is on now", {"kind": "wifi", "on": True}, "turn Wi-Fi on. It is on now."),
            ("focus.quiet", "do not disturb for 1 h 30 min", {"minutes": 90}, "do not disturb for 1 hour 30 minutes."),
            ("reminder.set", "", {"when": "tomorrow 9am"}, "reminder.set. when: tomorrow 9am."),  # without an effect everything is read
            ("some.tool", "do it", {"when": "tomorrow 9am"}, "do it. when: tomorrow 9am."),
        ):
            self.assertEqual(talk.approval_words({"capability_id": tool, "preview": {"effect": effect}, "args": args}), said)

    def test_a_day_is_said_once_and_only_a_foreign_zone(self):
        def said(effect):
            with mock.patch.object(talk, "local_timezone_name", return_value="Asia/Kathmandu"):
                return talk.approval_words({"capability_id": "calendar.add_event", "preview": {"effect": effect}, "args": {}})
        day, other = "Saturday 2 January 2027", "Sunday 3 January 2027"
        self.assertEqual(said(f"add 'Lunch': {day} at 13:00 to {day} at 14:00 (Asia/Kathmandu)"), f"add 'Lunch': {day} at 13:00 to 14:00.")
        self.assertEqual(said(f"add 'Trip': {day} at 13:00 to {other} at 14:00 (Europe/Berlin)"), f"add 'Trip': {day} at 13:00 to {other} at 14:00 (Europe/Berlin).")

    def test_a_number_of_a_record_is_no_count(self):
        self.assertEqual(talk.spoken("log that #4 vitamins was taken", whole=True), "log that number 4, vitamins was taken.")
        self.assertEqual(talk.spoken("change the task #2 Buy a present: due 2027-01-01 -> 2027-01-02 (Saturday)", whole=True).count("Saturday"), 1)
        self.assertIn(" to Saturday 2 January", talk.spoken("due 2027-01-01 -> 2027-01-02 (Saturday)", whole=True))

    def test_the_command_to_go_back_is_not_read_out(self):
        for effect, said in (("move 2 files; they stay in the trash and ?undo restores them", "move 2 files; they stay in the trash. days: 30."), ("sort 6 files; every move can be undone with ?undo", "sort 6 files; every move can be undone. days: 30.")):
            self.assertEqual(talk.approval_words({"capability_id": "some.tool", "preview": {"effect": effect}, "args": {"days": 30}}), said)

    def test_a_number_inside_another_one_is_not_left_out(self):
        for effect, said in (("remind you at 10:00", False), ("note it for 2010", False), ("pay 10.50 rupees", False), ("pay 1,10 rupees", False), ("pay 10 rupees", True), ("pay 10", True), ("pay 10.", True)):
            words = talk.approval_words({"capability_id": "some.tool", "preview": {"effect": effect}, "args": {"amount": "10"}})
            self.assertEqual("amount: 10" not in words, said, words)

    def test_a_file_is_named_in_words(self):
        path = f"{Path.home()}/Documents/old/health insurance 2026.pdf"
        self.assertEqual(talk.approval_words({"capability_id": "files.open", "preview": {"effect": f"open {path} in its program"}, "args": {"path": path}}), "open health insurance 2026.pdf in Documents, old in its program.")
        for outside in ("/etc/hosts", f"{Path.home()}/../other/a.txt"):
            self.assertIn(outside, talk.approval_words({"capability_id": "files.open", "preview": {"effect": "open it"}, "args": {"path": outside}}))

    def test_steps_that_are_only_words(self):
        said = talk.approval_words({"capability_id": "records.add", "preview": {"effect": "add a project Packing", "steps": ["socks", "charger"]}, "args": {"title": "Packing", "steps": ["socks", "charger"]}})
        self.assertIn("add a project Packing", said)
        self.assertIn("socks", said)

    def test_the_fields_of_a_record_are_read_as_words(self):
        said = talk.approval_words({"capability_id": "records.add", "preview": {"effect": "add a gift to your local records"}, "args": {"kind": "gift", "title": "Scarf", "fields": '{"person": "Asha", "tags": ["red", "wool"], "wrapped": false, "price": ""}'}})
        self.assertEqual(said, "add a gift to your local records. title: Scarf. person: Asha. tags: red, wool. wrapped: False. price: empty.")
        for odd in ("[1]", "not json", '{"title": "another"}'):  # nothing is left out, whatever it is
            self.assertIn(odd.strip("[]{}")[:6].strip('"'), talk.approval_words({"capability_id": "records.add", "preview": {"effect": "add it"}, "args": {"title": "Scarf", "fields": odd}}))

    def test_the_model_knows_that_it_is_read_out(self):
        self.assertIn("read out loud", system_prompt("x", model="m", locality="local", cwd="/", aloud=True))
        self.assertNotIn("read out loud", system_prompt("x", model="m", locality="local", cwd="/"))


class Mouth:
    """Ears that hear what a test says. A text is one utterance, None is silence."""

    def __init__(self, *said):
        self.said, self.spoken, self.saying, self.on_event, self.rung = deque(said), [], "", None, 0
        self.during, self.hears_only_others, self.attentive, self.quieter, self.were_for_her, self.music = {}, False, False, 0, [], False

    def expect(self, names):
        self.expected = names

    def quiet_please(self, seconds=8.0):
        self.quieter += 1

    def for_her(self, it_was):
        self.were_for_her.append(it_was)

    def over_music(self):
        return self.music

    def next(self, timeout=None):
        if not self.said:
            raise EOFError
        text = self.said.popleft()
        text, level = text if isinstance(text, tuple) else (text, None)
        return None if text is None else {"event": "heard", "text": text, "began": 9.0, **({"level": level} if level is not None else {})}

    def say(self, pieces, *, wait=True):
        self.spoken.append(" ".join(pieces))
        self.saying = " ".join(pieces)
        whole = True
        for start, heard in self.during.items():
            if self.saying.startswith(start):
                self.on_event({"event": "heard", "text": heard, "began": 0.0})
                whole = bool(self.saying)
        self.saying = ""
        return whole

    def own_voice(self, event):
        return bool(self.saying)

    def hush(self):
        self.saying = ""

    def ring(self):
        self.rung += 1


class Session:
    def __init__(self):
        self.asked, self.aloud = [], True

    def ask(self, text, *, cancel_token=None):
        self.asked.append(text)
        return PlanResult("succeeded", answer=f"Answer to {text}")


class TalkCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)
        self.shown, self.on_screen = [], []

    def talk(self, *said, session=None, aloud=True, **more):
        self.mouth = Mouth(*said)
        return talk.Talk(self.app, self.mouth, aloud=aloud, tell=lambda who, text: self.shown.append((who, text)), decide=lambda payload: self.on_screen.append(payload["capability_id"]) or False,
                         session=session, **more)


class Writing(Session):
    """A model that writes its answer in small pieces. `during` runs once so many of them are written."""

    def __init__(self, text, *, answer=None, status="succeeded", during=None):
        super().__init__()
        self.text, self.answer, self.status, self.during, self.talk, self.wrote, self.kept = text, answer, status, during or {}, None, 0, []
        self.conversation_id, self.history = "x", self

    def append(self, _conversation, role, text, _meta=None):
        self.kept.append((role, text))

    def ask(self, text, *, cancel_token=None):
        self.asked.append(text)
        if len(self.asked) > 1:
            return PlanResult("succeeded", answer=f"Answer to {text}")
        for number, chunk in enumerate(re.findall(r"\S+\s*", self.text)):
            if cancel_token.is_cancelled():
                return PlanResult("cancelled", error="cancelled")
            self.talk._written(chunk)
            self.wrote += 1
            if number in self.during:
                self.talk._said_ahead()
                self.during[number](self.talk)
        return PlanResult(self.status, answer=self.answer or self.text)


class PastTheQuestionTests(TalkCase):
    def test_what_was_done_is_told_past_an_open_question(self):
        for told_ in ("I called the dentist.", "I sent the letter.", "I just met Ram."):
            self.assertTrue(talk.TELLS.match(talk.words(told_)), told_)
        for answer in ("I think so.", "I said ten.", "I would like that."):
            self.assertFalse(talk.TELLS.match(talk.words(answer)), answer)

    def test_a_note_on_something_grows_by_speaking(self):
        """The first sentence for the note was taken for no answer, and was lost."""
        talking = self.talk("The roses need water twice a week.", "Yes.", "Yes.")
        talking._all_mine = True
        self.assertEqual(talking.answer("Start a new note about the garden."), "Noted: Garden: The roses need water twice a week.")
        self.assertEqual(self.mouth.spoken[0], "What shall I write about the garden?")
        self.assertEqual(talking.answer("Add that the gate is broken."), "Noted: Garden: The gate is broken.")
        for text in ("Read me the garden note.", "What do my notes say about the garden?"):
            self.assertEqual(talking.answer(text), "Garden: The roses need water twice a week. The gate is broken.")
        self.assertEqual(self.talk("No.", session=Session()).answer("Make a note about the car."), "All right, no note.")

    def test_all_of_the_reminders_that_were_just_read(self):
        talking = self.talk("Yes.", "Yes.", "No.", session=Session())
        for text in ("Remind me to call Sita tomorrow at 10 am.", "Set an alarm for seven am tomorrow.", "Remind me to eat tomorrow at 1 pm."):
            talking.answer(text)
        talking.answer("What reminders do I have?")
        self.assertIn("Cancelled: Alarm", talking.answer("Turn off the first one."))
        talking.answer("What reminders do I have?")
        asked = len(self.mouth.spoken)
        self.assertEqual(talking.answer("Delete all of them."), "Cancelled, all 2.")
        self.assertRegex(self.mouth.spoken[asked], r"^Cancel all 2: Call Sita, .*; Eat, .*\. Shall I\?$")
        self.assertEqual(talking._coming({"reminder", "alarm"}), [])
        before = len(talking.session.asked)
        talking.answer("Delete all of them.")  # of what?
        self.assertEqual(len(talking.session.asked), before + 1)
        self.assertEqual(talking.answer("Cancel all my reminders."), "No reminder is set.")

    def test_what_he_still_owes(self):
        talking = self.talk(session=Session())
        talking.answer("I lent Bikash 500 rupees.")
        self.assertEqual(talking.answer("How much does he still owe me?"), "Bikash owes you 500 rupees.")
        talking.answer("He paid me back 200.")
        self.assertEqual((talking.answer("What does he owe me now?"), talking.session.asked), ("Bikash owes you 300 rupees.", []))

    def test_a_model_that_works_for_somebody_else(self):
        """Two minutes of silence after "One moment", while another program had the model."""
        for busy, says in ((True, "The language model is busy"), (False, "One moment.")):
            talking = self.talk(session=Session())
            talking._provider = lambda busy=busy: SimpleNamespace(is_busy=lambda: busy, is_asleep=lambda: False)
            talking._ask("Tell me a story.", CancelToken())
            talking._token = token = CancelToken()
            talking._one_moment(token)
            self.assertTrue(self.mouth.spoken[-1].startswith(says))

    def test_good_night(self):
        self.talk("Good night.", session=Session()).converse()
        self.assertEqual(self.mouth.spoken, ["Good night."])

    def test_what_somebody_cannot_do_changes_the_plan(self):
        """She asked "Yes, or no?", and the yes after it was to the plan for the morning."""
        payload = {"capability_id": "plan.run", "preview": {"effect": "add calendar event 'Report': tomorrow at 09:00", "mutates": True}, "args": {}}
        for text in ("I only have time in the afternoon.", "That's too early.", "I can't in the morning.", "The afternoon would be better."):
            talking = self.talk(text, "Yes.", session=Session())
            talking._all_mine, talking._wanted = True, "Yes."
            with mock.patch.object(talk, "by_voice", return_value=(True, [])):
                self.assertIs(talking.approve(payload), False, text)
            self.assertEqual((talking._next, talking._changes, "Report" in talking._wanted), (text, True, True))
        for text in ("I think so.", "I'm not sure.", "I'm sure.", "Too right."):
            self.assertFalse(talk.CONSTRAINT.fullmatch(talk.words(text)), text)

    def test_an_open_question_was_not_declined(self):
        talking = self.talk(session=Session())
        talking._unanswered = ("reminder.set", {}, "Done: remind you: tea.")
        talking.answer("What is the capital of France?")
        self.assertIn(talk.NOT_DECLINED, talking.session.asked[0])
        self.assertFalse(may_be_outdated(talk.NOT_DECLINED))
        self.assertIsNone(feed_for(talk.NOT_DECLINED))
        talking.answer("What do I have tomorrow?")  # this is looked up by its words
        self.assertEqual(talking.session.asked[1], "What do I have tomorrow?")

    def test_goodbye_at_an_open_question(self):
        talking = self.talk("Goodbye.", session=Session())
        talking._all_mine = True
        with mock.patch.object(talk, "by_voice", return_value=(True, [])):
            self.assertFalse(talking.approve({"capability_id": "reminder.set", "preview": {"effect": "remind you", "mutates": True}, "args": {}}))
        self.assertEqual((talking._next, self.mouth.spoken[-1]), ("Goodbye.", "I leave that, then."))

    def test_one_timer_of_two_is_ended_by_its_name(self):
        talking = self.talk(session=Session())
        talking.answer("Set a timer for the washing, forty minutes.")
        talking.answer("Set a timer for the rice, twelve minutes.")
        self.assertEqual(talking.answer("Cancel the washing one."), "The timer for the washing is off.")
        self.assertEqual((talking._timers(), talking.session.asked), (["rice"], []))

    def test_files_that_were_changed(self):
        now = datetime.now().astimezone()
        rows = [{"name": name, "path": name, "at": (now - timedelta(days=days)).isoformat()} for name, days in (("a.txt", 0), ("b.txt", 0), ("c.txt", 1))]
        for text, says in (("which of my files did I change today", "2 files, the newest first: a.txt, b.txt."), ("what files did i edit yesterday", f"One file: c.txt, at {now:%H:%M}.")):
            found = everyday.meant(text, now.date())
            self.assertEqual((found.capability, found.args["folder"], found.say({"items": rows})), ("files.recent", "all", says))
        self.assertIn("No file in", found.say({"items": []}))


class SlowlyTests(TalkCase):
    def test_said_again_slowly_only_this_once(self):
        talking = self.talk(session=Session())
        speeds, say = [], self.mouth.say
        self.mouth.speed = 1.0
        self.mouth.say = lambda pieces, **more: speeds.append(self.mouth.speed) or say(pieces, **more)
        talking.answer("How do you say good morning, how are you in Nepali?")
        said = talking.answer("Say it slower.")
        self.assertIn("शुभ प्रभात, तपाईंलाई कस्तो छ?", said)
        self.assertEqual((speeds[-1], self.mouth.speed, self.app.config.voice_speed), (0.75, 1.0, "normal"))
        self.assertEqual(self.mouth.spoken[-1], self.mouth.spoken[-2])

    def test_somebody_is_tired(self):
        talking = self.talk("Two.", session=Session())
        self.assertEqual(talking.answer("I'm feeling tired today."), "Noted: 2 of five for today.")
        self.assertTrue(self.mouth.spoken[0].startswith("I am sorry to hear that."))
        self.assertEqual(talking.answer("I'm so tired."), "I am sorry to hear that. Be easy on yourself today.")
        self.assertEqual(self.talk("No.", session=Session()).answer("What can you not do?"), talk.LIMITS)
        self.assertEqual(self.talk(session=Session()).answer("I feel a bit sad today."), "I am sorry to hear that. Do you want to tell me about it?")
        self.assertFalse(talk.WORN_OUT.fullmatch("i'm tired of living"))


class AheadTests(TalkCase):
    """She begins with a long answer while the model still writes it."""

    LONG = " ".join(f"The tiger went to valley number {each}, and it was quiet there." for each in range(40))

    def telling(self, session, *said):
        talking = self.talk(*said, session=session)
        session.talk = talking
        return talking

    def test_a_long_answer_begins_before_it_is_written(self):
        begun = []
        session = Writing(self.LONG, during={100: lambda _talk: begun.append(list(self.mouth.spoken))})
        talking = self.telling(session)
        talking.answer("Tell me a story.")
        self.assertEqual(len(begun[0]), 1)
        self.assertTrue(begun[0][0].startswith("The tiger went to valley number 0"))
        self.assertTrue(begun[0][0].endswith(talk.GO_ON))
        self.assertEqual(self.mouth.spoken, begun[0], "and it is said once")
        heard = begun[0][0].removesuffix(talk.GO_ON)
        while talking._rest:
            heard += talking.answer("Go on.").removesuffix(talk.STILL_MORE) + " "
        self.assertEqual(heard.split(), self.LONG.split(), "nothing is left out and nothing comes twice")

    def test_a_short_answer_is_said_as_a_whole(self):
        session = Writing("It is four. That is all.")
        self.telling(session).answer("What is two and two?")
        self.assertEqual(self.mouth.spoken, ["It is four. That is all."])

    def test_what_claims_a_deed_waits_for_the_end(self):
        text = "I've added milk to your shopping list. " + self.LONG
        self.telling(Writing(text)).answer("Order milk and then tell me a story.")
        self.assertEqual(len(self.mouth.spoken), 1)
        self.assertTrue(self.mouth.spoken[0].startswith("Nothing was changed just now."), self.mouth.spoken[0][:80])

    def test_another_end_than_was_written_is_said(self):
        self.telling(Writing(self.LONG, answer="It is four.")).answer("What is two and two?")
        self.assertEqual(self.mouth.spoken[1:], ["It is four."])

    def test_go_on_while_it_is_written_is_not_lost(self):
        kept = []
        session = Writing(self.LONG, during={150: lambda talking: kept.append(talking._beside({"event": "heard", "text": "Go on.", "began": 1.0}))})
        talking = self.telling(session)
        talking._all_mine = True
        talking.answer("Tell me a story.")
        self.assertEqual(kept, [False], "it stays for the one who listens next")

    def test_a_new_question_ends_the_writing(self):
        session = Writing(self.LONG, during={150: lambda talking: talking._beside({"event": "heard", "text": "How old do they get?", "began": 1.0})})
        talking = self.telling(session)
        talking._all_mine = True
        talking.answer_all("Tell me about tigers.")
        self.assertEqual((session.asked, session.wrote), (["Tell me about tigers.", "How old do they get?"], 151))
        self.assertIn("The user broke in here", session.kept[-1][1])
        self.assertEqual(self.mouth.spoken[-1], "Answer to How old do they get?")

    def test_after_a_stop_nothing_is_asked(self):
        waiting = self.app.executor.execute("reminder.set", {"message": "call Ram", "when": "+2h"}, actor="model", source="model")
        payload = self.talk().session.approval_payload(self.app.approvals.get(waiting.approval_id))
        said = []

        def ask(talking):
            said.append(talking.approve(payload))

        session = Writing(self.LONG, during={150: ask})
        talking = self.telling(session, "Yes.")
        self.mouth.during = {"The tiger": "Stop."}
        self.mouth.hears_only_others = talking._all_mine = True
        self.assertEqual(talking.answer("Tell me a story and remind me."), "Stopped.")
        self.assertNotIn("Shall I?", " ".join(self.mouth.spoken))
        self.assertIn(said, ([], [False]))

    def test_stop_ends_both(self):
        session = Writing(self.LONG, during={150: lambda talking: talking._beside({"event": "heard", "text": "Stop.", "began": 1.0})})
        talking = self.telling(session)
        talking._all_mine = True
        self.assertEqual(talking.answer("Tell me a story."), "Stopped.")
        self.assertEqual((session.wrote, len(self.mouth.spoken)), (151, 1))

    def test_a_question_waits_for_her_voice(self):
        waiting = self.app.executor.execute("reminder.set", {"message": "call Ram", "when": "+2h"}, actor="model", source="model")
        order = []

        def ask(talking):
            order.append(talking._ahead.voice.is_alive())
            talking._ask_again = talking.approve(real.approval_payload(self.app.approvals.get(waiting.approval_id)))

        real = self.talk().session
        session = Writing(self.LONG, during={120: ask})
        talking = self.telling(session, "Yes.")
        talking.answer("Tell me a story and remind me.")
        self.assertTrue(talking._ask_again)
        self.assertEqual(order, [False])
        self.assertIn("Shall I?", self.mouth.spoken[1])


class ConversationTests(TalkCase):
    def test_hands_free_drops_what_is_not_for_her(self):
        session = Session()
        with self.assertRaises(EOFError):
            self.talk("Did you hear that?", None, "Hey Sakura, one.", "Nice.", "Hey Sakura.", "Two.", "Three.", "Sakura, stop.", session=session).wait_to_be_called()
        self.assertEqual(session.asked, ["One.", "Two."])
        self.assertNotIn("Did you hear that?", str(self.shown))
        self.assertEqual(self.mouth.spoken, ["Answer to One.", "Yes?", "Answer to Two."])

    def test_a_locked_screen_gets_no_answer(self):
        session = Session()
        with self.assertRaises(EOFError):
            self.talk("Hey Sakura, one.", session=session, is_locked=lambda: True).wait_to_be_called()
        self.assertEqual((session.asked, self.shown, self.mouth.spoken), ([], [], []))

    def test_a_conversation_needs_no_name_and_ends_with_goodbye(self):
        session = Session()
        self.talk("One.", "Sakura, two.", "Goodbye.", "Three.", session=session).converse()
        self.assertEqual(session.asked, ["One.", "Two."])
        self.assertEqual(self.mouth.spoken[-1], "Bye.")
        self.talk("One.", "Two.", session=session).converse(once=True)
        self.assertEqual(session.asked, ["One.", "Two.", "One."])
        self.talk(None, session=session).converse()  # a long silence ends it too

    def test_a_television_is_not_part_of_the_conversation(self):
        session = Session()
        self.talk(("One.", -30.0), ("Buy now, two for one!", -52.0), ("Two.", -36.0), ("Sakura, three.", -55.0), ("Four.", -58.0), "Goodbye.", session=session).converse()
        self.assertEqual(session.asked, ["One.", "Two.", "Three.", "Four."])  # called from the other end of the room, she listens there
        with self.assertRaises(EOFError):  # hands free: anybody may call, and the answer has to come from the same voice
            talking = self.talk(("Did you see that?", -20.0), ("Hey Sakura, one.", -33.0), ("Yes.", -50.0), session=Session())
            talking.wait_to_be_called()
        self.assertEqual(talking._near, -33.0)
        self.mouth.said.extend([("Yes.", -50.0), None])
        self.assertIsNone(talking.hear(0.2))

    def test_a_breath_in_the_middle(self):
        session = Session()
        self.talk("Remind me to…", "call mum.", session=session).converse(once=True)
        self.assertEqual(session.asked, ["Remind me to call mum."])

    def test_she_can_be_interrupted(self):
        for heard, asked in (("Stop.", ["One."]), ("Sakura, two.", ["One.", "Two."]), ("Answer to one", ["One."]), ("So I told her", ["One."])):
            with self.subTest(heard):
                session = Session()
                talking = self.talk("One.", session=session)
                self.mouth.during = {"Answer to One": heard}
                talking.converse(once=True)
                self.assertEqual(session.asked, asked)

    def test_said_while_she_thinks(self):
        for heard, asked, stopped in (("No, it was six thousand.", ["One.", "No, it was six thousand."], True), ("What time is it?", ["One.", "What time is it?"], False), ("I spent forty rupees on tea.", ["One.", "I spent forty rupees on tea."], False),
                                      ("So I told her that it rains", ["One."], False), ("I think so too, really", ["One."], False)):
            with self.subTest(heard):
                session, seen = Session(), []

                def ask(text, cancel_token=None, session=session, seen=seen, heard=heard):
                    session.asked.append(text)
                    if text == "One.":
                        self.mouth.on_event({"event": "heard", "text": heard, "began": 9.0})
                        seen.append(bool(cancel_token.is_cancelled() if callable(cancel_token.is_cancelled) else cancel_token.is_cancelled))
                    return PlanResult("succeeded", answer="Two.")

                session.ask = ask
                talking = self.talk("One.", session=session)
                with mock.patch.object(talking, "_at_once", return_value=None):
                    talking.converse(once=True)
                self.assertEqual(([each.partition("\n")[0] for each in session.asked], seen), (asked, [stopped]))
                self.assertEqual("“One.”" in session.asked[-1], stopped)  # a change comes with what it changes

    def test_her_own_guide_says_nothing_about_the_owner(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name).resolve()
        for folder, text in (("sakura/docs", 'sakura memory add "The spare key is with Asha"'), ("Documents", "The spare key is with Ram")):
            (home / folder).mkdir(parents=True, exist_ok=True)
            (home / folder / "house.md").write_text(text)
        (home / "sakura/src/sakura").mkdir(parents=True)
        (home / "sakura/src/sakura/instant_caps.py").write_text("")
        with mock.patch.object(Path, "home", return_value=home):
            found = self.app.executor.execute("lookup.find", {"query": "spare key"}, actor="user", source="deterministic", ctx=replace(self.app.executor.context(), cwd=str(home)))
        self.assertEqual([each["text"] for each in found.output["results"]], ["The spare key is with Ram"])

    def test_a_restart_is_called_off_in_any_words(self):
        soon, later = (datetime.now(timezone.utc) + timedelta(minutes=each) for each in (1, 60))
        for said, at, agreed, wanted in (
            ("Cancel that.", soon, "", True), ("Stop!", soon, "", True), ("No, no, don't!", soon, "", True), ("Wait.", soon, "", True), ("Leave it on, please.", soon, "", True), ("Don't restart.", soon, "", True),
            ("Cancel that.", later, "power.off", True), ("Never mind.", later, "power.off", True), ("Cancel that.", later, "", False),
            ("Be quiet.", soon, "power.off", False), ("What time is it?", soon, "power.off", False), ("Cancel that.", None, "power.off", False),
        ):
            with self.subTest(said, at=at, agreed=agreed), mock.patch("sakura.talk.planned", return_value=("reboot", at) if at else ("", None)):
                talking = self.talk()
                talking._agreed = agreed
                self.assertIs(talking._keeps_on(said), wanted)
        with mock.patch("sakura.talk.planned", return_value=("reboot", soon)), mock.patch.object(self.app.executor, "execute", return_value=SimpleNamespace(status="succeeded", ok=True, error=None, output={})) as execute:
            self.talk("Cancel that.").converse(once=True)
            self.assertEqual((execute.call_args.args[0], self.mouth.spoken), ("power.stay", ["The computer stays on."]))
            execute.reset_mock()
            hands_free = self.talk("Cancel that.", is_locked=lambda: True)  # without her name
            with self.assertRaises(EOFError):
                hands_free.wait_to_be_called()
            self.assertEqual(execute.call_args.args[0], "power.stay")
            over_her = self.talk()
            self.mouth.saying, self.mouth.hears_only_others = "The computer restarts in one minute. To stop it, say: cancel the shutdown.", True
            self.assertTrue(over_her._meanwhile({"event": "heard", "text": "Cancel the shutdown!", "began": 1.0}))
            self.assertEqual(over_her._next, "Cancel the shutdown.")

    def test_cancel_that_takes_back_what_was_just_done(self):
        session = Session()
        self.talk("Remind me in ten minutes to stretch.", "Cancel that.", "Cancel that.", "Goodbye.", session=session).converse()
        self.assertIn("Undone: remind you", self.mouth.spoken[1])
        self.assertEqual((session.asked, self.app.jobs.list("scheduled"), len(self.mouth.spoken)), ([], [], 3))  # the second one has nothing left to cancel

    def test_her_name_over_music(self):
        for text, asked in (("Aesekura stopped the music.", "Stopped the music."), ("Pay Sakura next song.", "Next song."), ("Hang Sakura, next song.", "Next song."), ("Hesekura, what time is it?", "What time is it?"),
                            ("Asakura is a town in Japan.", None), ("Pay Sarkar the money today.", None), ("Pay a secure amount.", None), ("He secured the door.", None), ("Insecure people talk.", None), ("The sakura blossoms are nice.", None)):
            with self.subTest(text):
                self.assertEqual(talk.called(text), asked)
        answer = SimpleNamespace(status="succeeded", ok=True, error=None, output={"now": {"title": "", "by": ""}})
        with mock.patch.object(self.app.executor, "execute", return_value=answer) as execute:
            for text, action in (("Stopped the music.", "pause"), ("Paused the music.", "pause")):
                self.talk()._at_once(text)
                self.assertEqual(execute.call_args.args[:2], ("player.control", {"action": action}))

    def test_scraps_of_a_song_are_nobody(self):
        talking = self.talk()
        talking._near = -22.0
        for music, level, text, wanted in ((True, -32.0, "Look at the stars.", True), (True, -26.0, "Next song.", False), (True, -32.0, "Hey Sakura, next song.", False), (False, -32.0, "Next song.", False)):
            with self.subTest(text, level=level, music=music):
                self.mouth.music = music
                self.assertIs(talking._far({"event": "heard", "text": text, "level": level}), wanted)

    def test_a_request_that_begins_over_her_yes_is_not_lost(self):
        talking = self.talk(aloud=True)
        self.mouth.hears_only_others, dropped = True, []
        event = {"event": "heard", "text": "Yes. What time is it?", "began": 1.0}
        self.mouth.own_voice = lambda each: True
        self.assertTrue(talking._meanwhile(event))  # hands-free it is for somebody else
        talking.hear = lambda *_: dropped.append(talking._meanwhile(event)) or event["text"]
        self.assertEqual(talking._go_ahead(), "What time is it?")
        self.assertEqual((dropped, talking._all_mine), ([False], False))

    def test_her_own_yes_is_no_part_of_the_request(self):
        for heard, asked in (("Yes. What time is it?", "What time is it?"), ("Yes, what time is it?", "What time is it?"), ("Yes.", "Yes."), ("Yesterday's notes.", "Yesterday's notes.")):
            with self.subTest(heard):
                self.assertEqual(self.talk(heard, aloud=True)._go_ahead(), asked)

    def test_her_name_as_music_left_it_tells_how_loud_the_owner_is(self):
        for said in ("A secura.", "Hey secureth."):
            with self.subTest(said):
                talking = self.talk((said, -22.0))
                self.mouth.music = True
                self.assertEqual(talking.hear(1, anybody=True), said)
                self.assertTrue(talking._far({"event": "heard", "text": "Look at the stars.", "level": -34.0}))

    def test_what_is_left_of_her_name_counts_only_while_music_plays(self):
        for text, asked in (("Pain Sakura next song.", "Next song."), ("Hang secure.", ""), ("Heng Sakura, what is it?", "What is it?"), ("Ninsecura.", ""), ("Hey secureth.", ""), ("Hey Sekuret.", ""), ("A secret.", None), ("The securest way.", None), ("Hey Sekureth, next song.", "Next song."), ("Asa Cura, stop the music.", "Stop the music."),
                            ("Some sugar in the tea.", None), ("Insecure people talk.", None), ("The secure one.", None), ("Is secure enough?", None), ("The soccer game is on.", None), ("Secure the door.", None), ("We secured it.", None)):
            with self.subTest(text):
                self.assertEqual(talk.called(text) if talk.called(text) is not None else talk.called_over_music(text), asked)
        for music, asked in ((True, 1), (False, 0)):
            talking = self.talk("Heng Sakura, how are you?", "Nice day.")
            self.mouth.music = music
            with mock.patch.object(talking, "answer_all") as answer_all, self.assertRaises(EOFError):
                talking.wait_to_be_called()
            self.assertEqual((answer_all.call_count, self.mouth.were_for_her), (asked, [music, False]))

    def test_music_is_played_without_a_question(self):
        song = music.Song(Path("/m/Yellow.mp3"), "Yellow", "Coldplay")

        def find(ctx, what):
            if what == "music" or "yellow" in what:
                return [song]
            raise CapabilityError(f"no song in Music fits {what!r}")

        for said, players, wanted in (("Play some music.", [], "player.play"), ("Play Yellow by Coldplay.", ["vlc"], "player.play"), ("Now play yellow.", ["vlc"], "player.play"), ("Play the music.", [], "player.play"), ("Play the music.", ["vlc"], "player.control"),
                                      ("Play the next song.", ["vlc"], "player.control"), ("Play the film about Everest.", [], None), ("Play chess with me.", [], None), ("Play them.", [], None)):
            answer = SimpleNamespace(status="succeeded", ok=True, error=None, output={"count": 1, "first": song.name, "now": {"title": "Sparks", "by": "Coldplay"}})
            now = self.app.registry.get("player.now")
            with self.subTest(said, players=players), mock.patch("sakura.music.find", lambda ctx, what: find(ctx, "music" if what == "some music" else what)), mock.patch.object(type(now), "run", lambda cap, ctx, args: {"players": players}), \
                    mock.patch.object(type(now), "preview", lambda cap, args, ctx: find(ctx, "music" if args["what"] == "some music" else args["what"])), mock.patch.object(self.app.executor, "execute", return_value=answer) as execute:
                done = self.talk()._at_once(said)
                self.assertEqual(execute.call_args.args[0] if execute.called else None, wanted)
                if wanted == "player.play":
                    self.assertEqual(done, "Playing Yellow by Coldplay.")
                if "next" in said:
                    self.assertEqual(done, "Sparks by Coldplay.")

    def test_a_screenshot_can_be_talked_about(self):
        file = "/home/me/Pictures/Screenshots/Sakura 1.png"
        session = Session()
        session.history, session.conversation_id = MemoryConversationStore(), "c"
        with mock.patch.object(self.app.executor, "execute", return_value=SimpleNamespace(status="succeeded", ok=True, error=None, output={"file": file})):
            self.talk("Take a screenshot.", session=session).converse(once=True)
        self.assertEqual(self.mouth.spoken, ["The picture is in Pictures, Screenshots."])
        self.assertIn(file, str(session.history.recent("c", limit=5) if hasattr(session.history, "recent") else vars(session.history)))

    def test_what_begins_over_her_last_word_is_heard_like_anything_else(self):
        talking = self.talk()
        self.mouth.own_voice, self.mouth.hears_only_others = lambda event: True, True  # it began before she ended; she is silent now
        for text, all_mine, kept in (("Hey Sakura, what is due today?", False, False), ("Hey Sakura.", False, False), ("What is due today?", True, False), ("And that was the news.", False, True)):
            talking._all_mine = all_mine
            self.assertIs(talking._meanwhile({"event": "heard", "text": text, "began": 1.0}), kept, text)
            self.assertIsNone(talking._next, text)

    def test_her_name_is_cut_short_over_her_own_voice(self):
        talking = self.talk()
        self.mouth.hears_only_others = True
        for text, wanted in (("Sura, what's on my list?", "What's on my list?"), ("Hey yura, what's on my list?", "What's on my list?"), ("Laura, what's on my list?", None), ("Sure, what's on my list?", None), ("Sura what's on my list?", None)):
            talking._next, self.mouth.saying = None, "Nothing is planned for today."
            talking._meanwhile({"event": "heard", "text": text, "began": 1.0})
            self.assertEqual(talking._next, wanted, text)
        self.mouth.saying = ""  # in a silent room her whole name is needed
        self.assertIsNone(talk.called("Sura, what's on my list?"))

    def test_nothing_that_is_said_while_she_thinks_is_lost(self):
        session = Session()

        def ask(text, cancel_token=None):
            session.asked.append(text)
            if text == "One.":
                for heard in ("I spent forty rupees on tea.", "What time is it?", "He gave me back two hundred."):
                    self.mouth.on_event({"event": "heard", "text": heard, "began": 9.0})
            return PlanResult("succeeded", answer="Two.")

        session.ask = ask
        talking = self.talk("One.", session=session)
        with mock.patch.object(talking, "_at_once", return_value=None):
            talking.converse(once=True)
        self.assertEqual(session.asked, ["One.", "I spent forty rupees on tea.", "What time is it?", "He gave me back two hundred."])

    def test_in_a_conversation_her_name_is_not_needed_to_interrupt(self):
        for only_others, asked in ((True, ["One.", "No, I meant Friday."]), (False, ["One."])):
            session = Session()
            talking = self.talk("One.", session=session)
            self.mouth.hears_only_others, self.mouth.during = only_others, {"Answer to One": "No, I meant Friday."}
            talking.converse(once=True)
            self.assertEqual(session.asked, asked)

    def model_that_starts(self, ok, *, health=(False, True)):
        session, states = Session(), deque(health)
        session.ask = lambda text, cancel_token=None: session.asked.append(text) or (
            PlanResult("succeeded", answer="Two.") if len(session.asked) > 1 else PlanResult("model_unavailable", error="connection refused", model_start={"attempted": True, "ok": ok}))
        provider = mock.Mock()
        provider.health.side_effect = lambda: mock.Mock(ok=states.popleft() if states else True)
        return session, provider

    def test_a_model_that_has_to_start_is_waited_for(self):
        session, provider = self.model_that_starts(True)
        talking = self.talk("What is one and one?", "Goodbye.", session=session)
        with mock.patch.object(talking, "_provider", return_value=provider):
            talking.converse()
        self.assertEqual((session.asked, provider.health.call_count), (["What is one and one?"] * 2, 2))
        self.assertIn("I am starting it", self.mouth.spoken[0])
        self.assertEqual(self.mouth.spoken[1], "Two.")

    def test_one_lost_connection_to_a_healthy_model_is_not_told(self):
        session, provider = self.model_that_starts(False, health=(True,))
        talking = self.talk("What is one and one?", "Goodbye.", session=session)
        with mock.patch.object(talking, "_provider", return_value=provider):
            talking.converse()
        self.assertEqual((len(session.asked), self.mouth.spoken[0]), (2, "Two."))

    def test_a_model_that_cannot_start_is_said_in_plain_words(self):
        session, provider = self.model_that_starts(False)
        talking = self.talk("What is one and one?", "Goodbye.", session=session)
        with mock.patch.object(talking, "_provider", return_value=provider):
            talking.converse()
        self.assertEqual((len(session.asked), self.mouth.spoken[0]), (1, talk.WITHOUT_A_MODEL["model_unavailable"]))
        session.ask = lambda text, cancel_token=None: PlanResult("model_verification_failed", error="file missing " * 20)
        self.talk("One?", "Goodbye.", session=session).converse()
        self.assertIn("not installed", self.mouth.spoken[0])
        self.assertIn("connection refused", str(self.shown))  # the reason is there to read

    def test_a_sleeping_model_wakes_while_somebody_speaks(self):
        talking, loaded = self.talk(), []
        for asleep, mine in ((True, False), (False, True), (True, True)):
            talking._all_mine = mine
            talking._loads = lambda: loaded.append(1)
            with mock.patch.object(talking, "_provider", return_value=mock.Mock(is_asleep=lambda: asleep)):
                self.assertFalse(talking._meanwhile({"event": "speech", "began": 1.0}))
                if talking._waking:
                    talking._waking.join(5)
        self.assertEqual(loaded, [1])

    def test_the_question_itself_waits_until_the_model_is_awake(self):
        """ "Sakura, what is ..." in one go: nobody was heard before that."""
        order, session = [], Session()
        ask = session.ask
        session.ask = lambda *args, **more: order.append("asked") or ask(*args, **more)
        with mock.patch.object(talk.Talk, "_provider", return_value=mock.Mock(is_asleep=lambda: True)), mock.patch.object(self.app.planner, "preload", return_value=lambda: time.sleep(0.2) or order.append("awake")):
            self.talk("Why is the sky blue?", session=session).converse(once=True)
        self.assertEqual(order, ["awake", "asked"])

    def test_a_lookup_does_not_wait_for_a_sleeping_model(self):
        for text in ("What is due this week?", "What do you show me every morning?", "What do I have tomorrow?"):
            order, session, awake = [], Session(), threading.Event()
            ask = session.ask
            session.ask = lambda *args, **more: order.append("asked") or ask(*args, **more)  # noqa: B023
            with mock.patch.object(talk.Talk, "_provider", return_value=mock.Mock(is_asleep=lambda: True)), mock.patch.object(self.app.planner, "preload", return_value=lambda: awake.wait(5) and order.append("awake")):  # noqa: B023
                talking = self.talk(text, session=session)
                talking.converse(once=True)
                awake.set()
                if talking._waking:
                    talking._waking.join(5)
            self.assertEqual(order[0], "asked", text)

    def test_a_no_after_something_done_at_once_takes_it_back(self):
        session = Session()
        talking = self.talk("Remind me to send the invoice tomorrow at noon.", "No.", "No.", "Goodbye.", session=session)
        talking.converse()
        self.assertTrue(self.mouth.spoken[1].startswith("Undone"), self.mouth.spoken)
        self.assertEqual(self.app.jobs.list("scheduled"), [])
        self.assertEqual(session.asked, ["No."])  # the second one is about nothing that was just done

    def test_a_yes_after_something_done_at_once_does_not_do_it_again(self):
        session = Session()
        self.talk("Remind me to send the invoice tomorrow at noon.", "Yes.", "Undo that.", "Goodbye.", session=session).converse()
        self.assertEqual(self.mouth.spoken[1], "It is done already.")
        self.assertTrue(self.mouth.spoken[2].startswith("Undone"), self.mouth.spoken)
        self.assertEqual((self.app.jobs.list("scheduled"), session.asked), ([], []))

    def test_a_fault_in_one_answer_does_not_end_the_conversation(self):
        session = Session()
        real = session.ask
        session.ask = lambda text, cancel_token=None: {}["gone"] if text == "One." else real(text)
        self.talk("One.", "Two.", "Goodbye.", session=session).converse()
        self.assertEqual((self.mouth.spoken[0][:33], self.mouth.spoken[1]), ("Something went wrong inside me, a", "Answer to Two."))
        self.assertIn("KeyError", str(self.shown))

    def test_again_and_go_on(self):
        session = Session()
        session.ask = lambda text, cancel_token=None: PlanResult("succeeded", answer="This is a sentence of seven words. " * 20)
        talking = self.talk("One.", "Say that again.", "Go on.", "Goodbye.", session=session)
        talking.converse()
        first, again, more, _bye = self.mouth.spoken
        self.assertTrue(first.endswith("Say go on, and I read it."))
        self.assertEqual(first, again)
        self.assertTrue(more.startswith("This is a sentence"))

    def test_short_things_are_read_in_a_row(self):
        self.assertEqual(talk.in_a_row("Shopping:\n- bread\n- salt\n- rice flour\nThat is all"), "Shopping: bread, salt and rice flour.\nThat is all")
        for text in ("- one\n- two", "- a longer line of a list\n- another line of a list\n- a third line of it", "- 9:30, call\n- 10:30, lunch\n- 11:30, gym", "No list."):
            self.assertEqual(talk.in_a_row(text), text)
        session = Session()
        session.ask = lambda text, cancel_token=None: PlanResult("succeeded", answer="Shopping:\n" + "\n".join(f"- {each}" for each in "bread salt tea soap rice eggs".split()))
        self.talk("One.", "Goodbye.", session=session).converse()
        self.assertEqual(self.mouth.spoken[0], "Shopping: bread, salt, tea, soap, rice and eggs.")

    def test_a_week_is_told_to_its_end(self):
        session = Session()
        week = "Monday 28 December: free\nTuesday 29 December:\n  18:00 Gym\nWednesday 30 December:\n  10:00 Dentist\n  15:00 Call with Asha\nThursday 31 December to Sunday 3 January: free"
        session.ask = lambda text, cancel_token=None: PlanResult("succeeded", answer=week)
        self.talk("One.", "Goodbye.", session=session).converse()
        self.assertTrue(self.mouth.spoken[0].endswith("Thursday 31 December to Sunday 3 January: free."), self.mouth.spoken[0])

    def test_what_points_at_something_is_not_put_on_a_list(self):
        for text in ("Add what I'm missing to the shopping list", "Put that on my shopping list", "Add the rest to the shopping list"):
            self.assertIsNone(said.for_a_list(text), text)
        self.assertEqual(said.for_a_list("Add salt and tea to the shopping list"), ("shopping", ["salt", "tea"]))

    def test_a_listing_is_begun_and_not_recited(self):
        session = Session()
        session.ask = lambda text, cancel_token=None: PlanResult("succeeded", answer="\n".join(f"- item {number} of the things to do" for number in range(1, 9)))
        self.talk("One.", "Go on.", "Goodbye.", session=session).converse()
        self.assertEqual(self.mouth.spoken[0], "item 1 of the things to do. item 2 of the things to do. item 3 of the things to do. The rest is on the screen. Say go on, and I read it.")
        self.assertTrue(self.mouth.spoken[1].startswith("item 4 of"))

    def test_a_long_error_is_for_the_screen(self):
        session = Session()
        session.ask = lambda text, cancel_token=None: PlanResult("failed", error="broken " * 40)
        self.talk("One.", session=session).converse(once=True)
        self.assertEqual(self.mouth.spoken, ["That did not work. The reason is on the screen."])

    def test_without_a_voice_nothing_is_said(self):
        self.talk("One.", "Goodbye.", session=Session(), aloud=False).converse()
        self.assertEqual(self.mouth.spoken, [])
        self.assertIn(("sakura", "Answer to One."), self.shown)

    def test_one_moment(self):
        session, said = Session(), threading.Event()
        talking = self.talk("One.", session=session, patience=0.01)
        real = self.mouth.say
        self.mouth.say = lambda pieces, wait=True: (real(pieces), said.set())[0]
        session.ask = lambda text, cancel_token=None: said.wait(5) and PlanResult("succeeded", answer="Here.")
        talking.converse(once=True)
        self.assertEqual(self.mouth.spoken, ["One moment.", "Here."])


class AtOnceTests(TalkCase):
    def test_a_task_is_noted_told_and_finished(self):
        """It took two questions before: whether to note it, and then the exact record."""
        session = Session()
        self.talk("I need to renew my passport by the end of January.", "What do I still have to do?", "I've renewed my passport.", "What do I still have to do?", "Undo that.", "Yes.", "Goodbye.", session=session).converse()
        self.assertEqual(session.asked, ["What do I still have to do?"] * 2)  # the session has the answer to that, see test_everyday
        self.assertEqual([each["closed_at"] for each in self.app.records.list("task")], [None])
        said = " ".join(self.mouth.spoken)
        self.assertIn("Noted as a task: renew my passport, by ", said)
        self.assertIn("Done: renew my passport.", said)
        self.assertIn("The last change was", said)  # a question came between: she asks first

    def test_timers(self):
        for said, minutes in (("Set a timer for ten minutes.", 10), ("Start a timer for 25 minutes", 25), ("Timer for an hour.", 60), ("Set a 5 minute timer, please", 5), ("Set a timer for half an hour", 30),
                              ("Set a timer.", None), ("Set a timer for zero minutes", None), ("Set a timer for a few minutes", None), ("What is a timer for?", None)):
            with self.subTest(said):
                self.assertEqual(talk.timer(said), minutes)
        session = Session()
        self.talk("Set a timer for ten minutes.", session=session).converse(once=True)
        self.assertEqual(session.asked, [])
        self.assertEqual([each["payload"]["message"] for each in self.app.jobs.list("scheduled")], ["The timer for 10 minutes is over"])
        self.assertEqual(self.mouth.spoken, ["A timer for 10 minutes, from now."])

    def test_keys_that_can_be_said(self):
        for said, wanted in (("Pause the music.", ("player.control", {"action": "pause"})), ("Next song, please.", ("player.control", {"action": "next"})), ("Turn the volume down to 30%.", ("sound.set_volume", {"percent": 30})),
                             ("Set the volume to forty-five per cent, please.", ("sound.set_volume", {"percent": 45})), ("Volume 40", ("sound.set_volume", {"percent": 40})),
                             ("Can you turn the volume down a little?", ("sound.step", {"direction": "down"})), ("Make it a bit louder.", ("sound.step", {"direction": "up"})),
                             ("Brightness to seventy percent.", ("screen.set_brightness", {"percent": 70})), ("Turn it up.", ("sound.step", {"direction": "up"})), ("Mute the sound.", ("sound.mute", {"muted": True})), ("Lock the screen!", ("screen.lock", {}))):
            with self.subTest(said), mock.patch.object(self.app.executor, "execute", return_value=SimpleNamespace(status="succeeded", ok=True, error=None, output={"now": {"title": "", "by": ""}})) as execute:
                session = Session()
                self.talk(said, session=session).converse(once=True)
                self.assertEqual((execute.call_args.args[:2], session.asked), (wanted, []))
                self.assertEqual(self.mouth.spoken, [f"{'Volume' if wanted[0] == 'sound.set_volume' else 'Brightness'} {wanted[1]['percent']} percent." if "percent" in wanted[1] else "Done."])

    def test_opening_a_program_by_its_name(self):
        def preview(args, ctx):
            if args["program"] != "firefox":
                raise CapabilityError("no such program")
            return {"effect": "open Firefox"}

        real = self.app.registry.get("programs.open")
        for said, asked in (("Open Firefox.", []), ("Please open the letter from the bank.", ["Please open the letter from the bank."])):
            with self.subTest(said), mock.patch.object(type(real), "preview", lambda _self, args, ctx: preview(args, ctx)), \
                    mock.patch.object(self.app.executor, "execute", return_value=SimpleNamespace(status="succeeded", ok=True, error=None)) as execute:
                session = Session()
                self.talk(said, session=session).converse(once=True)
                self.assertEqual((session.asked, execute.called), (asked, not asked))

    def test_plain_requests_need_no_model_and_undo_that_takes_them_back(self):
        session = Session()
        self.talk("I spent four hundred and fifty rupees on lunch.", "Undo that.", "Add milk, eggs and bread to my shopping list.", "Undo that.", "Remind me in twenty minutes to take the rice off.", "Undo it please.", "Goodbye.", session=session).converse()
        self.assertEqual(session.asked, [])
        heard = self.mouth.spoken
        self.assertEqual(heard[0], "Noted: 450 rupees for lunch.")
        self.assertIn("Undone: note 450 rupees for lunch", heard[1])
        self.assertEqual(heard[2], "Milk, eggs and bread are on your Shopping list.")
        self.assertIn("Undone: put milk on Shopping", heard[3])
        self.assertRegex(heard[4], r"I will remind you (today|tomorrow) at .+: Take the rice off\.")
        self.assertIn("Undone: remind you on", heard[5])
        self.assertEqual(self.app.captures.expenses(), [])
        self.assertEqual(self.app.jobs.list("scheduled"), [])
        self.assertFalse(board_of(self.app, "Shopping"))

    def test_two_expenses_in_one_sentence_and_back(self):
        kept = lambda: self.app.db.conn.execute("SELECT count(*) FROM expenses").fetchone()[0]
        self.talk("I paid 1200 for electricity and 800 for internet.", session=(session := Session())).converse(once=True)
        self.assertEqual((self.mouth.spoken[-1], kept(), session.asked), ("Noted: 1200 rupees for electricity and 800 rupees for internet.", 2, []))
        self.talk("I paid 90 for a bus and 60 for tea.", "Undo that.", "Goodbye.", session=session).converse()
        self.assertEqual((kept(), session.asked), (2, []))

    def test_stop_as_it_is_heard_in_noise(self):
        for heard in ("Stop.", "Stop it.", "Stopping.", "Stop now."):
            self.assertTrue(talk.STOP.fullmatch(talk.words(heard)), heard)
        for heard in ("Jez.", "Yast.", "Yes but not now."):  # a yes is never guessed
            self.assertIsNone(talk.answer_of(heard), heard)

    def test_a_heading_is_not_the_last_thing_said(self):
        talking = self.talk()
        talking.say("Sunday:\n  18:00 Shopping\nMonday:\n  11:00 Dentist\n  13:00 Lunch\nTuesday:\n  14:30 Tea")
        self.assertEqual(self.mouth.spoken[-1].partition(" The rest")[0], "Sunday: 18:00 Shopping. Monday: 11:00 Dentist.")

    def test_seven_am_as_it_is_heard(self):
        self.assertEqual(talk.tidy("Gym on Monday at 7 um."), "Gym on Monday at 7 am.")

    def test_another_year_is_said(self):
        year = datetime.now().year
        self.assertIn(f"March {year + 2}", talk.spoken(f"It expires {year + 2}-03-01."))
        self.assertNotIn(str(year), talk.spoken(f"It is on {datetime.now():%Y-%m-%d}."))
        self.assertEqual(said.reminder("Remind me every weekday at 9 am to stretch.")["every"], "weekday")

    def test_a_meeting_and_a_mail_about_it_with_one_spoken_yes(self):
        day = f"{datetime.now() + timedelta(days=3):%Y-%m-%d}"
        body = "Dear Hari,\n\nI would like to meet you. " + "We have a good deal to talk about, and I have written all of it down for you. " * 4 + "\n\nBest regards"
        steps = [f"calendar.add_event summary='Meeting with Hari' start={day}T15:00 end={day}T16:00", f'drafts.write to=hari@example.org subject="Our meeting" body="{body}"']

        def ask():
            return self.app.executor.execute("plan.run", {"steps": steps}, actor="model", source="model", ctx=self.app.executor.context())

        asked = ask()
        self.assertEqual(asked.status, "approval_required", asked.error)
        payload = {**self.app.approvals.get(asked.approval_id), "approval_id": asked.approval_id}
        self.assertNotIn("\n", payload["preview"]["steps"][1]["step"], "a line break could look like one more step")
        talking = self.talk("Yes.")
        self.assertIs(talking.approve(payload), True)
        said = " ".join(self.mouth.spoken)
        self.assertEqual((self.on_screen, "Best regards" in said, said.count("good deal"), said.index("Our meeting") < said.index("Dear Hari")), ([], True, 4, True))
        self.app.approvals.approve(asked.approval_id, asked.args_digest)
        done = self.app.executor.execute("plan.run", {"steps": steps}, actor="model", source="model", approval_id=asked.approval_id, ctx=self.app.executor.context())
        self.assertEqual(done.status, "succeeded", done.error)
        self.assertEqual(self.app.drafts.list()[0]["body"].count("\n\n"), 2, "the mail keeps its paragraphs")
        self.assertIn("in the calendar already", ask().error)

    def test_the_mail_names_the_day_of_the_meeting(self):
        today = date(2026, 12, 28)
        event = "calendar.add_event start=2027-01-01T15:00 end=2027-01-01T16:00 'summary=Meeting with Hari'"
        for body, wrong in (("Next Friday, 8 January 2027, at 15:00", True), ("On January 8th at three", True), ("Friday, 1 January 2027", False), ("on the 1st of January, and not 8 January", False), ("Next Friday at three", False)):
            self.assertEqual(bool(said.mail_names_another_day({"steps": [event, f"drafts.write to=Hari 'body={body}'"]}, today)), wrong, body)
        self.assertIn("Friday 2027-01-01", said.mail_names_another_day({"steps": [event, "drafts.write 'body=On 8 January'"]}, today))
        self.assertEqual(said.mail_names_another_day({"steps": ["drafts.write 'body=On 8 January'"]}, today), "")
        self.assertEqual(said.mail_names_another_day({"what": "x"}, today), "")

    def test_the_day_that_is_meant(self):
        monday = date(2026, 12, 28)
        for text, day in (("Meet Hari next Friday at three.", "2027-01-01"), ("Dentist on Monday.", "2027-01-04"), ("What is on Tuesday?", "2026-12-29")):
            self.assertIn(day, said.the_day_meant(text, monday), text)
        for text in ("What did I spend last Friday?", "Wake me every Monday.", "Not on Friday though.", "Friday or Saturday?", "Friday in two weeks.", "Is Friday's meeting on?", "Hello."):
            self.assertEqual(said.the_day_meant(text, monday), "", text)

    def test_a_bit_darker(self):
        for text, up in (("Turn the brightness down a bit.", False), ("Turn up the brightness.", True), ("Make the screen a bit brighter, please.", True), ("Dim the screen.", False), ("Make it darker.", False)):
            match = talk.BRIGHTER.fullmatch(talk.words(text))
            self.assertIsNotNone(match, text)
            self.assertEqual(bool(match["up"] or match["up2"] or match["up3"]), up, text)
        for text in ("Turn the music down.", "Make the text darker.", "Turn the brightness to forty."):
            self.assertIsNone(talk.BRIGHTER.fullmatch(talk.words(text)), text)
        talking = self.talk()
        for now, text, percent in ((50, "Dim the screen.", 35), (10, "Dim the screen.", 5), (95, "Turn up the brightness.", 100)):
            seen = mock.Mock(ok=True, output={"displays": [{"internal": False, "percent": 70}, {"internal": True, "percent": now}]})
            with mock.patch.object(self.app.executor, "execute", return_value=seen):
                self.assertEqual(talking._brighter(text), ("screen.set_brightness", {"percent": percent}))
        with mock.patch.object(self.app.executor, "execute", return_value=mock.Mock(ok=False, output=None)):
            self.assertIsNone(talking._brighter("Dim the screen."), "the model says what is in the way")

    def test_sums_need_no_model(self):
        for text, wanted in (("What's fifteen percent of 2400?", "360"), ("What is twelve times thirty-four?", "408"), ("What is one hundred and twenty divided by eight?", "15"), ("What's fifteen per cent of two thousand?", "300")):
            answered = answer_now(self.app, text)
            self.assertIn(wanted, answered.answer if answered else "", text)
        for text in ("What is love times two?", "What is 9/11?", "What is half of it plus one?", "What is seven plus or minus two?"):
            self.assertIsNone(everyday._sum(text), text)
        self.assertEqual(ears.for_the_voice("It is -5, for 2-3 days."), "It is minus 5, for 2-3 days.")

    def test_trying_the_microphone(self):
        class Room:
            def __init__(self, *events):
                self.events = list(events)

            def next(self, timeout=None):
                return self.events.pop(0) if self.events else None

        def tried(*events):
            with redirect_stdout(io.StringIO()) as out:
                talk_cli._try(Room(*events))
            return out.getvalue()

        def heard(text, level=-24.0):
            return {"event": "heard", "text": text, "level": level}

        well = ("Remind me in 20 minutes to call home.", "Set the volume to 30%.", "I spent 450 rupees on lunch.", "What do I have tomorrow?", "Wake me up at seven in the morning.", "Yes, please.")
        self.assertIn("I understood 35 of 35 words.\nThat is good enough", tried(*map(heard, well)))
        self.assertIn("very quietly", tried(*(heard(each, -52.0) for each in well)))
        self.assertIn("Nothing arrived at all", tried())
        self.assertIn("not enough to rely on", tried(*(heard(each) for each in ("He made me.", "Coal.", "Steam.", "Vudu.", "Work.", "Split."))))
        self.assertIn("I heard: Remind me in 20 minutes to call home.   ✓", tried(heard("Remind me in"), heard("20 minutes to call home.")))
        self.assertEqual((self.app.jobs.list("scheduled"), self.app.captures.expenses()), ([], []))
        self.assertTrue(build_parser().parse_args(["talk", "--try"]).tryout)

    def test_slips_with_one_meaning(self):
        for heard, meant in (("What do I have to morrow?", "What do I have tomorrow?"), ("It spent 450 rupees on lunch.", "I spent 450 rupees on lunch."), ("I spent 400 and 60 rupees on lunch.", "I spent 460 rupees on lunch."),
                             ("Search volume to 30%.", "Set volume to 30%."), ("Such a timer for ten minutes.", "Set a timer for ten minutes."), ("Look the screen in five minutes.", "Lock the screen in five minutes."),
                             ("Lock your skin in 5 minutes.", "Lock screen in 5 minutes.")):
            self.assertEqual(talk.tidy(heard), meant)
        for plain in ("He spent 450 rupees on lunch.", "Look at the screen.", "Search the volume of the sphere.", "I paid 400 for food and 60 rupees for tea.", "Look for my skin cream.", "It spent the night outside."):
            self.assertEqual(talk.tidy(plain), plain)
        self.assertEqual(talk.level(talk.tidy("Search volume to 30%.")), ("sound.set_volume", {"percent": 30}))
        self.assertEqual(said.later(talk.tidy("Lock your skin in 5 minutes."))["what"], "lock")

    def test_and_do_that_is_undo_only_after_something_was_done(self):
        session = Session()
        self.talk("Remind me to send the invoice tomorrow at noon.", "And do that.", "And do that.", "Goodbye.", session=session).converse()
        self.assertTrue(self.mouth.spoken[1].startswith("Undone"), self.mouth.spoken)
        self.assertEqual(session.asked, ["And do that."])

    def test_a_new_request_during_a_question_is_not_lost(self):
        for text in ("Lock the screen in two minutes.", "Turn the volume down.", "Schedule a call with Ram.", "Wake me up at six."):
            self.assertTrue(talk.REQUESTS.match(talk.words(text)), text)

    def test_a_long_plan_without_a_letter_is_for_the_screen(self):
        steps = [f"todo.board_add name=Shopping what='something number {number} that has a rather long name to it'" for number in range(9)]
        asked = self.app.executor.execute("plan.run", {"steps": steps}, actor="model", source="model", ctx=self.app.executor.context())
        self.talk("Yes.").approve({**self.app.approvals.get(asked.approval_id), "approval_id": asked.approval_id})
        self.assertEqual(self.on_screen, ["plan.run"])

    def test_days_and_later_in_plain_words(self):
        for text, every in (("Wake me up every weekday except Friday at 7 am.", "mon,tue,wed,thu"), ("Wake me up every Monday and Thursday at 7 am.", "mon,thu"), ("Wake me up every day but not on Saturday or Sunday at 7 am.", "mon,tue,wed,thu,fri")):
            self.assertEqual((said.alarm(text) or {}).get("every"), every, text)
        for text, what in (("Lock the screen in five minutes.", "lock"), ("Block the screen in 50 minutes.", "lock"), ("Knock the screen in two minutes.", "lock"), ("Stop the music in half an hour.", "pause"), ("Mute the sound at 11 pm.", "mute"), ("Put the computer to sleep in twenty minutes.", "sleep")):
            self.assertEqual((said.later(text) or {}).get("what"), what, text)
        for text in ("Lock the screen.", "Stop the music in the kitchen.", "Lock the screen in five minutes and call Ram.", "Shut down the computer in an hour."):
            self.assertIsNone(said.later(text), text)

    def test_what_is_said_at_once_is_known_to_the_model(self):
        session = Session()
        session.history, session.conversation_id = MemoryConversationStore(), "c"
        with mock.patch.object(self.app.executor, "execute", return_value=mock.Mock(status="succeeded", ok=True)):
            self.talk("Set the volume to thirty percent.", "Goodbye.", session=session).converse()
        kept = [(each["role"], each["content"]) for each in session.history.get_messages("c")]
        self.assertEqual(kept, [("user", "Set the volume to thirty percent."), ("assistant", "Volume 30 percent.")])

    def test_a_timer_knows_what_it_is_for(self):
        session = Session()
        talking = self.talk("Set a timer for twenty five minutes for the dal.", "And another one for ten minutes for the rice.", "How long does the rice still need?", "How much longer for the dal?", "How long do eggs need?", "Goodbye.", session=session)
        talking.converse()
        self.assertEqual(sorted(each["payload"]["message"] for each in self.app.jobs.list("scheduled")), ["The timer for the dal is over", "The timer for the rice is over"])
        self.assertEqual(session.asked, ["How long do eggs need?"])
        for text, wanted in (("Set a timer for ten minutes", (10, "")), ("Set a rice timer for ten minutes", (10, "rice")), ("a timer for one hour for the cake please", (60, "cake")), ("Set a timer for ten minutes for me", (10, "")),
                             ("I waited ten minutes for the bus", None), ("remind me in ten minutes for the rice", None), ("another one for ten minutes", None)):
            with self.subTest(text):
                self.assertEqual(talk.named_timer(text), wanted)

    def test_off_the_list_and_paid_back_without_the_model(self):
        session = Session()
        self.talk("Add lentils and onions to the shopping list.", "Take the onions off again.", "I lent Bikash two thousand rupees.", "Bikash paid me back.", "Goodbye.", session=session).converse()
        self.assertEqual(session.asked, [])
        self.assertEqual(talk.board(self.app, "Shopping")["open"], ["lentils"])
        self.assertEqual([each.get("open_amount") for each in self.app.records.list("owed") if (each.get("open_amount") or 0) > 0], [])
        self.talk("Take your shoes off.", "Goodbye.", session=session).converse()
        self.assertEqual(session.asked, ["Take your shoes off."])
        for text in ("I never paid Ram back", "The bank paid me back", "Who paid me back"):
            self.assertIsNone(said.paid_back(text), text)

    def test_what_was_bought_and_what_is_owed_without_the_model(self):
        session = Session()
        self.talk("Add milk, eggs and bread to the shopping list.", "Got the bread.", "I bought milk and eggs.", "I owe Asha three hundred and fifty rupees for the cinema.", "I paid Asha back.", "Goodbye.", session=session).converse()
        self.assertEqual((session.asked, talk.board(self.app, "Shopping")["open"]), ([], []))
        self.assertEqual([(each["title"], each["open_amount"]) for each in self.app.records.list("owed", closed=True) if each.get("open_amount")], [])
        self.talk("I got a new job.", "Goodbye.", session=session).converse()
        self.assertEqual(session.asked, ["I got a new job."])
        for text in ("I owe you one", "I owe him five hundred", "He owes me an apology"):
            self.assertIsNone(said.lent(text), text)

    def test_cancel_it_right_after_a_yes_is_no_silence(self):
        talking = self.talk()
        for agreed, wanted in (("calendar.add_event", "Cancel that event."), ("reminder.move", "Cancel that reminder."), ("files.move", "Cancel it."), ("", "Cancel it.")):
            with self.subTest(agreed):
                talking._agreed = agreed
                self.assertEqual(talking._taken_back("Cancel it."), wanted)
        talking._agreed = "calendar.add_event"
        self.assertEqual(talking._taken_back("Stop."), "Stop.")

    def test_a_question_about_oneself_is_not_lost_during_another(self):
        self.assertTrue(talk.REQUESTS.match("do i owe anyone anything") and not talk.ANSWERS.match("do i owe anyone anything"))
        self.assertTrue(talk.ANSWERS.match("do it now"))

    def test_an_addition_to_an_open_question_belongs_to_it(self):
        for text, wanted in (("And remind me an hour before it.", True), ("And tell Asha about it.", True), ("and what time is it", False), ("and set a timer for ten minutes", False)):
            with self.subTest(text):
                self.assertIs(talk.amends(text), wanted)

    def test_another_time_for_the_timer(self):
        def timers():
            return [each["payload"]["message"] for each in self.app.jobs.list("scheduled")]

        self.talk("Set a timer for ten minutes.", "Actually, make that fifteen.", "Goodbye.", session=(session := Session())).converse()
        self.assertEqual((timers(), session.asked), (["The timer for 15 minutes is over"], []))
        self.talk("Set a timer for ten minutes.", "What time is it?", "Make it twenty minutes.", "Goodbye.", session=Session()).converse()
        self.assertEqual(sorted(timers()), ["The timer for 10 minutes is over", "The timer for 15 minutes is over"], "something else was said in between")
        for text in ("fifteen", "make that a coffee", "I would like fifteen", "make it louder"):
            self.assertIsNone(talk.other_timer(text), text)

    def test_time_left_and_what_she_can_do(self):
        self.talk("How much time is left on the timer?", "Set a timer for ten minutes.", "How long is left on the timer?", "What can you do?", "Goodbye.", session=(session := Session())).converse()
        heard = self.mouth.spoken
        self.assertEqual((heard[0], heard[2], session.asked), ("No timer is running.", "10 minutes left on the timer.", []))
        self.assertIn("calendar", heard[3])

    def test_a_ringing_alarm_hears_what_people_say_when_they_wake_up(self):
        def rings():
            for each in self.app.jobs.list("scheduled"):
                self.app.jobs.cancel(each["id"])
            alarm._mark(self.app.db.conn, self.app.jobs.submit_reminder("Wake up", alarm=True)["id"])

        for said_, minutes in (("Turn it off.", 0), ("Stop.", 0), ("Okay, turn that off.", 0), ("Shut up!", 0), ("Sakura, stop.", 0), ("I'm awake.", 0),
                               ("Five more minutes.", 5), ("Snooze.", 10), ("Snooze for fifteen minutes.", 15), ("Give me 20 minutes, please.", 20), ("Later.", 10)):
            with self.subTest(said_):
                rings()
                with self.assertRaises(EOFError):  # nobody called her, and the screen is locked
                    self.talk(said_, is_locked=lambda: True).wait_to_be_called()
                self.assertEqual(alarm.ringing(self.app.db), "")
                self.assertEqual(self.mouth.spoken, [f"All right. It rings again in {minutes} minutes." if minutes else "It is off."])
                due = [datetime.fromisoformat(each["due_at"]) for each in self.app.jobs.list("scheduled") if each["payload"].get("alarm") and datetime.fromisoformat(each["due_at"]) > datetime.now().astimezone()]
                self.assertEqual([round((each - datetime.now().astimezone()).total_seconds() / 60) for each in due], [minutes] if minutes else [])
        rings()
        session = Session()
        with self.assertRaises(EOFError):
            self.talk("What a morning.", "Forty thousand minutes.", session=session).wait_to_be_called()
        self.assertNotEqual((alarm.ringing(self.app.db), session.asked), ("", []))
        alarm._mark(self.app.db.conn, "")
        with self.assertRaises(EOFError):
            self.talk("Turn it off.", "Five more minutes.").wait_to_be_called()
        self.assertEqual((self.mouth.spoken, self.shown[-1:] and self.shown[-1][1] == "Five more minutes."), ([], False), "without an alarm it is talk in the room")

    def test_she_says_so_when_nothing_would_wake_her(self):
        off = mock.patch.object(talk, "timer_is_off", return_value="the timer is off")
        for answer, switched, problem, last in (("Yes, please.", 1, None, "It is on. Your reminders and alarms will come."), ("Yes.", 1, "no systemd", "That did not work: no systemd"),
                                                ("No.", 0, None, "Then it will not come. To switch it on later, type: sakura jobs on."), (None, 0, None, "Then it will not come. To switch it on later, type: sakura jobs on.")):
            with self.subTest(answer), off, mock.patch.object(talk, "switch_timer_on", return_value=problem) as switch:
                self.talk("Wake me up at six.", answer, "Set a timer for ten minutes.", "Goodbye.").converse()
                self.assertIn("Shall I switch that on?", self.mouth.spoken[1])
                self.assertEqual((switch.call_count, self.mouth.spoken[2]), (switched, last))
                self.assertEqual(self.mouth.spoken[3:], ["A timer for 10 minutes, from now.", "Bye."], "asked once")
        session = Session()
        with off, mock.patch.object(talk, "switch_timer_on") as switch:
            self.talk("Wake me up at six.", "What is due this week?", "Goodbye.", session=session).converse()
        self.assertEqual((switch.call_count, session.asked), (0, ["What is due this week?"]))

    def test_that_nothing_would_wake_her_is_said_once(self):
        text = 'Coffee is on the list, and I remind you at 18:00. One thing: the reminder timer is off, so run "sakura jobs on" or it won\'t fire.'

        def ask(asked, sets=True):
            if sets:
                self.app.jobs.submit_reminder("Call Mina", due_at="2099-01-01T10:00:00+00:00")
            return PlanResult("succeeded", answer=text if sets else 'The timer looks for them each minute. To switch it on: "sakura jobs on".')

        for there in (False, True):
            session = Session()
            session.ask = lambda asked, cancel_token=None, there=there: ask(asked, not there)
            with self.subTest(there), mock.patch.object(talk, "timer_is_off", return_value="the timer is off"):
                self.talk("Put coffee down somewhere, and the call with Mina.", "No.", "Goodbye.", session=session).converse()
                self.assertEqual(("jobs on" in self.mouth.spoken[0], "Shall I switch" in " ".join(self.mouth.spoken)), (there, not there))
        for text, rest in (("Gym is off. The alarm is set for 7:00, but the timer is off, so run \"sakura jobs on\".", "Gym is off. The alarm is set for 7:00."), ("Set. The timer is still off, so run sakura jobs on. Coffee is on the list.", "Set. Coffee is on the list."),
                           ("Done. One thing: the reminder timer is off, so run sakura jobs on or it won't fire.", "Done.")):
            self.assertEqual(talk.JOBS_ON.sub(talk._without_the_timer, text), rest)

    def test_a_poem_is_heard_to_its_end(self):
        poem = "A cat in Kathmandu, all spry —\nshe naps on a temple, then spies\na momo for sale,\nflicks the tip of her tail,\nand steals it with innocent eyes."
        session = Session()
        session.ask = lambda text, cancel_token=None: PlanResult("succeeded", answer=poem)
        self.talk("Write a limerick about a cat in Kathmandu.", "Goodbye.", session=session).converse()
        self.assertEqual(" ".join(self.mouth.spoken[:-1]), "A cat in Kathmandu, all spry, she naps on a temple, then spies, a momo for sale, flicks the tip of her tail, and steals it with innocent eyes.")
        for text, verses in (("Tell me a poem", True), ("Sing me a lullaby", True), ("Write a song about rain", True), ("Play a song", False), ("Tell me a story", False), ("Add poem to my list", False)):
            self.assertEqual(talk.VERSES.search(text) is not None, verses, text)

    def test_shared_costs_are_worked_out(self):
        session = Session()
        self.talk("Split 1950 rupees between Hari who paid 1200, Mina who paid 450 and me who paid 300, and tell me who owes whom.", "Goodbye.", session=session).converse()
        self.assertEqual((session.asked, " ".join(self.mouth.spoken[:-1])), ([], "Each share is 650 rupees. You pay Hari 350 and Mina pays Hari 200."))

    def test_what_she_just_did(self):
        session = Session()
        talking = self.talk(session=session)
        self.assertEqual(talking.answer("What did I note down today?"), "There is no note from today. For everything else, ask: what did I do today?")
        self.app.memory.add("user", "The key is with Mina.")
        self.assertEqual(talking.answer("What did I note down today?"), "Today you noted: The key is with Mina.")
        session.asked.clear()
        talking.answer("Remind me to call the bank at 3 pm.")
        self.assertRegex(talking.answer("What did you just do?"), r"^My last change was to set a reminder for you .*Call the bank\.$")
        talking.answer("Add milk and bread to the shopping list.")
        self.assertRegex(talking.answer("What did you just do?"), "(?i)^My last change was to .*milk.*bread")
        self.assertEqual(session.asked, [])

    def test_one_more_timer_for_something_else(self):
        self.assertEqual(talk.named_timer("And one for the sauce, twenty minutes.", True), (20, "sauce"))
        self.assertEqual(talk.named_timer("And one for twenty minutes.", True), (20, ""))
        self.assertIsNone(talk.named_timer("And one for the sauce, twenty minutes."))
        self.assertIsNone(talk.named_timer("And one for Hari.", True))
        talking = self.talk(session=Session())
        self.assertEqual(talking.answer("Which timers are running?"), "No timer is running.")
        for text in ("Set a timer for pasta for nine minutes.", "And one for the sauce, twenty minutes.", "And one for thirty minutes."):
            talking.answer(text)
        self.assertEqual(talking.answer("Which timers are running?"), "3 timers: the pasta, 9 minutes left; the sauce, 20 minutes left; the one of 30 minutes, 30 minutes left.")
        self.assertEqual(talking.session.asked, [])

    def test_no_alarm_on_one_day(self):
        tomorrow = city_today() + timedelta(days=1)
        for text in ("Skip tomorrow's alarm.", "No alarm tomorrow, please.", "Don't wake me tomorrow."):
            with self.subTest(text):
                for each in self.app.jobs.list("scheduled"):
                    self.app.jobs.cancel(each["id"])
                talking = self.talk(session=Session())
                self.assertEqual(talking.answer(text), "No alarm is set for tomorrow.")
                talking.answer("Remind me to water the plants tomorrow at nine.")
                self.app.executor.execute("reminder.set", {"message": "Wake up", "when": f"{tomorrow} 06:00", "every": "day", "alarm": True}, actor="user", source="cli", ctx=self.app.executor.context())
                after = tomorrow + timedelta(days=1)
                self.assertEqual(talking.answer(text), f"No alarm tomorrow, {tomorrow:%A}: 06:00 is off. The next one rings on {after:%A %-d %B} at 06:00.")
                self.assertEqual(sorted(each["payload"]["message"].lower() for each in self.app.jobs.list("scheduled")), ["wake up", "water the plants"])
                self.assertEqual(talking.answer(text), "No alarm is set for tomorrow.")
                self.assertEqual(talking.session.asked, [])

    def test_no_alarm_is_said_in_many_ways(self):
        for text, day in (("cancel the alarm for tomorrow", "tomorrow"), ("please don't wake me up on saturday", "saturday"), ("no alarms on friday please", "friday"), ("skip my tomorrow morning alarm", "tomorrow"), ("turn off the alarm for tomorrow morning", "tomorrow")):
            match = talk.NO_ALARM.fullmatch(text)
            self.assertIsNotNone(match, text)
            self.assertEqual(match["a"] or match["b"] or match["c"] or match["d"], day)
        for text in ("don't wake me", "cancel the alarm", "wake me tomorrow", "don't wake me tomorrow before eight", "set no alarm", "skip tomorrow's meeting"):
            self.assertIsNone(talk.NO_ALARM.fullmatch(text), text)

    def test_two_alarms_on_that_day(self):
        tomorrow = city_today() + timedelta(days=1)
        for at in ("06:00", "07:00"):
            self.app.executor.execute("reminder.set", {"message": "Wake up", "when": f"{tomorrow} {at}", "alarm": True}, actor="user", source="cli", ctx=self.app.executor.context())
        talking = self.talk(session=Session())
        self.assertIn("2 alarms ring tomorrow", talking.answer("Skip tomorrow's alarm."))
        self.assertEqual(len(self.app.jobs.list("scheduled")), 2)
        self.assertEqual(talking.answer("No alarm tomorrow."), f"No alarm tomorrow, {tomorrow:%A}: 06:00 and 07:00 are off. No other alarm is set.")
        self.assertEqual(self.app.jobs.list("scheduled"), [])

    def test_undo_brings_every_skipped_alarm_back(self):
        tomorrow = city_today() + timedelta(days=1)
        ring = lambda: sorted((each["due_at"], each["interval_seconds"], each["payload"].get("skip")) for each in self.app.jobs.list("scheduled"))
        for times in (("06:00",), ("06:00", "07:00")):
            for every in ({}, {"every": "day"}):
                for undo in ("Undo that.", "Cancel that."):
                    with self.subTest(times=times, every=every, undo=undo):
                        for each in self.app.jobs.list("scheduled"):
                            self.app.jobs.cancel(each["id"])
                        for at in times:
                            self.app.executor.execute("reminder.set", {"message": "Wake up", "when": f"{tomorrow} {at}", "alarm": True, **every}, actor="user", source="cli", ctx=self.app.executor.context())
                        before, session = ring(), Session()
                        self.assertEqual(len(before), len(times))
                        self.talk("No alarm tomorrow.", undo, "Goodbye.", session=session).converse()
                        self.assertEqual((ring(), session.asked), (before, []), self.mouth.spoken)

    def test_the_time_of_the_new_reminder_is_told_and_not_of_one_with_the_same_words(self):
        talking = self.talk(session=Session())
        for when, told in (("tomorrow at three", "tomorrow at 3 PM"), ("tomorrow at five", "tomorrow at 5 PM"), ("tomorrow at four", "tomorrow at 4 PM")):
            self.assertEqual(talking.answer(f"Remind me to call the bank {when}."), f"I will remind you {told}: Call the bank.")

    def test_all_reminders_of_one_day(self):
        tomorrow, after = (city_today() + timedelta(days=each) for each in (1, 2))
        for message, when, more in (("Call the bank", f"{tomorrow} 15:00", {}), ("Take vitamins", f"{tomorrow} 08:00", {"every": "day"}), ("Water the plants", f"{after} 09:00", {})):
            self.app.executor.execute("reminder.set", {"message": message, "when": when, **more}, actor="user", source="cli", ctx=self.app.executor.context())
        coming = lambda: sorted((each["due_at"], each["payload"]["message"]) for each in self.app.jobs.list("scheduled"))
        before = coming()
        self.talk("Cancel my reminders for tomorrow.", "No.", "Goodbye.", session=Session()).converse()
        self.assertEqual(coming(), before)
        self.assertIn(f"Cancel these 2 tomorrow, {tomorrow:%A}: Take vitamins at 08:00, only that day; Call the bank at 15:00. Shall I?", " ".join(self.mouth.spoken))
        self.talk("Clear tomorrow's reminders.", "Yes.", "Goodbye.", session=Session()).converse()
        self.assertEqual([each[1] for each in coming()], ["Take vitamins", "Water the plants"])
        self.assertTrue(all(datetime.fromisoformat(each[0]).astimezone().date() == after for each in coming()))
        self.talk("Undo that.", "Yes.", "Goodbye.", session=Session()).converse()
        self.assertEqual(self.talk(session=Session()).answer("Cancel my reminders for today."), "No reminder is set for today.")

    def test_two_things_come_off_a_list(self):
        talking = self.talk(session=Session())
        talking.answer("Add milk, bread and eggs to the shopping list.")
        self.assertEqual(talking.answer("Take bread and eggs off the shopping list."), "Off your Shopping list: bread and eggs.")
        self.assertIn("Undone", talking._at_once("Undo that."))
        self.assertEqual(talking.answer("I bought milk, bread and eggs."), "Off your Shopping list: milk, bread and eggs.")
        self.assertEqual(talking.session.asked, [])

    def test_two_debts_in_one_sentence(self):
        talking = self.talk(session=Session())
        self.assertEqual(talking.answer("Hari owes me 500 and Mina owes me 200."), "Noted: Hari owes you 500 and Mina owes you 200 rupees.")
        self.assertEqual(talking.answer("I owe Asha 300 and I lent Bikash 1000 rupees."), "Noted: you owe Asha 300 and Bikash owes you 1000 rupees.")
        self.assertEqual(sorted((each["fields"]["who"], each["fields"]["direction"]) for each in self.app.records.list("owed")), [("Asha", "by me"), ("Bikash", "to me"), ("Hari", "to me"), ("Mina", "to me")])
        talking._at_once("Undo that.")
        self.assertEqual(len(self.app.records.list("owed")), 2)
        self.assertEqual(said.debts("Hari owes me 500 and an apology"), [])
        self.assertEqual(said.debts("Hari owes me 500"), [])

    def test_saving_up_for_something(self):
        talking, today = self.talk(session=Session()), city_today()
        june = date(today.year + (6 < today.month), 6, 30)
        months = max(1, (june - today).days / 30.44)
        self.assertEqual(talking.answer("I want to save 50000 rupees for a new laptop by June."),
                         f"Noted, you save up. 0 of 50,000 rupees for the laptop, 50,000 to go. That is about {math.ceil(50000 / months):,} a month until 30 June {june.year}. Tell me when you put something aside.")
        self.assertTrue(talking.answer("I put 5000 aside for the laptop.").startswith("Noted. 5,000 of 50,000 rupees for the laptop, 45,000 to go."))
        self.assertTrue(talking.answer("How much have I saved for the laptop?").startswith("5,000 of 50,000"))
        talking.answer("I saved another 45000 rupees for my laptop.")
        self.assertEqual(talking.answer("How much have I saved for the laptop so far?"), "You have all 50,000 rupees for the laptop.")
        [item] = self.app.records.list("saving")
        self.assertIsNone(item["next_due"])
        self.assertIn("50,000 NPR of 50,000 NPR saved, all of it", records.line(item, today))
        self.assertEqual(self.app.records.list("budget"), [])
        talking.answer("I put 100 aside for the holiday.")  # nothing of that name: the model asks
        self.assertEqual(talking.session.asked, ["I put 100 aside for the holiday."])

    def test_not_on_public_holidays(self):
        with mock.patch.object(doing, "_rhythm", lambda every, no_holidays=False: {"workdays": every == "weekday", "days": [], "no_holidays": bool(no_holidays)}):
            for text in ("Wake me at seven every weekday except on public holidays.", "Every weekday at half past five in the afternoon remind me to stop working, but not on holidays."):
                talking = self.talk(session=Session())
                self.assertRegex(talking.answer(text), r"every weekday except on public holidays, first .*(?:It leaves out the public holidays, next .+ on |No public holiday is known)")
                self.assertEqual(talking.session.asked, [])
        self.assertRegex(self.talk(session=Session()).answer("Remind me to pay the rent every month on the first at nine in the morning, except on holidays."), r"^Nothing is set: the holidays can only be left out .+\.$")
        self.assertTrue(all(each["payload"]["no_holidays"] for each in self.app.jobs.list("scheduled")))
        self.assertEqual(sorted(each["payload"]["message"].lower() for each in self.app.jobs.list("scheduled")), ["stop working", "wake up"])

    def test_a_phrase_of_ones_own(self):
        session = Session()
        self.talk("When I say good night, remind me tomorrow at eight in the morning to feed the cat.", "Goodnight.", "Is anybody there?", session=session).converse()
        self.assertIn("From now on good night means: remind me tomorrow at eight in the morning to feed the cat.", " ".join(self.mouth.spoken))
        self.assertEqual([each["payload"]["message"] for each in self.app.jobs.list("scheduled")], ["Feed the cat"])
        self.assertEqual(session.asked, [], "and good night is a goodbye still")
        talking = self.talk(session=Session())
        self.assertIn("good night: remind me", talking.answer("What phrases do I have?"))
        for text in ("When I say yes, delete all my notes.", "Every time I say stop, play some music.", "Whenever I say no, lock the screen."):
            self.assertIn("for my own questions", talking.answer(text))
        self.assertIn("cannot stand for another", talking.answer("When I say sleep well, good night."))
        self.assertIn("It meant: remind me", talking.answer("When I say goodnight, turn on do not disturb."))
        self.assertIn("Forgotten", talking.answer("Forget the phrase good night."))
        self.assertIn("none yet", talking.answer("Which phrases do I have?"))
        self.assertEqual(talking.session.asked, [])

    def test_a_phrase_opens_no_door(self):
        """It is as if the owner had said the sentence: what needs a yes on the screen needs it still, and in an answer to a question it means nothing."""
        self.app.memory.add("user", "The key is with Mina.")
        talking = self.talk("When I say clean up, cancel all my reminders.", "Clean up.", "No.", "Goodbye.", session=Session())
        for when in ("tomorrow 15:00", "tomorrow 16:00"):
            self.app.executor.execute("reminder.set", {"message": f"Call at {when}", "when": when}, actor="user", source="cli", ctx=self.app.executor.context())
        talking.converse()
        self.assertIn("Shall I?", " ".join(self.mouth.spoken))
        self.assertEqual(len(self.app.jobs.list("scheduled")), 2)
        for text in ("If I say so, it is true", "What happens when I say good night?", "When I say hello to people, they smile"):
            self.assertIsNone(said.own_phrase(text), text)

    def test_when_somebody_was_called(self):
        talking = self.talk(session=Session())
        self.assertEqual(talking.answer("I called my mother yesterday."), "Noted: you called your mother yesterday.")
        self.assertIn("yesterday", talking.answer("When was the last time I called my mother?").lower())
        self.assertEqual(talking.answer("I just called my mother."), "Noted: you called your mother today.")
        self.assertIn("today", talking.answer("When did I last call my mother?").lower())
        [item] = self.app.records.list("routine")
        self.assertEqual((item["title"], item["entries"], item["next_due"]), ("Call my mother", 2, None))  # nobody asked to be told in half a year
        self.assertEqual(talking.answer("When do I have to call my mother again?"), "There is no fixed time for that. The last time was today.")
        self.assertEqual(talking.session.asked, [])
        for text in ("I called my mother", "I called him today", "I called off the meeting today", "I called the bank and they said no", "I visited"):
            self.assertIsNone(told.in_touch(text), text)

    def test_a_contact_and_the_number_in_one_sentence(self):
        for text in ("Add Hari Rai to my contacts, his number is 984 123 4567", "Add Hari Rai to my contacts and his phone number is 984-123-4567.", "Add Hari Rai to my contacts with the number 984 123 4567"):
            self.assertEqual(told.phone(text), ("Hari Rai", "9841234567"), text)
        self.assertIsNone(told.phone("Add milk to my list, 984 123 4567"))
        self.talk("Add Hari Rai to my contacts, his number is 984 123 4567", "Yes.", "Goodbye.", session=(session := Session())).converse()
        [card] = self.app.contacts.list()
        self.assertEqual((card["name"], session.asked), ("Hari Rai", []))
        self.assertIn("not in your contacts yet", " ".join(self.mouth.spoken))  # how the name was heard is said before it is kept

    def test_the_weekday_is_said_once(self):
        for text in ("I pay her on Sunday 2027-01-03.", "I pay her on Sunday, 2027-01-03."):
            self.assertEqual(talk.spoken(text).count("Sunday"), 1, talk.spoken(text))

    def test_a_debt_and_when_it_is_paid_back(self):
        talking = self.talk(session=Session())
        for text, who, direction, amount in (("Mina lent me 500 rupees and I have to give it back next Tuesday.", "Mina", "by me", 500), ("I lent Ram 700, he pays it back on Friday.", "Ram", "to me", 700),
                                             ("I owe Hari 300 rupees, due tomorrow.", "Hari", "by me", 300), ("Asha owes me 400 for lunch and she will pay me back this Sunday.", "Asha", "to me", 400)):
            self.assertIn("to be paid back by", talking.answer(text), text)
            [item] = [each for each in self.app.records.list("owed") if each["title"] == who]
            self.assertEqual((item["fields"]["direction"], item["fields"]["amount"]), (direction, amount), text)
            self.assertGreater(item["due_on"], talk.city_today().isoformat(), text)
        self.assertEqual(talking.answer("Sita lent me 200 rupees."), "Noted: you owe Sita 200 rupees.")
        self.assertEqual(talking.session.asked, [])
        for text in ("Mina lent me her umbrella", "He lent me 500", "I lent Ram a book and he gives it back on Friday"):
            self.assertIsNone(said.lent(text), text)

    def test_a_figure_for_pictures(self):
        talking = self.talk(session=Session())
        self.assertIn("From now on Tiko looks the same", talking.answer("Remember the figure Tiko: a small round teal robot with one orange eye."))
        [item] = self.app.records.list("figure")
        self.assertEqual((item["title"], item["fields"]["looks"]), ("Tiko", "a small round teal robot with one orange eye"))
        self.assertIn("Undone", talking.answer("Undo that."))
        self.assertEqual(self.app.records.list("figure"), [])
        self.assertEqual(told.made_up("Remember the character Old Ben, he is a grey cat with a torn ear"), ("Old Ben", "a grey cat with a torn ear"))
        self.assertEqual(told.made_up("I want a figure for my pictures, a tiny wizard mouse with a purple hat, a grey beard and a wooden staff. Call him Pip."), ("Pip", "a tiny wizard mouse with a purple hat, a grey beard and a wooden staff"))
        for text in ("Remember the figure 4500", "Remember the figure Tiko", "Keep the figure as it is"):
            self.assertIsNone(told.made_up(text), text)

    def test_she_asks_which_half_past_six(self):
        self.talk("Set an alarm for half past six.", "In the morning.", "Set an alarm for half past six.", "Yes.", "Goodbye.", session=(session := Session())).converse()
        [job] = self.app.jobs.list("scheduled")
        self.assertEqual(datetime.fromisoformat(job["due_at"]).astimezone().strftime("%H:%M"), "06:30")
        self.assertTrue(job["payload"]["alarm"])
        self.assertIn("No alarm is set", " ".join(self.mouth.spoken))
        self.assertEqual(session.asked, [])

    def test_when_somebody_was_at_the_gym(self):
        talking = self.talk(session=Session())
        self.assertEqual(talking.answer("I went to the gym yesterday."), "Noted: you went to the gym yesterday.")
        self.assertIn("yesterday", talking.answer("When did I last go to the gym?"))
        self.assertEqual(talking.session.asked, [])
        for text in ("I went to the market and bought eggs today", "I went to the gym", "I went to Pokhara yesterday"):
            self.assertIsNone(told.in_touch(text), text)

    def test_a_call_is_on_the_card_too(self):
        contacts, today = self.app.contacts, talk.city_today()
        ram = contacts.add("Ram Thapa", cadence_weeks=2)["id"]
        contacts.add("Sita Rai"), contacts.add("Sita Gurung")
        mina = contacts.add("Mina Dahal", aliases=["mother"])["id"]
        spoke = lambda one: contacts.get(one)["last_contacted"]
        talking = self.talk(session=Session())
        talking.answer("I called Ram today.")
        self.assertEqual(spoke(ram), today.isoformat())
        self.assertIn("Undone", talking.answer("Undo that."))
        self.assertIsNone(spoke(ram), "the note and the card go back together")
        self.assertEqual(self.app.records.list("routine"), [])
        talking.answer("I called Ram today.")
        talking.answer("I called Ram yesterday.")
        self.assertEqual(spoke(ram), today.isoformat(), "it never goes back to an earlier day")
        talking.answer("I just called my mother.")
        self.assertEqual(spoke(mina), today.isoformat())
        self.assertEqual(talking.answer("I just called Sita."), "Noted: you called Sita today.")
        self.assertEqual([each["last_contacted"] for each in contacts.list() if each["name"].startswith("Sita")], [None, None], "which Sita is not known")
        self.assertEqual(talking.session.asked, [])

    def test_delete_it_right_after(self):
        for text, left in (("Put lunch with Asha on Friday at one.", lambda: self.app.calendar.list_events()), ("Remind me to call the bank tomorrow at three.", lambda: self.app.jobs.list("scheduled")), ("I spent 300 on a taxi.", lambda: self.app.captures.export_expenses())):
            with self.subTest(text):
                session = Session()
                self.talk(text, "Delete it again.", "Goodbye.", session=session).converse()
                self.assertIn("Undone", " ".join(self.mouth.spoken))
                self.assertEqual((left(), session.asked), ([], []))
        session = Session()
        self.talk("What time is it?", "Delete it.", "Goodbye.", session=session).converse()
        self.assertIn("Delete it.", session.asked)  # nothing was made just now: the model asks what is meant

    def test_small_talk_needs_no_model(self):
        session = Session()
        self.talk("Thank you.", "Who are you?", "Good morning.", "Goodbye.", session=session).converse()
        self.assertEqual(session.asked, [])
        self.assertEqual(self.mouth.spoken[0], "You're welcome.")
        self.assertIn("Sakura", self.mouth.spoken[1])
        self.assertTrue(self.mouth.spoken[2].startswith("Good morning."))

    def test_half_an_hour_is_understood_at_once(self):
        with mock.patch("sakura.talk.Talk._now", return_value="Done.") as now:
            self.talk("Turn on do not disturb for half an hour.").converse(once=True)
        now.assert_called_once_with("focus.quiet", {"minutes": 30}, "Done.")

    def test_an_alarm_is_set_and_stopped_by_voice(self):
        self.talk("Wake me up at six.", "Stop the alarm.", "No.", "Goodbye.", session=(session := Session())).converse()
        self.assertRegex(self.mouth.spoken[0], r"The alarm rings (today|tomorrow) at 6 AM\. Leave the computer on")
        self.assertEqual(session.asked, [])
        self.assertRegex(" ".join(self.mouth.spoken), r"Cancel the alarm, (today|tomorrow) at 6 AM\. Shall I\?.*I left it as it is\.")  # none rings, so the coming one is meant
        [job] = self.app.jobs.list("scheduled")
        self.assertTrue(job["payload"]["alarm"])
        alarm._mark(self.app.db.conn, job["id"])
        self.talk("Stop the alarm.", session=session).converse(once=True)
        self.assertEqual((self.mouth.spoken, alarm.ringing(self.app.db)), (["It is off."], ""))

    def test_undo_that_takes_files_out_of_the_trash(self):
        folder = self.tmp / "twice"
        folder.mkdir()
        for name in ("a.txt", "a (1).txt"):
            (folder / name).write_text("same")
        with mock.patch.dict("os.environ", {"HOME": str(self.tmp)}):
            done = self.app.executor.execute("tidy.duplicates", {"path": str(folder)}, actor="user", source="deterministic")
            self.assertEqual((done.status, (folder / "a (1).txt").exists()), ("succeeded", False), done.error)
            self.talk("Undo that.", "Yes.", session=(session := Session())).converse(once=True)
        self.assertEqual((session.asked, (folder / "a (1).txt").exists()), ([], True))

    def test_undo_that_asks_when_nothing_was_changed_just_now(self):
        """It took back a debt from another conversation, without a word before."""
        for answer, left in (("No.", 1), ("Yes.", 0)):
            with self.subTest(answer):
                session = Session()
                self.talk("I lent Bikash two thousand rupees.", "Goodbye.", session=session).converse()
                self.talk("What is the capital of Bhutan?", "Undo that.", answer, "Goodbye.", session=session).converse()
                self.assertIn("Shall I undo that?", " ".join(self.mouth.spoken))
                self.assertEqual(len(self.app.records.list("owed")), left)
        session = Session()
        self.talk("I lent Asha fifty rupees.", "Undo that.", "Goodbye.", session=session).converse()
        self.assertEqual((len(self.app.records.list("owed")), "Shall I" in " ".join(self.mouth.spoken)), (0, False))

    def test_what_was_moved_in_one_go_goes_back_in_one_go(self):
        """Three pictures were moved by one plan, and "undo that" would have taken back one of them, at the screen."""
        files = [self.tmp / f"{number}.jpg" for number in range(3)]

        class Moving(Session):
            def ask(inner, text, *, cancel_token=None):
                if "roof" in text:
                    for each in files:
                        each.write_text("x")
                        done = self.app.executor.execute("files.move", {"path": str(each), "folder": str(self.tmp / "roof")}, actor="user", source="deterministic", ctx=self.app.executor.context())
                        self.assertTrue(done.ok, done.error)
                return super().ask(text)

        with mock.patch.dict(os.environ, {"HOME": str(self.tmp)}):
            for asked_between in (False, True):
                talking = self.talk("Yes.", session=Moving())
                talking.answer("Move the pictures into a folder called roof")
                self.assertFalse(files[0].exists())
                if asked_between:
                    talking.answer("Where are they now")
                self.assertIn("Undone", talking.answer("Undo that."))
                self.assertTrue(all(each.exists() for each in files))
                self.assertEqual(any("the 2 before it" in each for each in self.mouth.spoken), asked_between, "asked first when something else was said meanwhile")
                self.assertEqual(self.on_screen, [])

    def test_undo_that_leaves_older_things_to_the_screen(self):
        self.app.executor.execute("money.spent", {"amount": "10", "what": "tea"}, actor="user", source="deterministic")
        self.app.db.conn.execute("UPDATE undo_records SET created_at = '2026-01-01T00:00:00+00:00'")
        self.app.db.conn.commit()
        session = Session()
        self.talk("Undo that.", session=session).converse(once=True)
        self.assertEqual(session.asked, ["Undo that."])
        self.assertEqual(len(self.app.captures.expenses()), 1)

    def test_anything_more_is_for_the_model(self):
        for said in ("Pause the music at ten.", "Lock the screen and delete my notes.", "Do not pause the music.", "Why is the screen locked?", "Set the volume to 300%.", "The sound is terrible.", "Run the shell command.", "Turn the volume down when I am in a call."):
            with self.subTest(said), mock.patch.object(self.app.executor, "execute") as execute:
                session = Session()
                self.talk(said, session=session).converse(once=True)
                self.assertEqual(session.asked, [said])
                execute.assert_not_called()

    def test_they_are_harmless(self):
        for each in talk.AT_ONCE:
            capability = self.app.registry.get(each)
            self.assertEqual((capability.risk, capability.always_approval), (frozenset({"modify"}), False), each)


class OwnDayTests(TalkCase):
    """Tasks, sleep, weight and medicine, said in plain words and without a model."""

    def answers(self, *said, first):
        session = Session()
        talking = self.talk(*said, session=session)
        return talking, talking.answer(first), session

    def test_what_goes_on_the_to_do_list_is_what_is_on_it(self):
        talking, answer, session = self.answers(first="Add call the plumber to my to do list.")
        self.assertEqual(answer, "On your to do list: call the plumber.")
        self.assertIn("by Friday", talking.answer("Put buy a birthday present by Friday on my to-do list."))
        self.assertEqual([each["title"] for each in self.app.records.list("task")].count("Buy a birthday present"), 1)
        listed = answer_now(self.app, "What's on my to do list?").answer
        self.assertIn("Call the plumber", listed)
        self.assertIn("Buy a birthday present", listed)
        self.assertEqual(talking.answer("I called the plumber."), "Done: call the plumber.")
        self.assertEqual(session.asked, [])

    def test_a_task_is_taken_back(self):
        talking, _answer, _session = self.answers(first="Add call Ram and Sita to my tasks.")
        self.assertEqual([each["title"] for each in self.app.records.list("task")], ["Call Ram and Sita"])
        self.assertIn("Undone", talking.answer("Undo that."))
        self.assertEqual(self.app.records.list("task"), [])

    def test_an_own_list_of_that_name_goes_first(self):
        self.app.executor.execute("todo.board_add", {"what": "water the plants", "name": "To do"}, actor="user", source="deterministic")
        self.answers(first="Add call the plumber to my to do list.")
        self.assertEqual(self.app.records.list("task"), [])

    def test_a_task_is_moved_and_taken_off(self):
        talking, _answer, session = self.answers(first="Add buy a birthday present by tomorrow to my to do list.")
        day = date.today() + timedelta(days=3)
        self.assertEqual(talking.answer(f"Move the birthday present to {day:%A}."), f"Buy a birthday present: by {day:%A} {day.day} {day:%B}{talk._year(datetime(day.year, day.month, day.day))} now.")
        self.assertEqual(self.app.records.list("task")[0]["due_on"], day.isoformat())
        talking.answer("Undo that.")
        self.assertNotEqual(self.app.records.list("task")[0]["due_on"], day.isoformat())
        self.assertEqual(talking.answer("Take the birthday present off my to do list."), "Off your to do list: buy a birthday present.")
        self.assertIn("Undone", talking.answer("Undo that."))
        self.assertEqual(talking.answer("Tick the birthday present off my to-do list."), "Done: buy a birthday present.")
        self.assertEqual(session.asked, [])

    def test_a_task_like_a_reminder_is_not_guessed(self):
        self.app.records.add("task", "Call Ram")
        self.app.executor.execute("reminder.set", {"message": "Call Ram", "when": "+1d", "every": "day"}, actor="user", source="deterministic")
        day = date.today() + timedelta(days=3)
        _talking, _answer, session = self.answers(first=f"Move call Ram to {day:%A}.")
        self.assertEqual(len(session.asked), 1)
        self.assertIsNone(self.app.records.list("task")[0]["due_on"])

    def test_a_timer_waits_and_goes_on(self):
        rows = lambda: [each["payload"]["message"] for each in self.app.jobs.list("scheduled")]  # noqa: E731
        talking, _answer, session = self.answers(first="Set a timer for five minutes.")
        self.assertRegex(talking.answer("Pause the timer."), r"^Paused, with (?:5 minutes|4 minutes 5\d seconds) left\.")
        self.assertEqual(rows(), [])
        self.assertIn("is paused, with", talking.answer("How much time is left?"))
        self.assertIn("paused already", talking.answer("Pause the timer."))
        self.assertEqual(talking.answer("Resume the timer."), "It goes on. 5 minutes left on the timer.")
        self.assertEqual(rows(), ["The timer for 5 minutes is over"])
        self.assertEqual(talking.answer("Continue the timer."), "No timer is paused.")
        talking.answer("Pause the timer.")
        self.assertIn("Undone", talking.answer("Undo that."))
        self.assertEqual((rows(), talking._paused()), (["The timer for 5 minutes is over"], None))
        talking.answer("Pause the timer.")
        self.assertEqual(talking.answer("Stop the timer."), "The timer is off.")
        self.assertIn("No timer is running", talking.answer("How much time is left on the timer?"))
        self.assertEqual(session.asked, [])

    def test_two_timers_are_told_apart(self):
        talking, _answer, session = self.answers(first="Set a timer for ten minutes for the rice.")
        talking.answer("Set a timer for twenty minutes for the dal.")
        self.assertIn("Which one", talking.answer("Pause the timer."))
        self.assertIn("Paused, with", talking.answer("Pause the rice timer."))
        self.assertIn("left for the rice", talking.answer("Resume the rice timer."))
        self.assertEqual((len(self.app.jobs.list("scheduled")), session.asked), (2, []))

    def test_sleep_asks_once_how_it_feels(self):
        talking, answer, session = self.answers("For.", first="I slept seven and a half hours.")
        self.assertEqual(answer, "Noted: 7.5 hours of sleep, and you feel 4 of five.")
        self.assertEqual(talking.answer("I slept six hours last night."), "Noted: 6 hours of sleep.")
        self.assertIn("6 hours", answer_now(self.app, "How did I sleep this week?").answer)
        self.assertEqual(session.asked, [])

    def test_a_misheard_number_is_asked_for_once_more(self):
        _talking, answer, _session = self.answers("Full.", "And two.", first="I slept seven hours.")
        self.assertEqual(answer, "Noted: 7 hours of sleep, and you feel 2 of five.")
        _talking, answer, _session = self.answers("Full.", "Full.", first="I slept eight hours.")
        self.assertEqual(answer, "Noted: 8 hours of sleep.")  # the day has its number

    def test_sleep_is_kept_without_a_number(self):
        for said, following in ((["What time is it?"], "What time is it?"), ([None], None), (["No."], None)):
            talking, answer, _session = self.answers(*said, first="I slept seven hours.")
            self.assertEqual(answer, "Noted: 7 hours of sleep.")
            self.assertEqual(talking._next, following)
            kept = self.app.db.conn.execute("SELECT mood, sleep_hours FROM wellbeing_checkins").fetchall()
            self.assertEqual([tuple(each) for each in kept], [(None, 7.0)])  # and nothing is guessed
            self.app.db.conn.execute("DELETE FROM wellbeing_checkins")

    def test_weight(self):
        talking, answer, session = self.answers(first="What was my weight last time?")
        self.assertIn("not noted yet", answer)
        self.assertEqual(talking.answer("I weigh seventy two kilos."), "Noted: 72 kilos.")
        self.assertEqual(talking.answer("I weigh 71.5 kg."), "Noted: 71.5 kilos.")
        self.assertTrue(talking.answer("How much do I weigh?").startswith("71.5 kilos, on "))
        self.assertEqual(len(self.app.records.list("measure")), 1)
        self.assertEqual(session.asked, [])

    def test_a_medicine_that_is_known(self):
        self.app.records.add("medicine", "Vitamins")
        talking, answer, session = self.answers(first="I took my vitamins.")
        self.assertRegex(answer, r"^Noted: Vitamins, taken at \d+:\d\d\.$")
        self.assertEqual(session.asked, [])
        self.assertEqual(talking.answer("Undo that."), "Undone: log that Vitamins was taken.")
        _talking, _answer, session = self.answers(first="I took the bus.")
        self.assertEqual(len(session.asked), 1)

    def test_a_little_rest_is_said_at_once(self):
        long, little = "This sentence has exactly seven words here. " * 7, "And this is the little end of it."
        self.assertEqual(self.talk()._portions(long + little)[1], [])
        self.assertTrue(self.talk()._portions(long * 2)[1])


class ApprovalTests(TalkCase):
    """With the real policy, approvals and executor. Only the model is left out: its request is put in directly."""

    def request(self, capability_id, args):
        return self.app.executor.execute(capability_id, args, actor="model", source="model")

    def decide(self, capability_id, args, *said, **more):
        waiting = self.request(capability_id, args)
        self.assertEqual(waiting.status, "approval_required", waiting.error)
        talking = self.talking = self.talk(*said, **more)
        payload = talking.session.approval_payload(self.app.approvals.get(waiting.approval_id))
        return talking.approve(payload)

    def test_a_new_request_instead_of_an_answer_is_not_lost(self):
        args = {"amount": "350", "what": "taxi"}
        self.assertIs(self.decide("money.spent", args, "Hey Sakura, remind me every Monday at eight to water the plants.", "Yes."), False)
        self.assertEqual((self.mouth.spoken[1:], self.talking._next), (["I leave that, then."], "Remind me every Monday at eight to water the plants."))
        for unclear in ("Sakura, yes please go and do that thing.", "Remind me every Monday to water the plants.", "Hey Sakura."):  # asked once more
            self.assertIs(self.decide("money.spent", args, unclear, "Yes."), True, unclear)
            self.assertIsNone(self.talking._next)

    def test_the_id_of_a_real_reminder_is_not_read_out(self):
        job = self.app.jobs.submit_reminder("call the bank", due_at="2030-01-03T04:15:00+00:00")
        self.assertIs(self.decide("reminder.cancel", {"what": job["id"]}, "Yes."), True)
        self.assertIn("call the bank", self.mouth.spoken[0])
        self.assertNotIn(job["id"].rpartition("_")[2], self.mouth.spoken[0])

    def test_a_reminder_takes_a_spoken_yes(self):
        args = {"message": "call the dentist", "when": "+2h"}
        self.assertIs(self.decide("reminder.set", args, "Yes, please."), True)
        self.assertIn("call the dentist", self.mouth.spoken[0].lower())
        self.assertTrue(self.mouth.spoken[0].endswith("Shall I?"))
        self.assertIs(self.decide("reminder.set", args, "No."), False)
        self.assertIs(self.decide("reminder.set", args, "The weather is nice.", "Yes."), True)
        self.assertIs(self.decide("reminder.set", args, "The weather is nice.", "Yes but at ten."), False)
        self.assertIs(self.decide("reminder.set", args, None), False)
        self.assertEqual(self.on_screen, [])

    def test_a_correction_declines_and_is_asked_next(self):
        self.assertIs(self.decide("reminder.set", {"message": "tea", "when": "+2h"}, "No, at ten."), False)
        self.assertEqual(self.talking._next, "No, at ten.")
        self.assertIs(self.decide("reminder.set", {"message": "tea", "when": "+2h"}, "What?", "Yes."), True)
        self.assertEqual(self.mouth.spoken[0], self.mouth.spoken[1])  # the whole question again

    def test_a_no_with_something_unclear_is_asked_about(self):
        wanted = "reminder.set", {"message": "tea", "when": "+2h"}
        self.assertIs(self.decide(*wanted, "No, it can.", "At ten."), False)
        self.assertEqual((self.mouth.spoken[1], self.talking._next), ("All right, not that. How should it be?", "At ten."))
        for then in ("No.", "Never mind.", None):
            self.assertIs(self.decide(*wanted, "That's wrong.", then), False)
            self.assertEqual(self.mouth.spoken[1], "All right, not that. How should it be?")
            self.assertIsNone(self.talking._next)
        for plain in ("No.", "No, thanks.", "No, stop.", "Don't.", "No, leave it."):
            self.assertIs(self.decide(*wanted, plain), False)
            self.assertEqual(len(self.mouth.spoken), 1, plain)

    def test_a_timer_for_something_with_a_comma(self):
        for text, wanted in (("Set a timer for the pancakes, three minutes.", (3, "pancakes")), ("Set a timer for the rice for ten minutes", (10, "rice")), ("Set a timer for twenty five minutes", (25, ""))):
            self.assertEqual(talk.named_timer(text), wanted)

    def test_the_ingredients_are_not_one_thing(self):
        from sakura import said
        prose = "Sure. Two eggs, one and a half cups flour, one cup milk, a pinch of salt and a teaspoon baking powder. Whisk the eggs and milk, stir in the rest, then fry spoonfuls in a pan, and serve."
        self.assertEqual(said.in_a_sentence(prose), ["Two eggs", "one and a half cups flour", "one cup milk", "a pinch of salt", "a teaspoon baking powder"])
        self.assertEqual(said.in_a_sentence("For a cake you need all-purpose flour, cocoa powder, sugar, eggs, and milk. That's it."), ["all-purpose flour", "cocoa powder", "sugar", "eggs", "milk"])
        self.assertEqual(said.in_a_sentence("You need tomatoes, onion, garlic, and a splash of cream or milk if you like it smooth.")[-1], "a splash of cream or milk")
        for other in ("Rinse the dal, boil it, add salt, then serve it.", "Canberra. It is a city, and quiet.", "I like it, you like it, he likes it, and we go."):
            self.assertEqual(said.in_a_sentence(other), [], other)
        self.assertIsNone(said.for_a_list("Put the ingredients on my shopping list."))
        self.assertTrue(talk.ALL_ON_LIST.fullmatch("put the ingredients on my shopping list"))

    def test_several_things_go_back_together_also_later(self):
        talking = self.talk("Yes.", session=Session())
        talking.answer("Add milk, eggs and bread to my shopping list.")
        talking.answer("How are you?")
        self.assertIn("Undone", talking.answer("Undo that."))
        self.assertIn("and the 2 before it", " ".join(self.mouth.spoken))
        self.assertIsNone(self.app.undo.latest_active())

    def test_a_new_copy_goes_back_by_voice(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"HOME": folder}):
            (Path(folder) / "a.txt").write_text("a")
            talking = self.talk("Yes.", session=Session())
            talking.answer("How are you?")
            made = self.app.executor.execute("files.copy", {"path": str(Path(folder) / "a.txt")}, actor="user", source="deterministic", ctx=self.app.executor.context())
            self.assertTrue(made.ok, made.error)
            self.assertIn("Undone", talking.answer("Undo that."))
            self.assertFalse(Path(made.output["to"]).exists())
            self.assertEqual(self.on_screen, [])

    def test_an_event_goes_an_hour_later(self):
        from sakura import said
        for text, wanted in (("Move my meeting with Ram an hour later.", ("my meeting with Ram", 60)), ("Push it back by thirty minutes", ("it", 30)), ("Make it half an hour earlier", ("it", -30)),
                             ("Postpone the gym by two hours", ("the gym", 120)), ("Move lunch forward an hour", None), ("Move every meeting an hour later", None)):
            self.assertEqual(said.pushed(text), wanted, text)
        session = Session()
        talking = self.talk(session=session)
        talking.answer("Add a meeting with Ram tomorrow at 2 pm for half an hour.")
        self.assertIn("15:00 to 15:30", talking.answer("Move my meeting with Ram an hour later."))
        self.assertIn("14:30 to 15:00", talking.answer("Make it half an hour earlier."))
        self.assertEqual(session.asked, [])

    def test_next_tuesday_where_it_is_plain(self):
        from sakura import said
        for ahead, plain in ((0, True), (-1 if datetime.now().weekday() else 0, True), (1 if datetime.now().weekday() < 6 else 0, datetime.now().weekday() == 6)):
            name = said.WEEK[(datetime.now().weekday() + ahead) % 7]
            self.assertEqual(said._in_two_days(f"call next {name} at ten") != f"call next {name} at ten", plain, name)

    def test_an_offer_is_no_claim(self):
        from sakura.truth import claims_it
        self.assertFalse(claims_it("Bored is fixable. Shall I put a little something on your calendar?"))
        self.assertTrue(claims_it("I put it on your calendar."))
        self.assertTrue(claims_it("I've put it on your calendar."))

    def test_save_it_is_a_yes_to_a_letter_only(self):
        letter = "drafts.write", {"to": "Asha", "subject": "Late", "body": "Ten minutes late.\n\nTake care,\n[Your name]"}
        self.assertIs(self.decide(*letter, "Save it."), True)
        self.assertIn("Take care. Shall I?", self.mouth.spoken[0])
        self.assertIs(self.decide("reminder.set", {"message": "tea", "when": "+2h"}, "Save it.", None), False)

    def test_remember_is_a_request_of_its_own(self):
        waiting = self.request("reminder.set", {"message": "tea", "when": "+2h"})
        for text in ("Remember that my key is under the mat.", "Every morning at eight tell me the weather.", "Stop telling me the weather every morning."):
            talking = self.talk(text)
            talking._all_mine = True
            self.assertIs(talking.approve(talking.session.approval_payload(self.app.approvals.get(waiting.approval_id))), False)
            self.assertEqual(talking._next, text)
        self.assertEqual(talk.spoken("Household.xlsx: 5.7 kB"), "Household.xlsx: 5.7 kilobytes.")

    def test_what_is_told_past_a_question_is_not_lost(self):
        waiting = self.request("reminder.set", {"message": "tea", "when": "+2h"})
        for said, following in ((["I'm bored.", "I have a headache."], "I have a headache."), (["Hm.", "I think so."], None), (["Hm.", "I would like that very much."], None)):
            talking = self.talk(*said)
            talking._all_mine = True
            self.assertIs(talking.approve(talking.session.approval_payload(self.app.approvals.get(waiting.approval_id))), False)
            self.assertEqual(talking._next, following)

    def test_what_was_misheard_is_never_a_yes(self):
        """What the recogniser made of short answers in six voices, with noise and echo."""
        for heard in ("Note.", "Jez.", "No, it can.", "No, I said fifty leav.", "six", "No, at half past sixth.", "Yes, it", ""):
            self.assertIsNot(talk.answer_of(heard), True, heard)

    def test_a_yes_over_her_own_question_does_not_count(self):
        waiting = self.request("reminder.set", {"message": "tea", "when": "+2h"})
        talking = self.talk(None, None)
        self.mouth.during = {"remind": "Yes.", "Remind": "Yes."}
        self.assertIs(talking.approve(talking.session.approval_payload(self.app.approvals.get(waiting.approval_id))), False)

    def test_after_an_early_yes_nobody_waits_for_words_that_were_heard(self):
        talking = self.talk()
        waited = []
        talking.clock = lambda: 100.0
        events = deque([{"event": "speech", "began": 28.8}])
        self.mouth.next = lambda timeout=None: waited.append(timeout) or (events.popleft() if events else None)
        talking._asking, self.mouth.saying, self.mouth.hears_only_others = True, "Remind you: tea. Shall I?", True
        self.assertTrue(talking._beside({"event": "heard", "text": "Yes, please.", "began": 28.8}))
        self.mouth.saying = ""
        self.assertIsNone(talking.hear(1.0))
        self.assertEqual(waited, [1.0, 1.0])
        events.append({"event": "speech", "began": 31.0})  # somebody really speaks now
        talking.hear(1.0)
        self.assertGreater(waited[-1], 30)

    def test_music_can_be_stopped_while_a_question_is_open(self):
        waiting = self.request("reminder.set", {"message": "tea", "when": "+2h"})
        payload = self.app.approvals.get(waiting.approval_id)
        for during, after, wanted in (({}, ("Stop the music.", "Yes."), True), ({"remind": "Stop the music."}, ("Yes.",), True), ({}, ("Paused the music.", "No."), False), ({}, ("Stop.",), False)):
            with self.subTest(after, during=during):
                talking = self.talk(*after)
                talking._all_mine, self.mouth.during, paused = True, dict(during), []

                def now(wanted, args, done, mouth=self.mouth, paused=paused):
                    paused.append(args["action"])
                    mouth.during = {}

                talking._now = now
                self.assertIs(talking.approve(talking.session.approval_payload(payload)), wanted)
                self.assertEqual(paused, ["pause"] if "music" in str((during, after)) else [])
                if paused:
                    self.assertEqual(self.mouth.spoken[-1], self.mouth.spoken[0])  # the whole question, once more

    def test_after_an_early_yes_she_asks_again_soon(self):
        waiting = self.request("reminder.set", {"message": "tea", "when": "+2h"})
        payload = self.app.approvals.get(waiting.approval_id)
        for early, after, wanted, spoken in (("Yes, please.", (None, "Yes."), True, 2), ("Yes, please.", (None, None), False, 2), ("No.", (), False, 1), ("No, thanks.", (), False, 1), ("So I told her", ("Yes.",), True, 1)):
            with self.subTest(early):
                talking = self.talk(*after)
                self.mouth.during = {"remind": early}
                self.assertIs(talking.approve(talking.session.approval_payload(payload)), wanted)
                self.assertEqual((len(self.mouth.spoken), self.mouth.spoken[-1] == "Yes, or no?"), (spoken, spoken == 2))
                self.assertIsNone(talking._next)

    def test_a_no_is_heard_while_the_screen_waits(self):
        waiting = self.request("shell.run", {"command": "echo hello"})
        payload = self.app.approvals.get(waiting.approval_id)
        for heard, given_up, leaving in (("No.", True, False), ("Never mind.", True, False), ("Goodbye.", True, True), ("Yes.", False, False), ("So I told her no", False, False)):
            with self.subTest(heard):
                talking = self.talk()
                talking._all_mine, talking._token = True, CancelToken()
                seen = []

                def decide(shown, talking=talking, heard=heard, seen=seen):
                    self.mouth.on_event({"event": "heard", "text": heard, "began": 9.0})
                    seen.append(talking.withdrawn.is_set())
                    return True

                talking.decide = decide
                self.assertIs(talking.approve(talking.session.approval_payload(payload)), not given_up)
                self.assertEqual((seen, talking._leaving), ([given_up], leaving))

    def test_the_dialog_closes(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        dialog = Path(folder.name) / "kdialog"
        dialog.write_text("#!/bin/sh\nexec sleep 20\n")
        dialog.chmod(0o755)
        payload = {"capability_id": "shell.run", "args": {}, "preview": {"effect": "x"}}
        gone = threading.Event()
        threading.Timer(0.3, gone.set).start()
        with mock.patch.dict("os.environ", {"PATH": f"{folder.name}:{os.environ['PATH']}"}):
            began = time.monotonic()
            self.assertIs(talk_cli._decide_on_desktop(payload, gone), False)
            self.assertLess(time.monotonic() - began, 5)
            dialog.write_text("#!/bin/sh\nexit 0\n")
            self.assertIs(talk_cli._decide_on_desktop(payload, threading.Event()), True)

    def test_an_addition_over_her_question_keeps_the_first_part(self):
        waiting = self.request("reminder.set", {"message": "tea", "when": "+2h"})
        talking = self.talk()
        payload = talking.session.approval_payload(self.app.approvals.get(waiting.approval_id))
        talking.session, talking._all_mine, talking._wanted, self.mouth.hears_only_others = Session(), True, "Remind me of tea.", True
        self.mouth.during = {"remind": "And one to buy stamps.", "Remind": "And one to buy stamps."}
        self.assertIs(talking.approve(payload), False)
        talking._ask(talking._next, CancelToken())
        self.assertIn("And one to buy stamps.\n(This changes or adds to my last request, which is not done: “Remind me of tea.”", talking.session.asked[0])

    def test_what_is_left_out_or_added_is_no_yes(self):
        for text in ("Take the rice off again.", "Leave out the salt.", "Leave the salt out.", "And milk too.", "Yes, and milk.", "Also add milk.", "Remove the rice.", "Yes, but without the rice."):
            self.assertTrue(talk.amends(text), text)
        for text in ("Yes.", "And yes.", "And?", "And then she left.", "Leave it.", "Take a picture.", "Yes, and that is fine.", "Yes, please."):
            self.assertFalse(talk.amends(text), text)
        waiting = self.request("reminder.set", {"message": "tea", "when": "+2h"})
        talking = self.talk("Take the tea off again.", "Yes.")
        self.assertIs(talking.approve(talking.session.approval_payload(self.app.approvals.get(waiting.approval_id))), False)
        self.assertEqual(talking._next, "Take the tea off again.")
        talking.session = Session()
        talking._wanted = "Remind me of tea and cake."
        talking._ask(talking._next, CancelToken())  # the model hears what it belongs to, once
        talking._ask("What time is it?", CancelToken())
        self.assertIn("Take the tea off again.\n(This changes or adds to my last request, which is not done: “Remind me of tea and cake.”", talking.session.asked[0])
        self.assertEqual(talking.session.asked[1:], ["What time is it?"])

    def test_what_was_lent_is_noted_and_taken_back(self):
        session = Session()
        self.talk("I lent Bikash 500 rupees yesterday.", "No.", "How much time is left?", "Goodbye.", session=session).converse()
        self.assertEqual(self.mouth.spoken[0], "Noted: Bikash owes you 500 rupees.")
        self.assertIn("Undone", self.mouth.spoken[1])
        self.assertEqual((session.asked, self.app.records.list("owed")), (["How much time is left?"], []))

    def test_what_is_paid_back_goes_to_the_one_debt_that_fits(self):
        session = Session()
        self.talk("He gave me back 200.", "I lent Bikash 500 rupees.", "He gave me back 200.", "Undo that.", "Bikash paid me back 200 rupees.", "He gave me back 900.", "I borrowed 100 rupees from Ram.", "I paid Ram back 100.",
                  "I lent Asha 50 rupees.", "She gave me back 50.", "Goodbye.", session=session).converse()
        self.assertEqual(session.asked, ["He gave me back 200.", "He gave me back 900.", "She gave me back 50."])  # nobody, too much, and one of two
        heard = " | ".join(self.mouth.spoken)
        for wanted in ("Noted: 200 rupees back from Bikash. 300 are still open.", "Undone", "Noted: 100 rupees paid back to Ram. All of it is settled."):
            self.assertIn(wanted, heard)
        self.assertEqual({each["title"]: each["open_amount"] for each in self.app.records.list("owed")}, {"Bikash": 300, "Ram": 0, "Asha": 50})
        self.mouth.spoken.clear()
        self.talk("Bacash gave me back 100.", "Goodbye.", session=session).converse()  # as it was heard once
        self.assertEqual(self.mouth.spoken[0], "Noted: 100 rupees back from Bikash. 200 are still open.")
        for asked, wanted in (("How much does Bicash owe me?", "Bikash owes you 200 rupees."), ("How much do I owe Ram?", "Nothing any more. You have paid Ram back."), ("Does Asha owe me anything?", "Asha owes you 50 rupees.")):
            self.assertEqual(answer_now(self.app, asked).answer, wanted)
        self.assertIsNone(answer_now(self.app, "How much does he owe me?"))

    def test_words_between_the_words(self):
        for text, wanted in (("Um, can you, uh, set a timer for, let's say, ten minutes?", "can you set a timer for ten minutes?"), ("Add eggs, um, milk and bread.", "Add eggs, milk and bread."), ("Let's say ten.", "Let's say ten.")):
            self.assertEqual(talk.tidy(text), wanted)
        session = Session()
        self.talk("Um, can you, uh, set a timer for, let’s say, ten minutes?", "Can you please cancel the timer?", session=session).converse(once=True)
        self.assertEqual((session.asked, self.mouth.spoken[0]), ([], "A timer for 10 minutes, from now."))

    def test_an_error_while_something_is_heard_does_not_end_the_listening(self):
        from sakura import ears

        hearing, said = ears.Ears.__new__(ears.Ears), io.StringIO()
        hearing.on_event = mock.Mock(side_effect=[ValueError("broken"), True])
        with contextlib.redirect_stderr(said):
            self.assertEqual([hearing._dealt_with({"event": "heard"}) for _ in range(2)], [False, True])
        self.assertIn("ValueError while something was heard: broken", said.getvalue())

    def test_a_running_timer_and_the_last_reminder_are_changed_at_once(self):
        talking = self.talk()
        due = lambda: [(each["payload"]["message"], each["due_at"]) for each in self.app.jobs.list("scheduled") if each["kind"] == "reminder"]  # noqa: E731
        talking._at_once("Set a timer for twenty minutes.")
        before = datetime.fromisoformat(due()[0][1])
        self.assertEqual(talking._at_once("Add five minutes."), "25 minutes left on the timer.")
        self.assertEqual(datetime.fromisoformat(due()[0][1]) - before, timedelta(minutes=5))
        self.assertEqual((talking._at_once("Stop the timer."), due()), ("The timer is off.", []))
        self.assertIsNone(talking._at_once("Add five minutes."), "no timer runs")
        self.assertIn("6:30 AM", talking._at_once("Set an alarm for six thirty tomorrow."))
        self.assertIn("7 AM", talking._at_once("Make it seven."))
        self.assertEqual(len(due()), 1, "the first one is gone")

    def test_a_clock_with_a_dot_as_the_recogniser_writes_it(self):
        for heard, meant in (
            ("Set an alarm for 6.30 tomorrow.", "Set an alarm for 6:30 tomorrow."), ("Make it 7.15.", "Make it 7:15."), ("Remind me at 10.45 p.m. to sleep", "Remind me at 10:45 p.m. to sleep"), ("Lunch from 12.30 to 1.30 to-morrow", "Lunch from 12:30 to 1:30 tomorrow"),
            ("I spent 6.30 at the shop", None), ("What is 6.30 times 2", None), ("Convert 6.30 kilos to pounds", None), ("Sales rose to 8.25 percent", None), ("Set it to 6.75", None), ("Is version 3.12 out", None), ("Go to 6.30.1", None),
        ):
            self.assertEqual(talk.tidy(heard), meant or heard)

    def test_twelve_hundred_is_heard_as_dollars(self):
        talking = self.talk()
        self.assertEqual(talking._at_once(talk.tidy("I paid$1,200 for electricity.")), "Noted: 1200 rupees for electricity. If you meant dollars, say so.")
        self.assertEqual([(each["amount"], each["currency"]) for each in self.app.captures.expenses()], [("1200", "NPR")])
        self.assertEqual(talking._at_once("I spent $25,000 on rent."), "Noted: 25000 rupees for rent. If you meant dollars, say so.")
        self.assertEqual(talking._at_once("I spent$3.50 on coffee."), "Noted: 350 rupees for coffee. If you meant 3.50 dollars, say so.")
        for text in ("I spent $300 on lunch.", "I paid $1,250 for a phone.", "I spent $3.99 on an app.", "I paid $1,200 for this and $300 for that"):
            self.assertIsNone(talking._at_once(text), text)

    def test_a_stop_that_is_misheard_still_stops_her(self):
        for heard in ("Start then.", "Stapen.", "Stopping.", "Start"):
            talking = self.talk()
            talking._all_mine, self.mouth.saying, self.mouth.hears_only_others = True, "It rains tomorrow in Kathmandu.", True
            talking._beside({"event": "heard", "text": heard, "began": 5.0})
            self.assertEqual((self.mouth.saying, talking._next), ("", None), heard)
        talking = self.talk()
        talking._all_mine, talking._asking, self.mouth.saying = True, True, "Start the backup. Shall I?"
        talking._beside({"event": "heard", "text": "Start it.", "began": 5.0})
        self.assertEqual(self.mouth.saying, "Start the backup. Shall I?", "a question is open: that may be a yes")

    def test_an_appointment_is_entered_at_once_and_taken_back(self):
        talking = self.talk()
        titles = lambda: [each["summary"] for each in self.app.calendar.list_events(from_date=date.today().isoformat())]  # noqa: E731
        self.assertRegex(talking._at_once("Put lunch with Asha in my calendar tomorrow at one."), r"^Lunch with Asha is in the calendar: tomorrow, .*, 13:00 to 14:00\.$")
        self.assertIn("already", talking._at_once("Lunch with Asha tomorrow at one."))
        self.assertRegex(talking._at_once("Call with the bank tomorrow at 1:30 pm."), r"13:30 to 14:30\. At that time there is also Lunch with Asha\.$")
        self.assertEqual(titles(), ["Lunch with Asha", "Call with the bank"])
        self.assertIn("Undone", talking._at_once("Undo that."))
        self.assertEqual(titles(), ["Lunch with Asha"])
        self.assertIsNone(talking._at_once("Cancel lunch tomorrow at one."))
        self.assertIsNone(talking._at_once("Dinner with a share on Friday at eight."), "nobody is known who is called so")
        self.app.contacts.add("Asha Karki")
        self.app.contacts.add("Harish")
        for heard, title in (("a share", "Asha"), ("a shah", "Asha"), ("Ashah", "Asha"), ("Hari", "Hari")):
            self.assertIn(f"Dinner with {title} is in", talking._at_once(f"Dinner with {heard} on Friday at eight."))
            talking._at_once("Undo that.")

    def test_a_stopwatch_tells_the_time_it_measured(self):
        talking = self.talk()
        with mock.patch("sakura.stopwatch.time.time") as now:
            now.return_value = 1000.0
            self.assertIn("no stopwatch", talking._at_once("Stop the stopwatch."))
            self.assertEqual(talking._at_once("Start a stopwatch."), "The stopwatch is running.")
            now.return_value = 1075.2
            self.assertEqual(talking._at_once("How long has the stopwatch been running?"), "1 minute 15 seconds so far.")
            now.return_value = 4602.0
            self.assertEqual(self.talk()._at_once("Stop the stop watch."), "1 hour 2 seconds.", "it runs on in another conversation")
            self.assertIn("no stopwatch", talking._at_once("Stop the stopwatch."))
        for text in ("Stop.", "Buy a stopwatch.", "Start the stopwatch app on my phone."):
            self.assertIsNone(stopwatch.meant(talk.words(text)), text)

    def test_all_that_is_worked_out_for_a_moved_event_is_left_out(self):
        self.assertLessEqual({"day", "time", "all", "minutes", "place", "title"}, talk.WORKED_OUT["calendar.move"])

    def test_keys_are_pressed_after_the_desktop_was_asked(self):
        talking = self.talk()
        with mock.patch.object(talk.keys, "run_process") as child:
            child.return_value.stdout = '{"asked": true, "token": "one"}'
            self.assertIn("say it once more", talking._at_once("Type Hello Asha."))
            self.assertIn("approve it at the screen", self.mouth.spoken[-1])
            said = len(self.mouth.spoken)
            child.return_value.stdout = '{"done": true, "token": "one"}'
            self.assertEqual(talking._at_once("Type Hello Asha."), "It is written.")
            self.assertEqual(json.loads(child.call_args.kwargs["input_text"]), {"token": "one", "text": "Hello Asha"})
            self.assertEqual(talking._at_once("Scroll down."), "Done.")
            self.assertEqual(len(self.mouth.spoken), said, "it asks only once")

    def test_a_voice_memo_is_what_was_said_until_the_end(self):
        talking = self.talk("Idea for the garden.", "Plant two apple trees", "and ask Hari for a spade. That's all.")
        self.assertEqual(talking._at_once("Record a voice memo."), "The voice memo is kept, 14 words.")
        [memo] = self.app.voice.list()
        self.assertEqual(memo["transcript"], "Idea for the garden. Plant two apple trees. and ask Hari for a spade.")
        self.assertFalse(talking._all_mine)
        self.assertRegex(answer_now(self.app, "What are my voice memos?").answer, r"^One voice memo:\n- (?:Today|Yesterday), \d\d:\d\d: Idea for the garden\.")
        self.assertRegex(answer_now(self.app, "Read my last voice memo.").answer, r"\d\d:\d\d: Idea for the garden\. Plant two apple trees\. and ask Hari for a spade\.$")
        self.assertIn("Undone", talking._at_once("Undo that."))
        self.assertEqual(self.app.voice.list(), [])
        self.assertEqual(self.talk("Something.", "Never mind.")._at_once("Take a note."), "I threw it away.")
        self.assertIn("heard nothing", self.talk(None)._at_once("Record a memo."))
        self.assertIn("4 words", self.talk("That's all I need.", None)._at_once("Record a memo."), "a sentence that only begins like the end")
        self.assertTrue(talk.MEMO.fullmatch("record of voice memo"), "how it is often heard")
        for text in ("Take a note that the key is under the mat.", "Show my voice memos.", "Record the song."):
            self.assertIsNone(talk.MEMO.fullmatch(talk.words(text)), text)

    def test_a_text_that_was_reworded_keeps_its_name(self):
        """An invitation was saved as "it shorter"."""
        (self.tmp / "Documents").mkdir(parents=True, exist_ok=True)
        at_home = mock.patch.dict(os.environ, {"HOME": str(self.tmp), "XDG_DATA_HOME": str(self.tmp / "data")})
        at_home.start()
        self.addCleanup(at_home.stop)
        talking = self.talk()
        history, of = talking.session.history, talking.session.conversation_id
        for asked, answer in (("Write an invitation to the party of my daughter on Sunday.", "Dear parents, you are all invited to the party on Sunday."), ("Make it shorter", "Dear parents, come to the party on Sunday."), ("And now in Nepali", "Dear parents, the party is on Sunday, please come.")):
            history.append(of, "user", asked)
            history.append(of, "assistant", answer, {})
        self.assertEqual(talking._at_once("Save it as a file."), "It is saved as invitation to the party of my daughter in Documents.")
        self.assertIn("please come", (self.tmp / "Documents/invitation to the party of my daughter.txt").read_text())

    def test_a_moment_that_nobody_here_can_see(self):
        """"Remind me when I leave the house to take the umbrella" was answered with the weather."""
        for text, found in (("Remind me when I leave the house to take the umbrella.", ("take the umbrella", "when you leave the house")), ("Remind me to call mum when I'm home", ("call mum", "when you are home")), ("Remind me if it rains to close my window", ("close my window", "if it rains")),
                            ("Remind me to ask Ram when he is coming", None), ("Remind me once a week to call mum", None), ("Remind me before the meeting to print the plan", None), ("Remind me before I leave to lock the door", ("lock the door", "when you leave")), ("Remind me at five pm to take the umbrella", None), ("Remind me to buy milk tomorrow at 5 pm", None), ("When do I leave the house?", None)):
            with self.subTest(text):
                self.assertEqual(said.unseen(text), found)
        talking = self.talk("Tomorrow at eight am.")
        self.assertRegex(talking._at_once("Remind me when I leave the house to take the umbrella."), r"^I will remind you tomorrow at 8 AM: Take the umbrella\.")
        self.assertEqual(self.mouth.spoken[0], "I cannot tell when you leave the house. At what time shall I remind you to take the umbrella?")
        self.assertEqual(self.talk("No.")._at_once("Remind me to close my window if I leave."), "All right, no reminder.")
        self.assertIn("nothing is set", self.talk("The blue one.")._at_once("Remind me when I leave to take my keys."))
        for text, feed in (("Do I need an umbrella?", "weather"), ("Should I take my umbrella?", "weather"), ("I lost my umbrella", None), ("Remind me to take the umbrella", None), ("Add an umbrella to my shopping list", None)):
            self.assertEqual(feed_for(text), feed, text)

    def test_slept_badly(self):
        for text, hours in (("I slept badly, only five hours", 5), ("I slept really well last night, eight hours", 8), ("I slept well for about six hours", 6), ("I slept seven hours", 7), ("I slept badly", None)):
            with self.subTest(text):
                self.assertEqual(said.slept(text), hours)

    def test_who_stumbles_or_corrects_themselves(self):
        for heard, meant in (("Set a timer for ten, no, fifteen minutes.", "Set a timer for fifteen minutes."), ("timer for fifteen minutes, no wait, twenty", "timer for twenty minutes"), ("wake me up at six thirty no make that seven", "wake me up at seven"),
                             ("Wake me up at six pm no seven", "Wake me up at seven pm"), ("um can you uh put dinner with asha on friday no wait saturday at seven", "can you put dinner with asha on saturday at seven"), ("Remind me at 5:30, sorry, 6:30 to eat", "Remind me at 6:30 to eat"),
                             ("i need to i need to buy a charger", "i need to buy a charger"), ("Is there, is there anything on Sunday?", "Is there anything on Sunday?"), ("delete the uh the reminder", "delete the reminder"), ("remind me tomorrow at like ten ish", "remind me tomorrow at ten"),
                             ("hey so what time is it in uh in london", "what time is it in london"), ("can you like tell me the time", "can you tell me the time")):
            with self.subTest(heard):
                self.assertEqual(talk.tidy(heard), meant)
        for text in ("No, at ten", "At ten no one came", "His number is 98 41 41 41 23", "nine eight four one one four", "The one that that shop sells", "What it is is a mess", "I had had enough", "Is it Friday? No.", "I want two no more",
                     "Call Ram, no, call Sita", "So long and thanks", "again and again and again", "i spent four hundred no four fifty on lunch", "bye bye", "Hey Sakura, what time is it"):
            with self.subTest(text):
                self.assertEqual(talk.tidy(text), text)

    def test_said_a_little_differently(self):
        today = date(2026, 12, 30)
        for text, day in (("can you tell me what i have tomorrow", "2026-12-31"), ("tell me what i have tomorrow", "2026-12-31"), ("is there anything on sunday", "2027-01-03"), ("could you please show me what's on Friday", "2027-01-01"), ("show me what's on friday", "2027-01-01")):
            with self.subTest(text):
                found = everyday.meant(text, today)
                self.assertEqual((found and found.args.get("from_day")), day)
        self.assertEqual(everyday.meant("is there anything on the shopping list", today).capability, "todo.board")  # and not the calendar
        for text in ("anything on tv tonight", "do i have anything on my chest"):
            self.assertIsNone(everyday.meant(text, today), text)
        now = datetime(2026, 12, 30, 12)
        for text, when in (("remind me to call the bank tomorrow at ten", "tomorrow at 10 am"), ("Remind me tomorrow at three to eat", "tomorrow at 3 pm"), ("remind me on friday at nine to pay rent", "on friday at 9 am"), ("remind me tomorrow at six to run", None), ("remind me at ten to pack for tomorrow", None),
                           ("remind me every friday at ten to pay", None)):
            with self.subTest(text):
                self.assertEqual((said.reminder(said.next_hour(text, now)) or {}).get("when"), when)
        self.assertEqual(_resolve_timezone("london right now"), "Europe/London")

    def test_an_event_and_a_reminder_before_it(self):
        monday = date.today() + timedelta(days=(7 - date.today().weekday()) or 7)
        due = lambda: sorted(datetime.fromisoformat(each["due_at"]).astimezone().replace(tzinfo=None) for each in self.app.jobs.list("scheduled") if each["kind"] == "reminder")  # noqa: E731
        talking = self.talk(session=Session())
        said_ = talking.answer(f"Put dentist on {monday:%B} {monday.day} at three pm and remind me an hour before.")
        self.assertRegex(said_, r"^Dentist is in the calendar: .*15:00 to 16:00\. I will remind you .* at 2 PM: Dentist, Monday at 15:00\.$")
        self.assertEqual(due(), [datetime(monday.year, monday.month, monday.day, 14)])
        talking.answer("Undo that.")
        self.assertEqual((due(), talking.session.asked), ([], []))
        talking.answer("Put lunch with Asha on Monday at one pm.")
        talking.answer("Actually make it two.")
        self.assertRegex(talking.answer("And remind me half an hour before."), "I will remind you .* at 1:30 PM: Lunch with Asha")
        self.assertEqual(talking.session.asked, [])

    def test_small_things_that_went_to_the_model(self):
        from sakura.phonebox import board

        talking = self.talk(session=Session())
        self.app.records.add("task", "Renew my passport")
        self.app.records.add("task", "Send the report to Hari")
        self.assertEqual(talking.answer("I finished the passport thing."), "Done: renew my passport.")
        self.assertEqual(talking.answer("Mark send the report as done."), "Done: send the report to Hari.")
        self.assertEqual([each["title"] for each in self.app.records.list("task") if not each["closed_at"]], [])
        self.assertEqual(talking.answer("We're out of coffee."), "Coffee is on your Shopping list.")
        talking.answer("Clear the shopping list.")
        self.assertEqual(talking.answer("Clear the shopping list."), "Your Shopping list is empty already.")
        self.assertRegex(talking.answer("Make a new list called holiday."), "^What goes on the holiday list first")
        self.assertEqual(talking.answer("Add sunscreen to the holiday list."), "Sunscreen is on your Holiday list.")
        self.assertEqual(board(self.app, "Holiday")["open"], ["sunscreen"])
        self.assertEqual(talking.answer("Make a holiday list."), "You have a Holiday list already.")
        self.assertRegex(talking.answer("I walked 5000 steps."), r"^Noted: 5,?000 steps\. ")
        self.assertEqual(talking.session.asked, [])

    def test_what_only_sounds_like_them(self):
        now = datetime(2026, 12, 30, 12)
        for text in ("We're out of time", "I am out of the office", "I need more time", "We're out of medicine", "we need more people"):
            self.assertIsNone(said.ran_out(text), text)
        for text in ("Make a new list", "make a to do list", "Make a list of all files", "make a list called holiday with sunscreen"):
            self.assertIsNone(said.an_empty_list(text), text)
        for text in ("Hari is done", "I'm done with Hari", "the wash is not done", "I almost finished the passport thing", "Set the timer off", "it is done"):
            self.assertIsNone(said.is_done(text), text)
        self.assertEqual((said.event("Book the dentist for Thursday at 9 am", now) or {}).get("start"), "2026-12-31T09:00")
        for text in ("Book a flight for Thursday at 9 am", "Book a table for Friday at 7 pm"):  # nothing was booked anywhere
            self.assertIsNone(said.event(text, now), text)
        self.assertEqual(told.phone("Add Asha Rai, phone 9841234567"), ("Asha Rai", "9841234567"))
        self.assertIsNone(told.phone("Add milk number 7"))

    def test_the_day_after_and_easter(self):
        today = date(2026, 12, 30)
        for text, says in (("What day is it tomorrow", "Tomorrow is Thursday, 31 December 2026."), ("What day was yesterday", "Yesterday was Tuesday, 29 December 2026."), ("When is Easter", "Easter Sunday is on 28 March 2027."), ("When is Easter in 2025", "Easter Sunday was on 20 April 2025.")):
            with self.subTest(text):
                self.assertTrue(everyday.meant(text, today).say({}).startswith(says))
        self.assertEqual([f"{everyday.easter(year):%m-%d}" for year in (2000, 2008, 2016, 2024, 2025, 2026, 2027, 2038)], ["04-23", "03-23", "03-27", "03-31", "04-20", "04-05", "03-28", "04-25"])

    def test_questions_with_one_exact_answer(self):
        talking = self.talk(session=Session())
        self.assertEqual(talking.answer("We need toilet paper."), "Toilet paper is on your Shopping list.")
        self.assertEqual(talking.answer("Is toilet paper on the shopping list?"), "Yes, toilet paper is on your Shopping list.")
        self.assertEqual(talking.answer("Is milk on the shopping list?"), "No, milk is not on your Shopping list.")
        self.assertEqual(talking.answer("Do we need anything from the store?"), "On your Shopping list: toilet paper.")
        self.assertEqual(talking.answer("I need batteries."), "Batteries are on your Shopping list.")
        self.assertEqual(talking.answer("I need to buy batteries."), "Batteries are on your shopping list already.")
        talking.answer("I owe Hari 500 rupees.")
        self.assertEqual(talking.answer("How much do I owe?"), "You owe Hari 500 rupees.")
        self.assertRegex(talking.answer("I gave Hari his money back."), "^Noted: 500 rupees paid back to Hari")
        talking.answer("Set a pasta timer for nine minutes.")
        self.assertEqual(talking.answer("How long on the pasta?"), "9 minutes left for the pasta.")
        self.assertEqual(talking.answer("Add two minutes to the pasta timer."), "11 minutes left for the pasta.")
        self.assertEqual(talking.answer("What's half of 750?"), "Half of 750 is 375.")
        self.assertEqual(talking.session.asked, [])

    def test_one_reminder_by_its_name(self):
        talking = self.talk("Yes.", session=Session())
        coming = lambda: [str(each["payload"]["message"]) for each in self.app.jobs.list("scheduled") if each["kind"] == "reminder"]  # noqa: E731
        self.assertRegex(talking.answer("Remind me about the gas bill on the fifth."), r"^I will remind you on \w+ 5 \w+ at 9 AM: Gas bill\.$|^I will remind you (?:today|tomorrow) at 9 AM: Gas bill\.$")
        self.assertRegex(talking.answer("When is the gas bill reminder?"), r"^Gas bill: .* at 9 AM\.$")
        self.assertRegex(talking.answer("Change the gas reminder to the sixth."), "^I will remind you .* at 9 AM instead: Gas bill")
        talking.answer("Remind me to stretch every hour.")
        self.assertRegex(talking.answer("When is the stretch reminder?"), "^Stretch: .*, and it repeats")
        self.assertRegex(talking.answer("Stop reminding me to stretch."), "^Cancelled: Stretch")
        self.assertEqual(coming(), ["Gas bill"])
        self.assertEqual(talking.session.asked, [])

    def test_a_reminder_that_just_came(self):
        talking = self.talk(session=Session())
        talking.answer("Remind me again in an hour.")
        self.assertEqual(len(talking.session.asked), 1)  # nothing came yet, so nobody knows what is meant
        job = self.app.jobs.submit_reminder("Call the bank", due_at="+5m")
        now = datetime.now(timezone.utc)
        self.app.db.conn.execute("UPDATE jobs SET state = 'succeeded', finished_at = ? WHERE id = ?", ((now - timedelta(hours=3)).isoformat(), job["id"]))
        talking.answer("Snooze that for ten minutes.")
        self.assertEqual(len(talking.session.asked), 2)  # that was this morning
        self.app.db.conn.execute("UPDATE jobs SET finished_at = ? WHERE id = ?", ((now - timedelta(minutes=2)).isoformat(), job["id"]))
        self.assertRegex(talking.answer("Snooze that for ten minutes."), "^I will remind you .*: Call the bank\\.$")
        self.assertEqual(len(talking.session.asked), 2)

    def test_habits_and_a_mail_address(self):
        talking = self.talk("Yes.", session=Session())
        self.assertEqual(talking.answer("I meditated today."), "Noted: meditation, today.")
        self.assertEqual(talking.answer("How often did I meditate this week?"), "Meditation: on 1 day this week.")
        talking.answer("Hari's email is hari at example dot org.")
        self.assertEqual([each["emails"] for each in self.app.contacts.list()], [["hari@example.org"]])
        self.assertEqual(talking.session.asked, [])

    def test_reminders_that_only_sound_alike(self):
        now = datetime(2026, 12, 30, 12)
        for text, message in (("remind me to ask about the rent on friday", "Ask about the rent"), ("remind me about lunch at one pm", "Lunch"), ("Remind me to think of a plan tomorrow", "Think of a plan"), ("remind me about it at five", None)):
            with self.subTest(text):
                self.assertEqual((said.reminder(said.next_hour(text, now)) or {}).get("message"), message)
        self.assertIsNone(said.remind_no_more("Don't remind me about that"))
        self.assertIsNone(told.habit("I exercised my right"))
        self.assertIsNone(told.mail("Hari's email is broken"))
        self.assertEqual(said.moves("Move lunch to the sixth at one", now), ("lunch", date(2027, 1, 6), (1, 0, "")))

    def test_the_reminder_goes_with_its_appointment(self):
        talking = self.talk(session=Session())
        day = (datetime.now() + timedelta(days=9)).date()
        at = lambda day_, clock: datetime.fromisoformat(f"{day_}T{clock}").astimezone()
        self.app.calendar.add_event("Dentist", at(day, "15:00").isoformat(), end=at(day, "16:00").isoformat())
        for text, clock in ((f"Dentist, {day:%A} at 15:00", "14:00"), ("Call the dentist about the bill", "10:00"), ("Dentist in the phone book", "09:00")):
            self.app.jobs.submit_reminder(text, due_at=at(day, clock).astimezone(timezone.utc).isoformat(timespec="seconds"))
        rings = lambda: sorted((each["payload"]["message"], f"{datetime.fromisoformat(each['due_at']).astimezone():%F %H:%M}") for each in self.app.jobs.list("scheduled"))
        before, later = rings(), day + timedelta(days=1)
        run = lambda tool, **args: self.app.executor.execute(tool, args, actor="user", source="cli", ctx=self.app.executor.context())
        moved = run("calendar.move", what="dentist", day=later.isoformat(), time="16:30")
        self.assertEqual(moved.status, "succeeded", moved.error)
        self.assertEqual(rings(), [("Call the dentist about the bill", f"{day} 10:00"), ("Dentist in the phone book", f"{day} 09:00"), (f"Dentist, {later:%A} at 16:30", f"{later} 15:30")])
        self.assertIn("undone", talking.answer("Undo that.").lower())
        self.assertEqual(rings(), before)
        shown = self.app.registry.get("calendar.cancel").preview({"what": "dentist"}, self.app.executor.context())
        self.assertIn("Its reminder of", shown["effect"])
        self.assertEqual(run("calendar.cancel", what="dentist").status, "succeeded")
        self.assertEqual([each[0] for each in rings()], ["Call the dentist about the bill", "Dentist in the phone book"])
        talking.answer("Undo that.")
        self.assertEqual((rings(), len(self.app.calendar.list_events())), (before, 1))

    def test_an_appointment_with_a_reminder_is_still_one_thing(self):
        monday = date.today() + timedelta(days=7 - date.today().weekday() or 7)
        talking = self.talk("Yes.", session=Session())
        self.assertIn("Dentist", talking.answer(f"Book the dentist on {monday:%A} at three."))
        self.app.calendar.add_event("Dentist checkup", f"{monday + timedelta(days=2)}T10:00", end=f"{monday + timedelta(days=2)}T11:00")
        self.assertIn("I will remind you", talking.answer("And remind me an hour before."))
        self.assertIn("Its reminder moved with it.", talking.answer("Move the dentist to Tuesday at four."))
        ring, = self.app.jobs.list("scheduled")
        self.assertEqual((ring["payload"]["message"], f"{datetime.fromisoformat(ring['due_at']).astimezone():%a %H:%M}"), ("Dentist, Tuesday at 16:00", "Tue 15:00"))
        self.assertRegex(talking.answer("Cancel the dentist."), "^Cancelled: Dentist, .*and its reminder.$")
        self.assertEqual(([each["summary"] for each in self.app.calendar.list_events()], self.app.jobs.list("scheduled"), talking.session.asked), (["Dentist checkup"], [], []))
        talking.answer("Undo that.")
        self.assertEqual((len(self.app.calendar.list_events()), len(self.app.jobs.list("scheduled"))), (2, 1))

    def test_two_reminders_in_one_sentence(self):
        now = datetime(2026, 12, 30, 12)
        for text, told_ in (("Remind me to call Hari at five and Asha at six.", [("Call Hari", "at 5:00 pm"), ("Call Asha", "at 6:00 pm")]), ("remind me to take my pills at 9 pm and to lock the door at ten", [("Take my pills", "at 9 pm"), ("Lock the door", "at 10:00 pm")]),
                            ("remind me tomorrow to call Hari at nine and pay rent at 11", [("Call Hari", "tomorrow at 9 am"), ("Pay rent", "tomorrow at 11 am")]), ("remind me to call Hari at five, Asha at six and Ram at seven", [("Call Hari", "at 5:00 pm"), ("Call Asha", "at 6:00 pm"), ("Call Ram", "at 7:00 pm")])):
            with self.subTest(text):
                self.assertEqual([(each["message"], each["when"]) for each in said.reminders(text, now) or []], told_)
        self.assertEqual(said.reminders("remind me to be at the office at five and home at six", now), [])  # "be home": the model puts that better, and one reminder would be wrong
        for text in ("Remind me to buy milk and eggs at five", "remind me to call Hari and Asha at six", "remind me to call Hari at five and tell Asha at the office"):
            self.assertIsNone(said.reminders(text, now), text)
        talking = self.talk(session=Session())
        self.assertRegex(talking.answer("Remind me to call Hari at 5 pm and Asha at 6 pm."), "^I will remind you .* at 5 PM: Call Hari. I will remind you .* at 6 PM: Call Asha.$")
        self.assertEqual(sorted(each["payload"]["message"] for each in self.app.jobs.list("scheduled")), ["Call Asha", "Call Hari"])
        talking.answer("Undo that.")
        self.assertEqual((self.app.jobs.list("scheduled"), talking.session.asked), ([], []))

    def test_a_report_with_more_on_one_day(self):
        self.assertEqual(said.each_day_and_also("Every weekday at eight tell me what I have today, and on Fridays also what I spent this week."),
                         [{"wants": ["what I have today"], "at": "08:00", "days": "weekday"}, {"wants": ["what I spent this week"], "at": "08:00", "days": "friday"}])
        self.assertEqual((said.each_day("every evening at eight tell me the news") or {}).get("at"), "20:00")
        self.assertIsNone(said.each_day("every day at three tell me the news"))
        talking = self.talk(session=Session())
        answer = talking.answer("Every weekday at eight tell me what I have today, and on Fridays also what I spent this week.")
        self.assertEqual(talking.session.asked, [])
        self.assertIn("your day", answer)
        self.assertIn("what you spent", answer)

    def test_off_a_list_by_a_part_of_its_name(self):
        for each in ("Balloons and decorations", "Party hats", "Paper plates", "Paper cups"):
            talk.board(self.app, "Party", add=[each])
        talking = self.talk()
        self.assertEqual(talking._at_once("Take the balloons off again."), "Balloons and decorations: off your Party list.")
        self.assertIsNone(talking._list_with("", "paper", loosely=True), "which of the two?")
        self.assertIsNone(talking._list_with("", "hats"), "and what was bought is only what is called so")
        self.assertNotIn("off your", str(talking._at_once("Delete the hats.")), "without a word of a list it may be anything")

    def test_the_answer_that_was_given_is_saved_word_for_word(self):
        (self.tmp / "Documents").mkdir(parents=True, exist_ok=True)
        at_home = mock.patch.dict(os.environ, {"HOME": str(self.tmp), "XDG_DATA_HOME": str(self.tmp / "data")})
        at_home.start()
        self.addCleanup(at_home.stop)
        talking = self.talk()
        history, of = talking.session.history, talking.session.conversation_id
        answer = "- a warm jacket\n- good shoes\n- a power bank\n- the tickets"
        history.append(of, "user", "Write me a packing list for three days in Pokhara.")
        history.append(of, "assistant", answer, {"tools": ["memory.search"]})
        self.assertEqual(talking._at_once("Save that as a file."), "It is saved as packing list for three days in pokhara in Documents.")
        file = self.tmp / "Documents/packing list for three days in pokhara.txt"
        self.assertEqual(file.read_text(), answer + "\n")
        self.assertIn("Undone", talking._at_once("Undo that."))
        self.assertFalse(file.exists())
        self.assertIn("saved as bag", talking._at_once("Save it as a file called bag."), "undoing is not an answer to save")
        self.assertEqual(talking._at_once("Put that on my shopping list."), "4 things are on your Shopping list now, from a warm jacket to the tickets.")
        self.assertEqual(talk.board(self.app, "Shopping")["open"], ["a warm jacket", "good shoes", "a power bank", "the tickets"])
        self.assertRegex(talking._at_once("Undo that."), "Undone, all 4: from put a warm jacket .* to put the tickets")
        self.assertEqual((board_of(self.app, "Shopping") and talk.board(self.app, "Shopping")["open"]) or [], [])
        history.append(of, "user", "What do I need for dal bhat?")
        history.append(of, "assistant", "Here is a list for four people:\n\nDry things:\nRice, 1.5 kg\nRed lentils\n**Spices:**\nSalt\n\nShall I put them on your list?")
        self.assertIn("3 things are on your Shopping list now, from Rice, 1.5 kg to Salt", talking._at_once("Add them to the shopping list."))
        talking._at_once("Undo that.")
        history.append(of, "user", "Give me a list of cities.")
        history.append(of, "assistant", "Kathmandu, Pokhara, Patan, Bhaktapur, Butwal, Dharan and Birgunj.")
        self.assertIn("saved as my cities", talking._at_once("Save it as a file called My cities."))
        self.assertIsNone(talking._at_once("Put those on my shopping list."), "no list")
        history.append(of, "user", "Turn it down.")
        history.append(of, "assistant", "The volume is at thirty percent now.", {"tools": ["sound.set_volume"]})
        self.assertIsNone(talking._at_once("Save that as a file."), "it tells what was done")

    def test_dictation_writes_sentence_by_sentence(self):
        (self.app.paths.data_dir / "keys-token").write_text("one")
        with mock.patch.object(talk.keys, "run_process") as child:
            child.return_value.stdout = '{"done": true, "token": "one"}'
            self.assertEqual(self.talk("Dear Asha,", "New line.", "thank you for the book. That's all.")._at_once("Start dictation."), "7 words are written.")
            self.assertEqual([json.loads(each.kwargs["input_text"])["text"] for each in child.call_args_list], ["Dear Asha,", " thank you for the book."])
            self.assertIn("I never press Enter. Please do that yourself, and go on.", self.mouth.spoken)
            child.return_value.stdout = '{"error": "it was not allowed at the screen", "token": ""}'
            self.assertIn("not allowed", self.talk("Hello.", "Again.")._at_once("Start dictation."))

    def test_every_two_hours_is_not_every_hour(self):
        talking = self.talk()
        self.assertRegex(talking._at_once("Remind me to drink water every two hours."), r"^I will remind you every 2 hours, first .*: Drink water\.$")
        [job] = [each for each in self.app.jobs.list("scheduled") if each["kind"] == "reminder"]
        self.assertEqual(job["interval_seconds"], 7200)
        self.assertIn("every 2 hours", answer_now(self.app, "What reminders do I have?").answer)
        for every, seconds, months, named in (("other day", 172800, None, "2 days"), ("2 weeks", 1209600, None, "2 weeks"), ("3 months", 90 * 86400, 3, "3 months"), ("90 minutes", 5400, None, "90 minutes"), ("month", 30 * 86400, 1, "month"), ("year", 365 * 86400, 12, "year")):
            with self.subTest(every):
                done = self.app.executor.execute("reminder.set", {"message": f"check {named}", "when": "2030-01-31 09:00", "every": every}, actor="user", source="deterministic", ctx=self.app.executor.context())
                self.assertEqual((done.status, done.output["every"]), ("succeeded", named), done.error)
                job = self.app.jobs.get(done.output["id"])
                self.assertEqual((job["interval_seconds"], job["payload"].get("months") if months else None), (seconds, months))
                self.assertIn(f"every {named}", answer_now(self.app, "What reminders do I have?").answer)
        for every in ("minute", "2 minutes", "0 days"):
            self.assertNotEqual(self.app.executor.execute("reminder.set", {"message": "x", "when": "+1h", "every": every}, actor="user", source="deterministic", ctx=self.app.executor.context()).status, "succeeded", every)

    def test_only_in_the_hours_that_were_said(self):
        talking = self.talk()
        self.assertRegex(talking._at_once("Remind me to stretch every hour between nine and five."), r"^I will remind you every hour between 09:00 and 17:00, first .*: Stretch\.$")
        [job] = [each for each in self.app.jobs.list("scheduled") if each["kind"] == "reminder"]
        due, hours = datetime.fromisoformat(job["due_at"]), []
        for _ in range(20):
            hours.append(due.astimezone().strftime("%H:%M"))
            due = next_time(due, job["interval_seconds"], job["payload"])
        self.assertTrue(all("09:00" <= each <= "17:00" for each in hours), hours)
        self.assertGreaterEqual(hours.count("09:00"), 2, "the next day begins at nine")
        self.assertIn("every hour between 09:00 and 17:00", answer_now(self.app, "What reminders do I have?").answer)
        self.assertRegex(answer_now(self.app, "What do I have next week?").answer, r"Every day: Stretch, every hour$")
        done = self.app.executor.execute("reminder.set", {"message": "x", "when": "+1h", "every": "day", "between": "9:00-17:00"}, actor="user", source="deterministic", ctx=self.app.executor.context())
        self.assertIn("hours of the day are for", done.error)
        move = lambda **args: self.app.executor.execute("reminder.move", {"what": "Stretch", **args}, actor="user", source="deterministic", ctx=self.app.executor.context())  # noqa: E731
        for args, every in (({"between": "9:00-16:00"}, "hour between 09:00 and 16:00"), ({"every": "2 hours"}, "2 hours between 09:00 and 16:00"), ({"every": "day", "when": "10:00"}, "day")):
            done = move(**args)
            self.assertEqual((done.status, (done.output or {}).get("every")), ("succeeded", every), done.error)
        self.assertIn("no hours of the day", move(between="9:00-16:00").error)

    def test_certain_hours_on_certain_days(self):
        talking = self.talk()
        self.assertRegex(talking._at_once("Remind me to stretch every two hours on weekdays between nine and five."), r"^I will remind you every 2 hours on weekdays between 09:00 and 17:00, first ")
        self.assertRegex(talking._at_once("Remind me every hour on Monday and Thursday to stand up."), r"^I will remind you every hour on Monday and Thursday, first ")
        for job in (each for each in self.app.jobs.list("scheduled") if each["kind"] == "reminder"):
            due = datetime.fromisoformat(job["due_at"])
            for _ in range(60):
                here = due.astimezone()
                if job["payload"].get("workdays"):
                    self.assertTrue(here.weekday() < 5 and "09:00" <= f"{here:%H:%M}" <= "17:00", here)
                else:
                    self.assertIn(here.weekday(), (0, 3))
                due = next_time(due, job["interval_seconds"], job["payload"])
        told = answer_now(self.app, "What reminders do I have?").answer
        self.assertIn("every 2 hours on weekdays between 09:00 and 17:00", told)
        self.assertIn("every hour on Monday and Thursday", told)
        done = self.app.executor.execute("reminder.move", {"what": "Stretch", "between": "10:00-16:00"}, actor="user", source="deterministic", ctx=self.app.executor.context())
        self.assertEqual(done.output["every"], "2 hours on weekdays between 10:00 and 16:00", done.error)
        done = self.app.executor.execute("reminder.move", {"what": "Stretch", "every": "mon,wed"}, actor="user", source="deterministic", ctx=self.app.executor.context())
        self.assertEqual(done.output["every"], "2 hours on Monday and Wednesday between 10:00 and 16:00", done.error)
        done = self.app.executor.execute("reminder.move", {"what": "Stretch", "every": "mon,wed", "when": "10:00"}, actor="user", source="deterministic", ctx=self.app.executor.context())
        self.assertEqual(done.output["every"], "Monday and Wednesday", done.error)

    def test_the_newest_mail_is_read_at_once(self):
        self.assertIn("I have no mail yet", answer_now(self.app, "Read me the latest email.").answer)
        self.assertIn("I have no mail yet", answer_now(self.app, "Do I have any new mail?").answer)
        self.app.mail.add(from_email="old@example.com", subject="Old", body="Old text", received_at="2026-12-01T08:00:00+00:00")
        self.app.mail.add(from_email="asha@example.com", from_name="Asha", subject="Lunch", body="Are you free on Friday?\n> earlier words\nAsha", received_at="2026-12-28T08:00:00+00:00")
        self.assertRegex(answer_now(self.app, "Read me the latest email.").answer, r"^From Asha, .*: Lunch\.\nAre you free on Friday\?\nAsha$")
        self.assertEqual(answer_now(self.app, "Do I have any new mail?").answer, "2 messages are unread. The newest is from Asha: Lunch.")
        self.assertTrue(self.app.registry.get("mail.newest").model_local_only)

    def test_the_one_that_fits_is_moved_and_cancelled_at_once(self):
        talking, day = self.talk("Yes."), date.today() + timedelta(days=9)
        named = f"{day:%A %-d %B}"
        add = lambda title, hour, on=day: self.app.calendar.add_event(title, f"{on}T{hour:02d}:00", f"{on}T{hour + 1:02d}:00")  # noqa: E731
        add("Lunch with Asha", 13)
        add("Dentist", 10)
        add("Meeting with Hari", 14)
        when = lambda title: next((datetime.fromisoformat(each["start"]).astimezone().strftime("%Y-%m-%dT%H:%M") for each in self.app.calendar.list_events() if each["summary"] == title), None)  # noqa: E731
        later = day + timedelta(days=30)
        self.assertRegex(talking._at_once(f"Move lunch with Asha to {later:%B} {later.day} at one."), r"^Lunch with Asha is now on .*, 13:00 to 14:00\.$")
        self.assertEqual(when("Lunch with Asha"), f"{later}T13:00")
        self.assertRegex(talking._at_once("Move my dentist appointment to three."), r"^Dentist is now on .*, 15:00 to 16:00\.$")
        self.assertRegex(talking._at_once("Change the dentist to half past two."), r"14:30 to 15:30\. At that time there is also Meeting with Hari\.$")
        self.assertIn("Undone", talking._at_once("Undo that."))
        self.assertEqual(when("Dentist"), f"{day}T15:00")
        self.assertRegex(talking._at_once(f"Cancel the dentist on {named}."), r"^Cancelled: Dentist, on ")
        self.assertRegex(self.mouth.spoken[-1], r"Shall I\?$")
        self.assertIsNone(when("Dentist"))
        self.assertIn("Undone", talking._at_once("Undo that."))
        self.assertEqual(when("Dentist"), f"{day}T15:00")
        add("Meeting with Bikash", 9)
        for text in ("Cancel the meeting.", "Move the meeting to four.", "Cancel lunch with Bikash.", "Cancel it.", "Move the dentist to seven.", "Move the dentist to the attic.", "Cancel my subscription."):
            self.assertIsNone(talking._at_once(text), text)
        self.app.calendar.add_event("Yoga", f"{day}T07:00", f"{day}T08:00", repeats="week")

    def test_a_reminder_is_moved_and_cancelled_at_once(self):
        talking = self.talk("No.", "Yes.", "Yes.")
        mine = lambda: [(each["payload"]["message"], each["due_at"][:10]) for each in self.app.jobs.list("scheduled") if each["kind"] == "reminder"]  # noqa: E731
        talking._at_once("Remind me to call the bank tomorrow at ten am.")
        talking._at_once("Remind me to stretch every hour between nine and five.")
        self.assertRegex(talking._at_once("Move the bank reminder to three."), r"^I will remind you tomorrow at 3 PM instead: Call the bank\.$")
        self.assertEqual(talking._at_once("Cancel the bank reminder."), "I left it as it is.")
        self.assertEqual(sorted(each[0] for each in mine()), ["Call the bank", "Stretch"])
        self.assertRegex(talking._at_once("Cancel the bank reminder."), r"^Cancelled: Call the bank, tomorrow at 3 PM\.$")
        self.assertEqual([each[0] for each in mine()], ["Stretch"])
        self.assertIn("Undone", talking._at_once("Undo that."))
        self.assertEqual(sorted(each[0] for each in mine()), ["Call the bank", "Stretch"])
        self.assertEqual(talking._at_once("Cancel the stretch reminder."), "Cancelled: Stretch, with all its times.")
        self.assertIsNone(talking._at_once("Remove the bank."))

    def test_no_at_four_corrects_what_was_entered_or_moved(self):
        talking = self.talk()
        day = date.today() + timedelta(days=9)
        starts = lambda: [datetime.fromisoformat(each["start"]).astimezone().strftime("%H:%M") for each in self.app.calendar.list_events()]  # noqa: E731
        self.assertIn("is in the calendar", talking._at_once(f"Dentist on {day:%B} {day.day} at three."))
        self.assertIn("16:00 to 17:00", talking._at_once("No, at four."))
        self.assertIn("16:30 to 17:30", talking._at_once("Sorry, at half past four."))
        self.assertEqual(starts(), ["16:30"])
        self.assertIsNotNone(talking._at_once("What time is it?") or "")
        self.assertIsNone(talking._at_once("No, at five."), "something else was said between")
        self.assertEqual(starts(), ["16:30"])

    def test_one_time_or_every_time(self):
        for answer, left in (("Only the next one.", 2), ("Just this one.", 2), ("Every time.", 0), ("All of them.", 0), ("No.", 3), ("Yes.", 3), ("Just.", 3), (None, 3)):
            with self.subTest(answer):
                start = datetime.now().replace(hour=7, minute=0, second=0, microsecond=0) + timedelta(days=2)
                made = self.app.calendar.add_event("Yoga", start.isoformat(), (start + timedelta(hours=1)).isoformat(), repeats="week")
                coming = lambda: self.app.calendar.list_events(from_date=date.today().isoformat(), to_date=(date.today() + timedelta(days=20)).isoformat())  # noqa: E731
                self.assertEqual(len(coming()), 3)
                told = self.talk(answer)._at_once("Cancel yoga.")
                self.assertIn("or every time?", self.mouth.spoken[-1])
                self.assertEqual(len(coming()), left, told)
                self.assertTrue(told.startswith("I left it" if left == 3 else "Cancelled: Yoga"), told)
                if left:
                    self.app.calendar.delete_event(made["uid"].partition("#")[0])

    def test_the_alarm_is_moved_and_switched_off(self):
        talking = self.talk("No.", "Yes.")
        alarms = lambda: [datetime.fromisoformat(each["due_at"]).astimezone().strftime("%H:%M") for each in self.app.jobs.list("scheduled") if each["payload"].get("alarm")]  # noqa: E731
        self.assertIsNone(talking._at_once("Turn off my alarm."), "there is none")
        talking._at_once("Wake me up at six thirty tomorrow.")
        self.assertRegex(talking._at_once("Change my alarm to seven."), r"^The alarm rings tomorrow at 7 AM now\.")
        self.assertIn("at 8 AM", talking._at_once("No, at eight."))
        self.assertEqual(alarms(), ["08:00"])
        self.assertEqual(talking._at_once("Turn off my alarm."), "I left it as it is.")
        self.assertEqual(alarms(), ["08:00"])
        self.assertEqual(talking._at_once("Turn off my alarm."), "Cancelled: the alarm, tomorrow at 8 AM.")
        self.assertEqual(alarms(), [])

    def test_time_is_booked_and_made_longer(self):
        talking = self.talk()
        self.assertIn("18:00 to 19:00", talking._at_once("Book an hour for the gym tomorrow at six pm."))
        self.assertIn("from 18:00 to 19:30", talking._at_once("Make it half an hour longer."))
        self.assertIn("from 18:00 to 19:15", talking._at_once("Make the gym fifteen minutes shorter."))
        self.assertIsNone(talking._at_once("Make the gym two hours shorter."), "nothing would be left")
        self.assertIsNone(talking._at_once("Make the text ten minutes longer."))
        self.assertIn("Undone", talking._at_once("Undo that."))

    def test_notes_are_read_out(self):
        self.assertIn("You have no notes yet", answer_now(self.app, "Read me my notes.").answer)
        self.app.memory.add("user", "The plumber comes on Fridays.")
        self.app.memory.add("user", "The spare key is with Asha.")
        self.assertEqual(answer_now(self.app, "Read me my notes.").answer, "- The spare key is with Asha.\n- The plumber comes on Fridays.")

    def test_read_it_to_me_is_no_answer_and_loses_nothing(self):
        args = {"to": "Ram", "subject": "Rent", "body": "The rent comes on Friday."}
        self.assertIs(self.decide("drafts.write", args, "Read it to me.", "Yes."), True)
        asked = [each for each in self.mouth.spoken if "The rent comes on Friday" in each]
        self.assertEqual(len(asked), 2, self.mouth.spoken)
        self.assertIs(self.decide("drafts.write", {**args, "subject": "Other"}, "Read it to me.", "Who is it to?", "What was that?", "Yes."), True)
        self.assertIs(self.decide("drafts.write", {**args, "subject": "Third"}, *["Read it to me."] * 9), False)

    def test_yes_reads_on(self):
        talking = self.talk()
        talking.say(" ".join(f"This is sentence number {each} of a long text." for each in range(30)))
        self.assertTrue(self.mouth.spoken[-1].endswith(talk.GO_ON))
        self.assertIn("This is sentence number", talking.answer("Yes."))
        self.assertIn("This is sentence number", talking.answer("Go on."))
        talking.say(" ".join(f"This is sentence number {each} of a long text." for each in range(120)))
        heard = [talking.answer("Yes.") for _each in range(3)]
        self.assertTrue(all(each.endswith(talk.STILL_MORE) for each in heard[:1]), heard)
        while talking._rest:
            last = talking.answer("Yes.")
        self.assertIn("sentence number 119 ", last)
        self.assertNotIn(talk.STILL_MORE, last)
        talking.say(" ".join(f"This is sentence number {each} of a long text." for each in range(30)))
        self.assertIn("This is sentence number", talking.answer("Read it to me."))

    def test_a_finished_question_does_not_wait_for_more(self):
        self.assertEqual(self.talk("Who is it to?", "Something else.").hear(5), "Who is it to?")
        self.assertEqual(self.talk("Remind me to", "call Ram at 5 pm.").hear(5), "Remind me to call Ram at 5 pm.")

    def test_silence_cancels_nothing(self):
        talking = self.talk(None)
        talking._at_once("Remind me to call the bank tomorrow at ten am.")
        self.assertEqual(talking._at_once("Cancel the bank reminder."), "I left it as it is.")
        self.assertEqual(len([each for each in self.app.jobs.list("scheduled") if each["kind"] == "reminder"]), 1)

    def test_yoga_every_monday_is_in_the_calendar(self):
        self.assertRegex(self.talk()._at_once("Yoga every Monday and Thursday at seven in the morning."), r"^Yoga is in the calendar every Monday and Thursday, first .*, 7:00 to 8:00\.$")
        days = {datetime.fromisoformat(each["start"]).astimezone().weekday() for each in self.app.calendar.list_events(from_date=date.today().isoformat(), to_date=(date.today() + timedelta(days=20)).isoformat())}
        self.assertEqual(days, {0, 3})

    def test_an_event_every_two_weeks(self):
        first = date.today() + timedelta(days=5)
        done = self.app.executor.execute("calendar.add_event", {"summary": "Team", "start": f"{first}T10:00", "end": f"{first}T11:00", "repeats": "2 weeks"}, actor="user", source="deterministic", ctx=self.app.executor.context())
        self.assertEqual(done.status, "succeeded", done.error)
        days = [date.fromisoformat(each["start"][:10]) for each in self.app.calendar.list_events(from_date=first.isoformat(), to_date=(first + timedelta(days=30)).isoformat())]
        self.assertEqual(days, [first + timedelta(days=each) for each in (0, 14, 28)])

    def test_two_things_on_a_list_are_joined_too(self):
        self.assertEqual(talk.in_a_row("Shopping:\n- tea\n- sugar"), "Shopping: tea and sugar.")
        self.assertEqual(talk.in_a_row("Hello.\n- tea\n- sugar"), "Hello.\n- tea\n- sugar")

    def test_a_question_in_between_does_not_lose_the_request(self):
        waiting = self.request("reminder.set", {"message": "tea", "when": "+2h"})
        payload = self.talk("x").session.approval_payload(self.app.approvals.get(waiting.approval_id))
        for between, comes_back in (("What time is it?", True), ("Set a timer for ten minutes.", False)):
            talking, taken = self.talk(between), []
            talking._all_mine = True
            talking.session.take_up = lambda wanted, args, token, done, taken=taken, talking=talking: taken.append((wanted, args["message"], talking._again)) or mock.Mock(status="succeeded", answer=done)
            self.assertIs(talking.approve(payload), False)
            self.assertEqual((talking._next, talking._unanswered is not None), (between, comes_back))
            if comes_back:
                self.assertEqual(self.mouth.spoken[-1], "We'll come back to that.")
                talking._next = None
                talking._take_up()
                self.assertRegex(self.mouth.spoken[-1], r"^Done: remind you .*tea")
                self.assertEqual((taken, talking._unanswered, talking._again), ([("reminder.set", "tea", True)], None, False))

    def test_a_request_is_no_answer(self):
        """They were lost: she only said "Yes, or no?"."""
        waiting = self.request("reminder.set", {"message": "tea", "when": "+2h"})
        payload = self.talk("x").session.approval_payload(self.app.approvals.get(waiting.approval_id))
        for text, changes in (("Give me a recipe for lentil soup.", False), ("Tell Asha I'll be late.", False), ("Move it to Wednesday.", True), ("Recommend a good book.", False), ("I need a list for the trip.", False)):
            talking = self.talk(text)
            talking._all_mine = True
            self.assertIs(talking.approve(payload), False)
            self.assertEqual((talking._next, talking._changes), (text, changes))

    def test_a_fault_in_an_instant_answer_does_not_end_the_conversation(self):
        talking = self.talk("x")
        with mock.patch.object(talking, "_at_once", side_effect=TypeError("boom")):
            self.assertIn("Something went wrong", talking._answer("What is due today?"))

    def test_cancel_the_dentist_is_no_answer_about_a_reminder_for_it(self):
        day = date.today() + timedelta(days=3)
        self.app.executor.execute("calendar.add_event", {"summary": "Dentist", "start": f"{day}T16:00", "end": f"{day}T17:00"}, actor="user", source="deterministic", ctx=self.app.executor.context())
        waiting = self.request("reminder.set", {"message": "Dentist at 16:00", "when": "+2h"})
        for text, wanted in (("Cancel the dentist.", "Cancel the dentist."), ("Cancel the reminder.", "")):
            talking = self.talk(text)
            talking._all_mine = True
            self.assertIs(talking.approve(talking.session.approval_payload(self.app.approvals.get(waiting.approval_id))), False)
            self.assertEqual(talking._next or "", wanted)

    def test_cancel_the_alarm_is_no_answer_when_the_alarm_would_go_on(self):
        """She said "Okay, I won't do that" about moving it, and it rang."""
        moves, sets, meets = ({"capability_id": each} for each in ("reminder.move", "reminder.set", "calendar.add_event"))
        for said, payload, about, another in (
            ("Cancel the alarm.", moves, "move the reminder 'Alarm' to 07:00", True), ("Cancel the alarm.", sets, "ring on Wednesday at 07:00: Alarm", False), ("Cancel my alarm, please.", meets, "add calendar event 'Lunch'", True),
            ("Cancel the meeting.", meets, "add calendar event 'Lunch'", False), ("Cancel the lunch.", meets, "add calendar event 'Lunch'", False), ("Cancel that.", moves, "x", False), ("Cancel.", moves, "x", False), ("Cancel the whole thing.", moves, "x", False),
        ):
            with self.subTest(said, about=about):
                self.assertIs(talk.cancels_another(said, payload, about), another)
        first = self.request("reminder.set", {"message": "Alarm", "when": "+9h", "alarm": True})
        self.app.approvals.approve(first.approval_id, first.args_digest)
        self.app.executor.execute("reminder.set", {"message": "Alarm", "when": "+9h", "alarm": True}, actor="model", source="model", approval_id=first.approval_id)
        waiting = self.request("reminder.move", {"what": "Alarm", "when": "+10h"})
        talking = self.talk("Cancel the alarm.")
        talking._all_mine = True
        self.assertIs(talking.approve(talking.session.approval_payload(self.app.approvals.get(waiting.approval_id))), False)
        self.assertEqual((self.mouth.spoken[-1], talking._next), ("I leave that, then.", "Cancel the alarm."))
        for about, following in ((moves, "Cancel the alarm."), (sets, None)):  # the same while she is still asking
            talking = self.talk()
            talking._all_mine, talking._asking, talking._token, talking._asked_about = True, True, None, (about, "Alarm at seven")
            self.mouth.saying = "Alarm at seven. Shall I?"
            talking._beside({"event": "heard", "text": "Cancel the alarm.", "began": 5.0})
            self.assertEqual(talking._next, following)

    def test_a_short_request_instead_of_an_answer_is_the_next_one(self):
        for said in ("Print it.", "Close it.", "Make the text on the screen bigger.", "Translate that.", "Unmute."):
            waiting = self.request("reminder.set", {"message": said, "when": "+2h"})
            talking = self.talk(said)
            talking._all_mine = True
            self.assertIs(talking.approve(talking.session.approval_payload(self.app.approvals.get(waiting.approval_id))), False)
            self.assertEqual((self.mouth.spoken[-1], talking._next), ("I leave that, then.", said))

    def test_interrupting_works_from_the_thread_that_hears(self):
        """The database can be used in no other thread than its own, and an error there would end the listening."""
        failed = []
        for said in ("Cancel the shutdown.", "Stop.", "Sakura, stop.", "Sakura, what is the time?", "No, make it six.", "Remind me to call Asha.", "Yes.", "No.", "Pause the music."):
            for asking in (False, True):
                talking = self.talk()
                talking._all_mine, talking._asking, talking._token = True, asking, talk.CancelToken()

                def hear(talking=talking, said=said):
                    try:
                        talking._beside({"event": "heard", "text": said, "began": 5.0})
                    except Exception as exc:
                        failed.append((said, exc))

                thread = threading.Thread(target=hear)
                thread.start()
                thread.join(10)
        self.assertEqual(failed, [])

    def test_what_is_told_instead_of_an_answer_is_not_lost(self):
        waiting = self.request("reminder.set", {"message": "tea", "when": "+2h"})
        talking = self.talk("I read twenty pages of Sapiens today.", "Yes.")
        talking._all_mine = True
        self.assertIs(talking.approve(talking.session.approval_payload(self.app.approvals.get(waiting.approval_id))), True)
        self.assertEqual((self.mouth.spoken[-1], talking._after), ("I come to that next. But first: shall I? Yes, or no?", ["I read twenty pages of Sapiens today."]))
        for more in ("I must not forget the keys.", "I can't make it to yoga next week."):
            waiting = self.request("reminder.set", {"message": more, "when": "+2h"})
            talking = self.talk(more, "Yes.")
            talking._all_mine = True
            self.assertIs(talking.approve(talking.session.approval_payload(self.app.approvals.get(waiting.approval_id))), True)
            self.assertEqual(talking._after, [more])

    def test_what_cannot_be_undone_is_decided_on_the_screen(self):
        self.assertFalse(self.decide("shell.run", {"command": "echo hello"}, "Yes.", "Yes."))
        self.assertEqual(self.on_screen, ["shell.run"])
        self.assertEqual(len(self.mouth.said), 2)  # she did not even listen for it

    def test_a_plan_takes_a_yes_when_every_step_can_be_undone(self):
        milk, rice = ("todo.board_add name=Shopping what=" + each for each in ("milk", "rice"))
        self.assertIs(self.decide("plan.run", {"steps": [milk, rice]}, "Yes."), True)
        self.assertIn("1: put milk on Shopping", self.mouth.spoken[0])
        self.assertIn("2: put rice on Shopping", self.mouth.spoken[0])
        self.assertNotIn("todo.board", self.mouth.spoken[0])
        with mock.patch.object(talk, "can_go_back", side_effect=[True, False]):
            self.assertFalse(self.decide("plan.run", {"steps": [milk, rice]}, "Yes."))
        self.assertEqual(self.on_screen, ["plan.run"])

    def test_a_packing_list_can_be_approved(self):
        args = {"kind": "packing", "title": "Trip", "fields": '{"steps": ["socks", "charger"]}'}
        self.assertIs(self.decide("records.add", args, "Yes."), True)
        self.assertIn("socks, charger", self.mouth.spoken[0])
        waiting = self.request("records.add", args)
        record = self.app.approvals.get(waiting.approval_id)
        payload = self.talking.session.approval_payload(record)
        for card in (approval_text(payload), "\n".join(Gateway(self.app, input_fn=lambda _: "", output_fn=lambda *_: None)._card(payload))):
            self.assertIn("socks", card)

    def test_too_long_to_hear_is_decided_on_the_screen(self):
        self.assertFalse(self.decide("reminder.set", {"message": "word " * 70, "when": "+2h"}, "Yes."))
        self.assertEqual(self.on_screen, ["reminder.set"])

    def test_without_a_voice_everything_is_decided_on_the_screen(self):
        self.assertFalse(self.decide("reminder.set", {"message": "tea", "when": "+2h"}, "Yes.", aloud=False))
        self.assertEqual(self.on_screen, ["reminder.set"])


# Speaks the protocol of voice_worker.py: sound that begins with "!" is an utterance, and a piece of text comes back as its own bytes.
FAKE = r"""
import json, struct, sys
def send(kind, body): sys.stdout.buffer.write(kind + struct.pack("<I", len(body)) + body); sys.stdout.buffer.flush()
def tell(**facts): send(b"J", json.dumps(facts).encode())
tell(event="ready")
while len(head := sys.stdin.buffer.read(5)) == 5:
    body = sys.stdin.buffer.read(struct.unpack("<I", head[1:])[0])
    if head[:1] == b"A":
        if body[:1] == b"!": tell(event="heard", text=body[1:].decode().strip(), began=1.0, ended=2.0)
        continue
    order = json.loads(body)
    if order["do"] == "say":
        for piece in order["pieces"]: send(b"S", struct.pack("<II", order["number"], 24000) + piece.encode())
        tell(event="said", number=order["number"])
"""


class EarsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def open(self, player="import sys; open(sys.argv[1], 'ab').write(sys.stdin.buffer.read())"):
        made = ears.Ears(argv=[sys.executable, "-c", FAKE], microphone=False, sound=lambda rate: [sys.executable, "-c", player, str(self.tmp / "played")])
        self.addCleanup(made.close)
        return made

    def test_sound_goes_in_and_text_comes_out(self):
        with self.open() as made:
            made.feed(b"\0" * 3200)
            made.feed(b"!what is due")
            self.assertEqual(made.next(10)["text"], "what is due")
            self.assertIsNone(made.next(0))
            self.assertAlmostEqual(made.sent, 0.1, places=2)

    def test_speech_is_played_to_the_end(self):
        made = self.open()
        self.assertTrue(made.say(["One.", "Two."]))
        self.assertTrue(made.say(["Three."]))
        self.assertEqual((self.tmp / "played").read_bytes(), b"One.Two.Three.")
        self.assertEqual(made.saying, "")

    def test_how_it_was_instead(self):
        for said in ("No wait, it was 3200.", "Actually it got moved to four o'clock.", "It has been moved to Friday.", "Actually it was three thousand.", "Actually her birthday is the sixth.", "I meant the other Ram."):
            self.assertTrue(talk.amends(said), said)
        for said in ("Yes, it was.", "It was nice.", "Yes.", "Actually yes, please do that.", "Actually never mind about that."):
            self.assertFalse(talk.amends(said), said)

    def test_changes_are_asked_as_people_say_them(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        app = make_app(Path(folder.name))
        self.addCleanup(app.close)
        app.contacts.add("Sita")
        app.records.add("packing", "Pokhara", fields={"steps": ["socks", "charger"]})
        for tool, args, said in (
            ("records.add", {"kind": "owed", "title": "Ram", "fields": '{"who": "Ram", "direction": "to me", "amount": 5000, "currency": "NPR"}'}, "write down that Ram owes you 5,000 rupees"),
            ("records.add", {"kind": "owed", "title": "Sita", "fields": '{"who": "Sita", "direction": "borrowed", "amount": 2000, "currency": "NPR"}'}, "write down that you owe Sita 2,000 rupees"),
            ("contacts.edit", {"who": "Sita", "field": "birthday", "value": "03-05"}, "for Sita: the birthday is 5 March"),
            ("records.edit", {"what": "Pokhara", "fields": '{"steps": ["socks", "charger", "sunscreen"]}'}, "Pokhara: put sunscreen on it"),
        ):
            with self.subTest(tool, said=said):
                asked = app.executor.execute(tool, args, actor="model", source="model")
                self.assertEqual(asked.status, "approval_required", asked.error)
                payload = app.approvals.get(asked.approval_id)
                words = talk.approval_words({"capability_id": tool, "args": args, "preview": payload["preview"]})
                self.assertTrue(words.rstrip(".").endswith(said), words)
        for title in ("Ram owe 5000", "Owed by Ram", "Ram owes me", "Lent to Ram", "Ram borrowed from me"):
            asked = app.executor.execute("records.add", {"kind": "owed", "title": title, "fields": '{"who": "Ram", "direction": "to me", "amount": 5000}'}, actor="model", source="model")
            self.assertEqual(asked.status, "approval_required", (title, asked.error))
        noted = app.executor.execute("records.add", {"kind": "task", "title": "Renew the licence", "due": "+9d", "note": "before the tenth"}, actor="user", source="cli")
        self.assertEqual(noted.output["item"]["fields"]["note"], "before the tenth", noted.error)
        wrong = app.executor.execute("records.add", {"kind": "owed", "title": "Lent to Ram", "fields": '{"who": "Ram", "direction": "by me", "amount": 5000}'}, actor="model", source="model")
        self.assertIn("says one thing", wrong.error or "")

    def test_a_question_instead_of_a_yes_in_a_conversation(self):
        self.assertTrue(talk.REQUESTS.match("where did i park"))
        for said in ("where", "the weather is nice", "yes please"):
            self.assertFalse(talk.REQUESTS.match(said) and len(said.split()) > 2 and not talk.ANSWERS.match(said), said)

    def test_remember_is_a_note_when_it_belongs_nowhere_else(self):
        for text, wanted in (("Remember that the spare key is with Hari.", "The spare key is with Hari."), ("Please remember that my shoe size is 42.", "My shoe size is 42."), ("Remember to call Asha.", None),
                             ("Remember that I have a meeting on Friday.", None), ("Remember that Asha's birthday is May 3.", None), ("Remember that I lent Ram 500.", None), ("Remember that she likes tea.", None),
                             ("Remember that my password is momo.", None), ("Remember that Asha's number is 9841234567.", None), ("Do you remember that film?", None)):
            self.assertEqual(said.note(text), wanted, text)

    def test_a_note_is_a_note(self):
        for text, wanted in (("Take a note that the plumber comes on Fridays.", "The plumber comes on Fridays."), ("Note: the gate code changed", "The gate code changed."), ("Make a note, the drill is at Hari's please", "The drill is at Hari's."),
                             ("Take a note that I lent Ram 500", None), ("Did you note that he came?", None), ("Read me my note", None), ("Notes on physics", None), ("Take a note", None)):
            self.assertEqual(said.note(text), wanted, text)

    def test_where_a_file_is(self):
        self.assertEqual(talk.spoken(f"file: {Path.home()}/Documents/trips/my ticket (1).txt"), "my ticket 1.txt in Documents, trips.")
        self.assertIn("seat 14C", talk.spoken("/x/flight ticket.txt:3: seat 14C"), "a line of a file is better than silence")
        self.assertEqual(talk.spoken("Found.\n/x/a.txt:3: seat 14C"), "Found.")

    def test_a_day_long_past_is_said_with_its_year(self):
        now = datetime.now()
        for days, named in ((-300, True), (-20, False)):
            day = now + timedelta(days=days)
            self.assertEqual(str(day.year) in talk.spoken(f"on {day:%Y-%m-%d}"), named or day.year != now.year, days)

    def test_times_and_telephone_numbers_for_the_ear(self):
        for text, said in (("08:00 reminder", "8 AM reminder"), ("from 10:00 to 11:30.", "from 10 AM to 11:30 AM."), ("at 00:15, 12:00 and 17:45", "at 12:15 AM, 12 PM and 5:45 PM"), ("05:06:07", "05:06:07"), ("at 08:00 am", "at 08:00 am"),
                           ("+9779800000001.", "plus 9 7 7, 9 8 0, 0 0 0, 0 0 0 1."), ("Asha: 01-4412345", "Asha: 0 1, 4 4 1, 2 3 4 5"), ("9800000001 or 980-0000001", "9 8 0, 0 0 0, 0 0 0 1 or 9 8 0, 0 0 0, 0 0 0 1"),
                           ("125000000 rupees", "125000000 rupees"), ("1,250,000", "1,250,000"), ("2027-01-01", "2027-01-01"), ("192.168.1.101", "192.168.1.101"), ("in 2026", "in 2026"), ("3.141592653589", "3.141592653589")):
            with self.subTest(text):
                self.assertEqual(ears.for_the_voice(text), said)
        self.assertEqual(talk.spoken("#1 Internet (bill): 1,500; due in 3 days"), "Internet: 1,500; due in 3 days.")
        self.assertEqual(talk.spoken("3 reports; due on Friday"), "3 reports; due on Friday.")

    def test_her_name_is_saa_ku_ra(self):
        self.assertEqual(ears.for_the_voice("I am Sakura. SAKURA's notes, sakuras"), "I am Sahkuhra. Sahkuhra's notes, sakuras")
        made = self.open()
        made.say(["Sakura."])
        self.assertEqual((self.tmp / "played").read_bytes(), b"Sahkuhra.")

    def test_she_speaks_lower_while_somebody_talks_over_her(self):
        loud = struct.pack("<h", 10_000) * 24_000
        made = ears.Ears(argv=[sys.executable, "-c", FAKE], microphone=False, sound=lambda rate: [sys.executable, "-c", "import sys; open(sys.argv[1], 'wb').write(sys.stdin.buffer.read())", str(self.tmp / "played")])
        self.addCleanup(made.close)
        sounds = ears.queue.Queue()
        player = ears.subprocess.Popen(made._sound(24_000), stdin=ears.subprocess.PIPE)
        made.loud = ears.LOW
        sounds.put((player, loud))
        sounds.put(None)
        made._feed_player(sounds)
        player.wait(10)
        self.assertEqual(set(struct.unpack("<24000h", (self.tmp / "played").read_bytes())), {2000})

    def test_echo_cancelling_is_opened_and_closed(self):
        said = []

        def pactl(*argv):
            said.append(argv)
            return {"load-module": "77\n", "list": f"7\tmodule-echo-cancel\tsource_name={ears.ECHO[0]} sink_name={ears.ECHO[1]}\n"}.get(argv[0], "")

        with mock.patch.object(ears, "_pactl", pactl), mock.patch.object(ears.shutil, "which", return_value="/usr/bin/x"), mock.patch.object(ears, "_whole_echo", return_value=None):
            self.assertEqual(ears.open_echo(), "77")
            self.assertEqual(said[1], ("unload-module", "7"))  # what a killed one left behind
            made = self.open()
            made._echo = "77"
            made.close()
        self.assertEqual(said[-1], ("unload-module", "77"))
        with mock.patch.object(ears, "_pactl", return_value=""):
            self.assertEqual(ears.open_echo(), "")

    def test_the_helper_that_takes_out_music(self):
        sources = {"list": f"9\t{ears.ECHO[0]}\tPipeWire\n"}
        sleeper = [sys.executable, "-c", "import time; time.sleep(60)"]
        real, asked = ears.subprocess.Popen, []
        with mock.patch.object(ears.shutil, "which", return_value="/usr/bin/x"), mock.patch.object(ears, "_pactl", lambda *argv: sources.get(argv[0], "")), \
                mock.patch.object(ears.subprocess, "Popen", lambda argv, **more: asked.append(argv) or real(sleeper, **more)):
            made = ears._whole_echo()
            self.assertIsNone(made.poll())
            ears.close_echo(made)
            self.assertIsNotNone(made.poll())
            sources.clear()  # no microphone comes of it
            self.assertIsNone(ears._whole_echo())
        self.assertEqual(asked[0][:4], ["setpriv", "--pdeathsig", "TERM", "pw-cli"])  # it ends with Sakura
        self.assertIn("monitor.mode = true", asked[0][-1])

    def test_music_gets_quieter_only_for_what_is_said_to_her(self):
        made = self.open()
        made.others = mock.Mock()
        made.feed(b"!somebody else")
        self.assertEqual(made.next(10)["event"], "heard")
        made.others.lower.assert_not_called()
        made.attentive = True  # a conversation
        made.feed(b"!next song")
        self.assertEqual(made.next(10)["event"], "heard")
        made.others.lower.assert_called_once()
        made.say(["Yellow."])
        self.assertEqual(made.others.lower.call_count, 2)  # and while she answers
        made.others.soon.assert_called()

    def test_music_is_left_alone_when_people_talk_with_each_other(self):
        made = self.open()
        made.others = mock.Mock()
        now = [1000.0]
        with mock.patch.object(ears.time, "monotonic", lambda: now[0]):
            pauses = []
            for _ in range(6):
                made.for_her(False)
                pauses.append(made._not_for_her - now[0])
                made.for_her(False)  # more of the same talk does not make it longer
                self.assertEqual(made._not_for_her - now[0], pauses[-1])
                now[0] = made._not_for_her
            self.assertEqual(pauses, [60, 120, 240, 480, 900, 900])
            made.for_her(True)
            self.assertLess(made._not_for_her, now[0])
        made.others.lower.assert_called_once()

    def test_it_stops_at_once(self):
        made = self.open("import sys, time; sys.stdin.buffer.read(); time.sleep(60)")
        threading.Timer(0.5, made.hush).start()
        started = time.monotonic()
        self.assertFalse(made.say(["One."]))
        self.assertLess(time.monotonic() - started, 10)

    def test_what_is_heard_while_she_speaks_is_told_apart(self):
        made = self.open()
        made.sent = made.spoke_until = 5.0
        self.assertTrue(made.own_voice({"began": 5.1}))
        self.assertFalse(made.own_voice({"began": 5.6}))

    def test_a_program_that_ends_is_noticed(self):
        with self.assertRaises(ears.EarsError):
            ears.Ears(argv=["true"], microphone=False)
        made = self.open()
        made._worker.terminate()
        self.assertEqual(made.next(10)["event"], "gone")

    def test_the_program_has_no_network_and_sees_only_its_own_folder(self):
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(self.tmp)}):
            argv = ears.worker_argv()
        self.assertIn("--unshare-all", argv)
        self.assertIn("--clearenv", argv)
        self.assertNotIn("--bind", argv)
        self.assertNotIn(str(Path.home()), [argv[at + 1] for at, each in enumerate(argv) if each == "--ro-bind"])

    def test_nothing_is_installed(self):
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(self.tmp)}):
            self.assertIn("scripts/install-voice.sh", ears.missing())
            with self.assertRaises(ears.EarsError):
                ears.Ears()
            with mock.patch("sakura.nepali.speak") as speak:  # the voice of the desktop takes over
                ears.read_out(SimpleNamespace(voice_voice="bella", voice_speed="normal"), "hello")
            speak.assert_called_once_with("hello")

    def test_the_chime_is_short_and_soft(self):
        sound = memoryview(ears.chime()).cast("h")
        self.assertLess(len(sound) / 24_000, 0.3)
        self.assertLess(max(sound), 7000)


class CommandTests(TalkCase):
    def run_command(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        args = build_parser().parse_args(list(argv))
        with redirect_stdout(out), redirect_stderr(err), mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(self.tmp / "nothing")}):
            return args.func(self.app, args), out.getvalue(), err.getvalue()

    def test_status_and_settings(self):
        code, out, _ = self.run_command("listen")
        self.assertEqual(code, 0)
        self.assertIn("The microphone is off", out)
        self.assertIn("scripts/install-voice.sh", out)
        code, out, _ = self.run_command("listen", "set", "reply", "on")
        self.assertEqual((code, out.strip(), self.app.config.voice_reply), (0, "reply is now on.", "on"))
        code, _, err = self.run_command("listen", "set", "voice", "darth")
        self.assertEqual(code, 2)
        self.assertIn("voice.voice must be one of", err)
        self.assertEqual(self.run_command("listen", "set")[0], 0)
        self.assertEqual(self.run_command("listen", "on", "voice")[0], 2)

    def test_without_the_program_it_says_what_to_do(self):
        for argv in (("talk", "--once"), ("listen", "on"), ("listen", "run")):
            with self.subTest(argv), mock.patch.object(talk_cli, "_pop_up"), mock.patch.object(talk_cli, "switch") as switch:
                code, _, err = self.run_command(*argv)
                self.assertEqual(code, 1)
                self.assertIn("scripts/install-voice.sh", err)
                switch.assert_not_called()

    def test_settings_are_checked(self):
        for wrong in ({"reply": "maybe"}, {"name": "x"}, {"name": "two words"}, {"speed": "2"}, {"nmae": "sakura"}):
            with self.subTest(wrong), self.assertRaises(ConfigError):
                config_from_dict({"voice": wrong})

    def test_the_service_and_the_icon(self):
        self.assertIn("listen run", desk.unit("listen"))
        self.assertFalse(desk.glance(self.app)["listens"])
        folder = Path(self.app.paths.systemd_user_dir)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "sakura-listen.service").write_text("")
        now = desk.glance(self.app)
        self.assertTrue(now["listens"])
        self.assertIn("The microphone is on", " ".join(now["lines"]))

    def test_one_conversation_at_a_time(self):
        with mock.patch.object(talk_cli, "home", return_value=self.tmp):
            self.assertFalse(talk_cli.Turn.taken())
            turn = talk_cli.Turn()
            self.assertTrue(turn.take())
            self.addCleanup(turn.file.close)
            self.assertTrue(talk_cli.Turn.taken())

    def test_a_private_reminder_is_not_said_to_the_room(self):
        for message, said in (("tea", "Reminder: tea"), ("password: hunter2secret", "Something private is due. It is on the screen.")):
            with mock.patch.object(rules_cli, "read_out") as read_out:
                rules_cli._aloud(self.app.config, message)
            self.assertEqual(read_out.call_args.args[1], said)

    def test_a_locked_screen(self):
        for out, want in (("b true\n", True), ("b false\n", False), ("", False)):
            self.assertIs(talk.locked(lambda *a, out=out, **k: SimpleNamespace(stdout=out)), want)


if __name__ == "__main__":
    unittest.main()
