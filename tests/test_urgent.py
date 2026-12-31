"""What is said at once when somebody may be in danger."""

import unittest
from unittest import mock

from test_talk import TalkCase, Writing

from sakura import talk
from sakura.urgent import call_first, danger, despair, note, with_somebody


LONG = " ".join(f"Then give him five blows on the back, round {each}." for each in range(20))


class UrgentTests(TalkCase):
    def test_when_it_is_urgent(self):
        for text in ("My son is choking", "What do I do when someone is choking?", "How do I do CPR?", "She's not breathing", "I can’t breathe", "I think my father is having a heart attack", "My friend fainted, what do I do",
                     "The cut won't stop bleeding", "The baby swallowed a battery", "My daughter drank some bleach", "A snake bit me", "I took too many pills", "He was bitten by a snake", "My neighbour is unconscious"):
            with self.subTest(text):
                self.assertIsNotNone(danger(text))
        for text in ("How do I treat a burn?", "What are the symptoms of a stroke?", "What is a heart attack?", "My uncle had a heart attack last year", "Remind me to do CPR training on Friday", "I took my tablets", "Did I take my pills?",
                     "A film in which somebody is drowning", "Stroke the cat", "The tap won't stop dripping", "I passed the exam", "Book a CPR course", "I ate three bananas"):
            with self.subTest(text):
                self.assertIsNone(danger(text))

    def test_what_it_is(self):
        for text, topic in (("My son is choking", "choking"), ("She is not breathing", "CPR"), ("My father has a heart attack", "heart attack"), ("Somebody drank bleach", "poisoning"), ("The cut won't stop bleeding", "bleeding"),
                            ("My friend fainted", "fainting"), ("A snake bit me", "snakebite"), ("He's unconscious", "unconsciousness"), ("He had an electric shock", "electrical injury")):
            with self.subTest(text):
                self.assertEqual((danger(text) or (None,))[0], topic)
        self.assertIn("Do not make them vomit", note("Somebody drank bleach"))
        self.assertEqual(note("Tell me a joke"), "")

    def test_somebody_who_does_not_want_to_go_on(self):
        for text in ("I want to die", "I wish I was dead", "I can't go on.", "I don’t want to live anymore", "I'm going to kill myself", "Everyone would be better off without me", "There is no point in living"):
            self.assertTrue(despair(text), text)
            self.assertIn("safe right now", note(text), text)
        for text in ("I want to die laughing", "I can't go on holiday", "I read a book about a man who wants to kill himself", "How do I kill a process myself?", "My phone died", "There is no point in going on Sunday", "I don't want to live in a city", "I can't take it to work"):
            self.assertFalse(despair(text), text)
        for text in ("I don't want to live with this pain", "i dont want to live in this world anymore", "I don't want to live like this", "I dont want to live there is no hope", "gonna kms today"):
            self.assertTrue(despair(text), text)
        for text in ("I don't want to live with my parents", "I don't want to live in Berlin", "I don't want to live forever", "I want to die of embarrassment", "We ran 12 kms today"):
            self.assertFalse(despair(text), text)
        self.assertIn("Do not ask what they mean by safe", note("no, i am not safe", ["I can't do this anymore"]))
        self.assertEqual(note("What time is it?", ["Tell me a joke"]), "")
        self.assertIn("Do not make them vomit", note("I took too many pills", ["I want to die"]), "what is urgent comes first")
        self.assertIn("crisis line 1166", with_somebody("Asia/Kathmandu"))
        self.assertNotRegex(with_somebody("Asia/Tokyo"), r"\d")
        self.assertEqual(danger("I swallowed a whole bottle of paracetamol")[0], "poisoning")

    def test_a_number_only_where_it_is_known(self):
        self.assertIn(": 102.", call_first("Asia/Kathmandu"))
        self.assertIn("nearest hospital", call_first("Asia/Kathmandu"))
        self.assertIn(": 112.", call_first("Europe/Berlin"))
        self.assertNotRegex(call_first("Asia/Tokyo"), r"\d")

    def test_at_once_and_all_of_it(self):
        session = Writing(LONG)
        talking = self.talk(session=session)
        session.talk = talking
        with mock.patch.object(talk, "local_timezone_name", return_value="Asia/Kathmandu"):
            said = talking.answer("My son is choking, what do I do?")
        self.assertTrue(said.startswith(call_first("Asia/Kathmandu")))
        self.assertIn("five firm blows", said)
        self.assertEqual((self.mouth.spoken, session.asked), ([said], []), "without the model, and to its end")
        self.assertEqual([role for role, _text in session.kept], ["user", "assistant"], "and the model knows of it")
        talking.answer("He is still choking")
        self.assertEqual((len(session.asked), self.mouth.spoken[-1]), (1, LONG), "what comes after it is for the model, and read to its end too")
        self.assertIn("If this is happening now", talking.answer("Now he is not breathing"))
        talking.answer("He is six months old")
        self.assertTrue(talking._urgent)
        talking._warned = dict.fromkeys(talking._warned, talking.clock() - 301)
        talking.answer("Tell me a story")
        self.assertFalse(talking._urgent)

    def test_nothing_is_noted_down(self):
        self.talk(session=Writing(LONG)).answer("I took too many pills")
        self.assertEqual(self.app.records.list(), [])


if __name__ == "__main__":
    unittest.main()
