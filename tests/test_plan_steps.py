"""What a model writes as steps of a plan, and what it is told when they cannot be done."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from sakura.capabilities import CapabilityError
from sakura.money import outlook
from sakura.jobs import JobError, parse_when
from sakura.plans import _split, format_step, parse_step
from sakura.closing import month_lines, month_review
from sakura.history import about_lines, day_lines, day_or_week, everything
from sakura.everyday import meant
from sakura.hotkey import ALREADY
from sakura.instant import answer_now, longhand
from sakura.said import computer_named, done_meant, filament_meant, finished_meant, made_meant, number_unsaid, offered_before, person_meant, slow_meant, span_meant, workout_meant, project_meant, redraft_meant, took_meant
from sakura.context import CLAIMS
from sakura.talk import spoken, tidy
from sakura.workshop import amount
from support import make_app


class PlanStepTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.app = make_app(self.home)
        self.addCleanup(self.app.close)

    def preview(self, tool, args):
        ctx, capability = self.app.executor.context(), self.app.registry.get(tool)
        return capability.preview(capability.validate(args), ctx)

    def test_json_keeps_its_quotes(self):
        self.assertEqual(_split('records.add kind=bill title=Invoice fields={"amount": 18500, "currency": "NPR"} note=From Bikash')[3], 'fields={"amount": 18500, "currency": "NPR"}')
        self.assertEqual(_split("""x 'fields={"a": 1}' b=2"""), ["x", 'fields={"a": 1}', "b=2"])
        self.assertEqual(_split("x message=Don't forget"), ["x", "message=Don't", "forget"])
        shown = self.preview("plan.run", {"steps": ['records.add kind=bill title=Invoice 4471 fields={"amount": 18500, "currency": "NPR", "due": "2027-01-12"}', "reminder.set message=Invoice when=2027-01-10 09:00"]})
        self.assertEqual((shown["steps"][0]["amount"], shown["steps"][0]["due"][:10]), (18500, "2027-01-12"))

    def test_a_text_for_a_file_arrives_as_it_is_written(self):
        """Lines of a README without quotes became one line, and the yes was given to that."""
        path = self.home / "README.md"
        for text in ("# Shop\n\n## Discount\nDon't add \"tax\".", "two  spaces", "plain words", 'a "quoted" $word \\ here'):
            step = format_step(self.app.registry.get("files.write"), {"path": str(path), "text": text})
            self.assertEqual(parse_step(step, self.app.registry)[1]["text"], text)
        for step in (f"files.write path={path} text=# Shop\n\n## Discount", f"files.edit path={path} old=# Shop new=# Shop\n## Discount", f"files.edit path={path} old=x new=a  b"):
            with self.assertRaisesRegex(CapabilityError, "in single quotes, or call files"):
                parse_step(step, self.app.registry)
        self.assertEqual(parse_step(f"files.write path={path} text=plain words", self.app.registry)[1]["text"], "plain words")

    def test_a_bill_says_that_it_comes_again(self):
        self.assertIn("again every month", self.preview("records.add", {"kind": "bill", "title": "Water", "due": "2027-01-09"})["effect"])
        self.assertIn("again every 3 months", self.preview("records.add", {"kind": "bill", "title": "Water", "due": "2027-01-09", "every": "3m"})["effect"])
        self.assertIn("to be paid once", self.preview("records.add", {"kind": "bill", "title": "Electrician", "due": "2027-01-10", "every": "once"})["effect"])
        self.assertNotIn("again", self.preview("records.add", {"kind": "exam", "title": "Biology", "due": "2027-01-20"})["effect"])

    def test_a_bill_that_is_paid_once_is_over_then(self):
        run = lambda tool, **args: self.app.executor.execute(tool, args, interactive_approver=lambda _payload: True)
        today = date.today()
        done = run("records.add", kind="bill", title="Electrician", due=(today + timedelta(days=3)).isoformat(), every="just once", fields='{"amount": 900, "currency": "NPR"}')
        self.assertEqual((done.status, done.output["item"]["every"]), ("succeeded", ""))
        ahead = outlook(self.app.executor.context(), today, 90)
        self.assertEqual([each["title"] for each in ahead["entries"]], ["Electrician"], "once, and not each month")
        run("records.log", what="Electrician")
        self.assertIsNone(self.app.records.list("bill")[0]["next_due"])

    def test_filament_is_counted_in_grams(self):
        run = lambda tool, **args: self.app.executor.execute(tool, args, interactive_approver=lambda _payload: True)
        self.assertEqual(amount("1 kg spool of black PLA"), (1000.0, "g black PLA filament"))
        self.assertEqual((amount("500 g flour"), amount("12 ESP32 boards"), amount("3 mm drill")), ((500.0, "g flour"), (12.0, "ESP32 boards"), (1, "3 mm drill")))
        self.assertEqual(run("records.stock_in", what=["1 kg of PETG filament"]).status, "succeeded")
        self.assertEqual(run("records.stock_out", what=["41.7 g PETG"]).output["parts"][0]["now"], 958.3)

    def test_what_is_told_of_filament_is_kept(self):
        for text, grams in (("I have a new spool of PETG, 1 kg", "1000 g PETG"), ("I bought two spools of black PLA, 1 kg each", "2000 g black PLA"), ("I have 2 kg of PETG", "2000 g PETG"), ("I have half a kilo of TPU", "500 g TPU")):
            self.assertIn(f'what=["{grams} filament"]', filament_meant(text, []), text)
        for text in ("How much PETG do I have, 1 kg?", "I need 1 kg of PLA", "I have a PETG print that weighs 20 g", "I have a new bike"):
            self.assertEqual(filament_meant(text, ["g PETG filament"]), "", text)
        self.assertIn("'bracket'", filament_meant("I printed the bracket, it came loose at the corners. What can I do?", ["g PETG filament"]))
        self.assertEqual(filament_meant("I printed the bracket", []) + filament_meant("I printed the invoice", ["g PETG filament"]), "")

    def test_a_project_nobody_named_begins_with_its_first_entry(self):
        self.assertIn("kind=build, what='Shelf lamp' and as note exactly these words of the user, and nothing else: bracket printed", project_meant("Note in the project shelf lamp: bracket printed", []))
        self.assertIn("journal of 'Shelf lamp'", project_meant("Note in the project shelf lamp: bracket printed", ["Shelf lamp"]))
        self.assertEqual(project_meant("Note in the calendar: dentist", []), "")

    def test_photos_are_sorted_by_the_day_they_were_taken(self):
        folder = self.home / "camera"
        folder.mkdir()
        for name in ("IMG_20261102_080000.jpg", "IMG_20261224_100000.jpg"):
            (folder / name).write_bytes(name.encode())  # a copy: the file itself is from today
        done = self.app.executor.execute("tidy.sort", {"path": str(folder), "by": "date"}, interactive_approver=lambda _payload: True)
        self.assertEqual((done.status, sorted(each.name for each in folder.iterdir() if each.is_dir())), ("succeeded", ["2026-11", "2026-12"]))

    def test_a_mail_is_not_signed_with_a_hole(self):
        tidy = self.app.registry.get("drafts.write").normalize_fn
        for hole in ("[Owner]", "[Your Name]", "[your full name]", "{name}", "[Sender's name]"):
            self.assertEqual(tidy({"body": f"Hi Asha,\n\nI am late.\n\nBest,\n{hole}"})["body"], "Hi Asha,\n\nI am late.\n\nBest", hole)
        self.assertEqual(tidy({"body": "The list is in [brackets]"})["body"], "The list is in [brackets]")

    def test_make_it_shorter_is_about_the_draft(self):
        draft = {"id": 4, "state": "draft", "subject": "Late", "body": "I am late."}
        for text in ("Make it shorter and a bit funnier", "a bit friendlier please", "Add that I am sorry", "Can you rewrite it in Nepali?"):
            self.assertIn("id=4", redraft_meant(text, ["drafts.write"], draft), text)
        for text, tools in (("Make it shorter", ["calendar.add_event"]), ("Make it shorter", []), ("Write a mail to Bikash that I am late", ["drafts.write"]), ("Make tea at five", ["drafts.write"])):
            self.assertEqual(redraft_meant(text, tools, draft), "", text)

    def test_what_is_still_to_come_is_not_before(self):
        item = lambda day, text: {"day": day, "text": text, "ref": "x"}
        output = {"name": "Asha", "contact": None, "open": [], "items": [item("2999-01-02", "Trip"), item("2999-01-01", "Dinner"), item("2020-01-01", "Tea")]}
        self.assertEqual([each[:20] for each in about_lines(output)], ["Ahead:", "- 2999-01-01  Dinner", "- 2999-01-02  Trip  ", "Before:", "- 2020-01-01  Tea  ["])

    def test_who_has_the_drill_is_said(self):
        run = lambda tool, **args: self.app.executor.execute(tool, args, interactive_approver=lambda _payload: True)
        said = lambda done: self.app.registry.get(done.capability_id).answer_fn(self.app.executor.context(), done.args, done.output)
        self.assertEqual(said(run("records.add", kind="item", title="Drill", fields='{"with": "Asha"}')), "Noted: Drill: Asha has it")
        self.assertEqual(said(run("records.edit", what="Drill", fields='{"with": "", "note": ""}')), "Drill is back with you.")

    def test_a_note_about_somebody_is_not_there_twice(self):
        note = lambda value: self.app.executor.execute("contacts.edit", {"who": "Asha", "field": "notes", "value": value}, interactive_approver=lambda _payload: True).output["new"]["notes"]
        note("Likes tea, hates coffee")
        self.assertEqual(note("Likes tea, hates coffee. Moving to Pokhara in March 2027."), "Likes tea, hates coffee. Moving to Pokhara in March 2027.")
        self.assertEqual(note("Has a cat"), "Likes tea, hates coffee. Moving to Pokhara in March 2027.\nHas a cat")
        self.assertIn("\nHas a cat\n", note("Has a catalogue of birds") + "\n", "a part of a word is not the same")

    def test_a_number_where_its_text_is_wanted(self):
        alone = self.app.executor.execute("wellbeing.add", {"sleep_hours": 6}, interactive_approver=lambda _payload: True)
        self.assertEqual((alone.status, alone.output["checkin"]["mood"], alone.output["checkin"]["sleep_hours"]), ("succeeded", None, 6.0))
        done = self.app.executor.execute("wellbeing.add", {"sleep_hours": 6, "mood": 3}, interactive_approver=lambda _payload: True)
        self.assertEqual((done.status, done.args["sleep_hours"]), ("succeeded", "6"))
        for wrong in (True, None, [6], float("nan")):
            with self.assertRaises(CapabilityError):
                self.app.registry.get("wellbeing.add").validate({"sleep_hours": wrong})

    def test_no_number_is_made_up_for_a_pain(self):
        headache = {"kind": "symptom", "what": "Headache", "value": "3"}
        self.assertIn("leave `value` out", number_unsaid("I have a headache since this morning", "records.log", headache))
        for text in ("I have a headache, 3 of 10", "My headache is a seven", "headache, three"):
            self.assertEqual(number_unsaid(text, "records.log", headache), "", text)
        self.assertEqual(number_unsaid("I have a headache", "records.log", {"kind": "symptom", "what": "Headache"}), "")

    def test_what_was_taken_is_noted_the_first_time_too(self):
        self.assertIn("what='Vitamin D' and kind=medicine", took_meant("I took my vitamin D", []))
        self.assertNotIn("kind=", took_meant("I took my vitamin D", ["Vitamin D"]))
        self.assertEqual(took_meant("I took the bus", []), "")

    def test_noted_is_a_claim(self):
        for text in ("Noted — 6 hours is a bit short.", "Noted.", "Recorded: 6 hours"):
            self.assertTrue(CLAIMS.search(text), text)
        self.assertFalse(CLAIMS.search("Noted authors of that time were few."))

    def test_what_was_done_is_an_entry_and_not_due(self):
        for text, part in (("I spent 2 hours on the thesis today", "what='Thesis' and value=120"), ("I worked for an hour and a half on the shop yesterday", "what='Shop' and value=90, which are minutes, on=yesterday"),
                           ("I changed the water filter today", "kind=routine, what='Water filter' and note='changed'"), ("I watered the plants yesterday", "on=yesterday"),
                           ("The car needs an oil change every 6 months, the last one was in October", "ONE plan.run of two steps")):
            self.assertIn(part, done_meant(text), text)
        for text in ("I changed my mind", "I cleaned up the code", "How often do I change the filter?", "I spent 450 on lunch", "Water the plants every 3 days"):
            self.assertEqual(done_meant(text), "", text)
        done = self.app.executor.execute("records.log", {"kind": "time", "what": "Thesis", "value": 120}, interactive_approver=lambda _payload: True)
        self.assertIn("last worked today, 120 minutes", self.app.registry.get("records.log").answer_fn(self.app.executor.context(), done.args, done.output))
        self.assertEqual((done.status, self.app.records.log_of(done.output["item"]["id"])[0]["value"]), ("succeeded", 120))

    def test_a_record_of_something_done_goes_on_to_its_entry(self):
        for text in ("I changed the filter today", "I started reading The Hobbit", "The oil needs a change every 6 months, the last one was in October"):
            self.assertTrue(ALREADY.search(text), text)
        for text in ("Netflix costs 1200 a month", "I want to save 80000 for a laptop", "Pay the water bill by January 9"):
            self.assertFalse(ALREADY.search(text), text)

    def test_news_about_somebody_begins_their_card(self):
        for text in ("Bikash moved to Pokhara", "Asha has a new number 9841234567 and a new job at the museum", "Mina Rai works at the library now", "Ramesh got a new job"):
            self.assertIn("contacts.edit", person_meant(text), text)
        for text in ("Has Bikash moved to Pokhara?", "I moved to Pokhara", "Windows has a new number format", "The shop moved to Thamel", "Bikash owes me 500", "Asha moved to Pokhara, right?"):
            self.assertEqual(person_meant(text), "", text)

    def test_a_finished_book_is_closed(self):
        self.assertIn("records.close what='The Hobbit'", finished_meant("I finished The Hobbit, it was great, 9 of 10", ["The Hobbit", "Dune"]))
        for text in ("I finished the dishes", "I finished The Hobbit?", "I read the news"):
            self.assertEqual(finished_meant(text, ["The Hobbit"]), "", text)

    def test_runs_are_compared_by_the_program(self):
        for text, part in (("I ran 5 km in 28 minutes", "'Run 5 km' and value=28,"), ("I ran 5 km in 26 minutes and 30 seconds", "value=26.5,"), ("I ran 5k in 26:30 yesterday", "value=26.5, which are minutes, on=yesterday"),
                           ("I cycled 20 km in 1:05", "'Ride 20 km' and value=65,"), ("I walked 3 miles in an hour", "'Walk 3 miles' and value=60,")):
            self.assertIn(part, workout_meant(text), text)
        for text in ("I ran 5 km", "I ran 5 km in the rain", "I ran 5 km in ", "I ran the tests in 28 minutes"):
            self.assertEqual(workout_meant(text), "", text)
        for value, said in ((28, "Run 5 km: 28:00"), (26.5, "Run 5 km: 26:30, 1:30 faster than the last time (28:00)"), (27, "Run 5 km: 27:00, 0:30 slower than the last time (26:30)")):
            done = self.app.executor.execute("records.log", {"kind": "benchmark", "what": "Run 5 km", "value": value}, interactive_approver=lambda _payload: True)
            self.assertEqual(self.app.registry.get("records.log").answer_fn(self.app.executor.context(), done.args, done.output), said)
        asked = meant("Am I getting faster at running?", date.today())
        found = self.app.executor.execute(asked.capability, asked.args)
        self.assertEqual(asked.say(found.output), "Run 5 km: 27:00, 0:30 slower than the last time (26:30).")

    def test_an_offer_that_was_passed_over_is_not_made_again(self):
        talk = [{"role": "user", "content": "x"}, {"role": "assistant", "content": "It is saved.\n\nWant me to add the booking reminder?"}]
        self.assertIn("Want me to add the booking reminder?", offered_before("What will the trip cost me?", talk))
        for text, before in (("Yes, do that", talk), ("Add it for Friday", talk), ("What will it cost?", talk[:1])):
            self.assertEqual(offered_before(text, before), "", text)

    def test_the_end_of_a_warranty_is_worked_out(self):
        today = date(2026, 12, 31)
        self.assertIn("2 years from 3 March 2025 end on Wednesday 3 March 2027, in 62 days", span_meant("I have a warranty of 2 years on the drill, bought on 3 March 2025. When does it end?", today))
        self.assertIn("6 months from 31 August 2026 end on Sunday 28 February 2027", span_meant("Bought on August 31, 2026 with 6 months of guarantee, when does it run out?", today))
        for text in ("I bought it on 3 March 2025", "2 years ago I moved", "From 30 February 2025 for 2 years, when does it end?"):
            self.assertEqual(span_meant(text, today), "", text)

    def test_where_a_name_is_used_comes_from_a_search(self):
        found = {"name": "shop", "count": 5, "not_shown": [], "lines": ["shop.py:7:def tax(amount, rate=13):", "tests/test_shop.py:2:from shop import total, tax", "tests/test_shop.py:10:        self.assertEqual(tax(100), 13)", "a.py:1:taxi = 3", "b.py:3:Tax = 1"]}
        asked = meant("Where is tax used in this project?", date.today())
        self.assertEqual((asked.capability, asked.args), ("repos.look", {"words": "tax"}))
        self.assertEqual(asked.say(found).splitlines(), ["Defined:", "- shop.py:7: def tax(amount, rate=13):", "Used:", "- tests/test_shop.py:2: from shop import total, tax", "- tests/test_shop.py:10: self.assertEqual(tax(100), 13)"])
        self.assertIn("Used nowhere else", asked.say({**found, "count": 1, "lines": found["lines"][:1]}))
        self.assertEqual(meant("Which TODOs are in this project?", date.today()).args, {"words": "TODO, FIXME, XXX"})
        for text in ("Where is Asha?", "Where is the bus?", "Where is my passport in this house?", "Where is tax used?"):
            self.assertFalse((it := meant(text, date.today())) and it.capability == "repos.look", text)

    def test_what_is_typed_in_a_hurry_is_answered_at_once(self):
        for text, asks in (("whats on tmrw", "planned"), ("how mcuh is 15% of 2400", "360"), ("am i free fri", "free"), ("how much did I spend yday", "written down for yesterday")):
            self.assertIn(asks, str(answer_now(self.app, text)).lower(), text)
        for text in ("remind me tmrw at 9 to call mina", "add mlik to the shoping list", "tell mina that u come tmrw", "spent 450 lunch"):
            self.assertIsNone(answer_now(self.app, text), text)
        self.assertEqual([longhand(each) for each in ("wat's in ur bag", "note: call u", "u.txt", "the sun sat")], ["wat's in your bag", "note: call u", "u.txt", "the sun sat"])

    def test_a_spool_that_was_bought_is_money_and_stock(self):
        said = filament_meant("I bought a spool of black PETG for 2400", [])
        self.assertIn("and then money.spent amount=2400 what='black PETG filament'", said)
        self.assertIn('what=["1000 g black PETG filament"]', said)
        self.assertIn("No weight was said", said)
        self.assertNotIn("No weight", filament_meant("I bought two spools of PLA, 750 g each, for 3,000", []))
        there = ["g black PETG filament", "g PLA filament", "ESP32 boards"]
        self.assertIn('records.stock_out, what=["34 g black PETG filament"]', filament_meant("I printed a phone stand, it took 34 grams of the PETG", there))
        self.assertEqual(filament_meant("I bought a shirt for 2400", there), "")
        asked = meant("How much PETG is left?", date.today())
        self.assertEqual(asked.say({"items": [{"title": each, "count": 966} for each in there]}), "black PETG filament: 966 g left.")
        self.assertIsNone(asked.say({"items": []}))

    def test_the_name_of_the_computer_is_nobody(self):
        self.assertIn("leave it out", computer_named("remember that for PETG", {"content": "80 degrees on Workhorse's printer"}, "Workhorse"))
        for heard, content, name in (("Workhorse is slow", "Workhorse is slow", "Workhorse"), ("x", "80 degrees", "Workhorse"), ("x", "a pc", "pc")):
            self.assertEqual(computer_named(heard, {"content": content}, name), "", content)

    def test_the_first_of_january(self):
        yes = {"interactive_approver": lambda _payload: True}
        for args in ({"amount": "450", "what": "lunch", "day": "2026-12-31"}, {"amount": "3200", "what": "groceries", "day": "2026-12-05"}):
            self.assertTrue(self.app.executor.execute("money.spent", args, **yes).ok)
        ctx = self.app.executor.context()
        said = "\n".join(month_lines(month_review(ctx, "2027-01", date(2027, 1, 1))))
        self.assertIn("No spending is written down for these days. All of December 2026: 3,650 NPR.", said)
        self.assertIn("There is none in January 2027 either", "\n".join(month_lines(month_review(ctx, "2027-02", date(2027, 2, 1)))))
        self.assertIn("in the same days of November 2026", "\n".join(month_lines(month_review(ctx, "2026-12", date(2026, 12, 6)))))
        self.app.executor.execute("records.log", {"kind": "benchmark", "what": "Run 5 km", "value": 27}, **yes)
        texts = [each["text"] for each in everything(ctx) if each["kind"] == "benchmark"]
        self.assertEqual(texts, ["Run 5 km in 27:00"])
        week = day_or_week(ctx, "this week", date(2026, 12, 6))
        self.assertEqual(day_lines(week), ["Saturday, 5 December:", "- 3200 NPR groceries"])
        self.assertIn("Nothing is kept from Monday, 23 November to Sunday, 29 November 2026.", day_lines(day_or_week(ctx, "last week", date(2026, 12, 6))))
        self.assertEqual(meant("What did I get done this week?", date.today()).args, {"day": "this week"})

    def test_what_was_built_is_kept(self):
        self.assertIn("what='Shelf in the kitchen', note='finished'", made_meant("I finished the shelf in the kitchen", []))
        self.assertIn("on=yesterday", made_meant("I fixed my bike yesterday", []))
        for text in ("I finished the book", "I fixed the bug", "I finished the Hobbit", "I finished work", "Have I finished the shelf?"):
            self.assertEqual(made_meant(text, ["The Hobbit"]), "", text)

    def test_the_new_answers_aloud(self):
        for text, said in (("Run 5 km: 26:30, 1:30 faster than the last time (28:00).", "Run 5 kilometres: 26 minutes and 30 seconds, 1 minute and 30 seconds faster than the last time."), ("- Run 10 km in 1:05:00", "Run 10 kilometres in 1 hour and 5 minutes."),
                           ("black PETG filament: 966 g left.", "black PETG filament: 966 grams left."), ("The train leaves at 14:30.", "The train leaves at 14:30."),
                           ("Defined:\n- shop.py:7: def tax(a):\nUsed:\n- tests/test_shop.py:2: import tax\n- tests/test_shop.py:9: tax(1)", "Defined in shop.py, used in 2 lines of test shop.py. The lines are on the screen."),
                           ("Defined:\n- shop.py:7: def tax(a):\nUsed nowhere else in this project.", "Defined in shop.py, used nowhere else.")):
            self.assertEqual(spoken(text), said)

    def test_health_told_in_passing(self):
        from sakura.said import health_meant, took_meant

        for text, wanted in (("I slept six and a half hours", "wellbeing.add now with sleep_hours=6.5."), ("Slept 5 hours, bad night", "sleep_hours=5 and note='bad night'"), ("I slept five hours bad night.", "sleep_hours=5 and note='bad night'"), ("My head hurt since noon.", "note='since noon'"), ("I drank 3 glasses of water", "what='Water', value=3 and note='glass', exactly so and kind=measure"),
                             ("I weigh 74.2 kg today", "what='Weight', value=74.2. "), ("Blood pressure 128 over 84 this morning", "value=128 and note='128/84'"), ("My head hurts since noon", "what='Headache', no value and note='since noon' and kind=symptom")):
            self.assertIn(wanted, health_meant(text, {"measure": ["Weight"]}), text)
        for text in ("My chest hurts", "I have the worst headache of my life", "My back hurts, what can I do?", "I have a cold drink", "Had lunch with Asha"):
            self.assertEqual(health_meant(text, {}), "", text)
        self.assertIn("'Vitamin D' and kind=medicine", took_meant("Took my vitamin D", []))
        self.assertEqual(took_meant("Took the bus", []), "")

    def test_glasses_are_added_up_and_pressure_has_two_numbers(self):
        from sakura import everyday
        from sakura.db import Database
        from sakura.records import RecordStore, line

        store, day = RecordStore(Database(self.home / "own.db")), date(2026, 12, 31)
        water, pressure, weight = (store.add("measure", each, today=day)["id"] for each in ("Water", "Blood pressure", "Weight"))
        store.log(water, value=3, note="glass", today=day)
        self.assertTrue(line(store.log(water, value=4, note="glass", today=day), day).endswith("7 glasses today"))
        self.assertTrue(line(store.log(pressure, value=128, note="128/84", today=day), day).endswith(": 128/84"))
        store.log(weight, value=74.2, today=day)
        self.assertTrue(line(store.log(weight, value=74, today=day), day).endswith(": 74"))
        asked = everyday.meant("How much water did I drink today?", day)
        self.assertEqual(asked.say({"items": store.list("measure", words="water", today=day)}), "7 glasses of water today.")
        self.assertEqual(asked.say({"items": store.list("measure", words="water", today=date(2027, 1, 1))}), "No water is noted for today.")

    def test_the_weight_against_before_and_what_was_written(self):
        from sakura import everyday
        from sakura.db import Database
        from sakura.records import RecordStore

        store, days = RecordStore(Database(self.home / "own.db")), [date(2026, 12, 1), date(2026, 12, 31), date(2027, 1, 3)]
        weight, garden = store.add("measure", "Weight", today=days[0])["id"], store.add("build", "Balcony garden", today=days[0])["id"]
        ask = lambda text, **by: (asked := everyday.meant(text, days[2])).say({"items": store.list(asked.args.get("kind"), words=asked.args["words"], today=days[2])})  # noqa: E731
        store.log(weight, value=75, today=days[0])
        self.assertTrue(ask("Is my weight going down?").startswith("Only one day is noted so far: 75 kg."))
        store.log(weight, value=74.2, today=days[1])
        store.log(weight, value=74, today=days[2])
        self.assertEqual(ask("Is my weight going down?"), "74 kg, 0.2 kg less than on Thursday 31 December 2026 (74.2), and 1 kg less than on Tuesday 1 December 2026 (75), the first one.")
        self.assertIsNone(ask("What did I write about the balcony garden?"))
        store.log(garden, note="the tomatoes need a deeper pot", today=days[1])
        for text in ("What did I write about the balcony garden?", "What did I note about tomatoes?"):
            self.assertEqual(ask(text), "Balcony garden, 31 December 2026: the tomatoes need a deeper pot")

    def test_a_file_one_folder_further_is_named_and_not_read(self):
        from sakura.said import file_elsewhere

        home, here = self.home / "me", self.home / "me" / "projects" / "blog"
        here.mkdir(parents=True)
        (home / "Documents").mkdir()
        (home / "Documents" / "lease.txt").write_text("SECRET RENT")
        (home / "Documents" / ".env.txt").write_text("x")
        said = file_elsewhere("How many days until I move in? It's in lease.txt", here, home)
        self.assertIn("is not in the open folder but in ~/Documents", said)
        self.assertNotIn("SECRET", said)
        self.assertEqual(file_elsewhere("What is in lease.txt?", home / "Documents", home), "")
        self.assertEqual(file_elsewhere("What is in lease.txt?", home, home), "", "below the open folder she may read it")
        self.assertEqual(file_elsewhere("What is in other.txt?", here, home), "")
        (here / "lease.txt").write_text("here")
        self.assertEqual(file_elsewhere("What is in lease.txt?", here, home), "")

    def test_a_game_that_fits_so_many(self):
        from sakura.said import games_meant

        four = games_meant("Which game should we play tonight, there are four of us and we have a deck of cards?")
        for name in ("Call Break", "Hearts", "Cheat"):
            self.assertIn(name, four)
        for name in ("Gin Rummy", "Klondike", "Charades", "Mafia"):
            self.assertNotIn(name, four)
        self.assertIn("fit 4 players", games_meant("What can we play with three friends?"))
        self.assertIn("Mafia", games_meant("What can we play without cards, we are 8 people?"))
        for text in ("Which game should I buy on Steam for two players?", "What games are on tonight?", "What should we play next, there are four of us, a video game"):
            self.assertEqual(games_meant(text), "", text)

    def test_for_how_many_a_recipe_is(self):
        run = lambda **fields: self.app.executor.execute("records.add", {"kind": "recipe", "title": f"Soup {len(fields)}", "fields": json.dumps({"ingredients": ["1 kg tomatoes"], **fields})}, interactive_approver=lambda _payload: True)  # noqa: E731
        self.assertIn("for how many people", run().output["note"])
        self.assertNotIn("note", run(serves=4).output)
        changed = self.app.executor.execute("records.edit", {"what": "Soup 0", "fields": '{"serves": 2}'}, interactive_approver=lambda _payload: True)
        self.assertEqual(self.app.registry.get("records.edit").answer_fn(self.app.executor.context(), changed.args, changed.output), "Changed: Soup 0, serves: 2")

    def test_what_is_planned_was_not_done(self):
        run = lambda tool, **args: self.app.executor.execute(tool, args, interactive_approver=lambda _payload: True)
        run("records.add", kind="task", title="Gym", due="tomorrow")
        run("records.add", kind="bill", title="Electricity", fields='{"amount": 2340, "currency": "NPR"}', due="+12d")
        run("records.log", what="Electricity", note="Paid NPR 2340")
        run("records.add", kind="decision", title="We take the train", fields='{"why": "it is cheaper"}')
        said = day_lines(day_or_week(self.app.executor.context(), "today", date.today()))[1:]
        self.assertEqual(said[-1], "- New task: Gym")  # behind what was done
        self.assertEqual([each for each in said if "Electricity" in each], ["- Electricity: paid NPR 2340"])
        self.assertTrue(any(each.startswith("- We take the train") for each in said))

    def test_a_project_and_its_parts_at_once(self):
        from sakura.instant import answer_now
        from sakura.said import project_meant

        told = "I'm starting a project: a weather station with an ESP32"
        self.assertIn("records.edit, what='Weather station'", project_meant("It still needs a breadboard and jumper wires", ["Shelf", "Weather station"], before=told))
        self.assertEqual(project_meant("It still needs a new battery", ["Shelf", "Weather station"], before="My car does not start"), "")
        run = lambda tool, **args: self.app.executor.execute(tool, args, interactive_approver=lambda _payload: True)
        run("records.add", kind="build", title="Weather station", fields='{"needs": ["1 breadboard", "1 10k resistor"]}')
        run("records.stock_in", what=["20 10k resistors"], place="blue box")
        said = answer_now(self.app, "What do I still need to buy for the weather station?").answer
        self.assertIn("To buy: 1 breadboard", said)
        self.assertIn("10k resistor: there, blue box", said)
        self.assertIsNone(answer_now(self.app, "What do I still need to buy for the party?"))
        self.assertIsNone(answer_now(self.app, "What did I do for the weather station?"))
        run("records.log", what="Weather station", note="soldered the sensor")
        run("records.log", what="Weather station", note="drilled the case")
        today = date.today()
        self.assertEqual(sorted(answer_now(self.app, "What did I do for the weather station?").answer.splitlines()), sorted(["Weather station:", f"- {today.day} {today:%B}: soldered the sensor", f"- {today.day} {today:%B}: drilled the case"]))

    def test_time_for_studying_at_once(self):
        from sakura.instant import answer_now
        from sakura.said import done_meant, sources_meant

        self.assertIn("what='Networks' and value=45", done_meant("I studied networks for 45 minutes"))
        self.assertIn("Nothing is noted for this week", answer_now(self.app, "How long did I study this week?").answer)
        run = lambda **args: self.app.executor.execute("records.log", args, interactive_approver=lambda _payload: True)
        run(kind="time", what="Networks", value="45")
        self.assertEqual(answer_now(self.app, "How long did I study today?").answer, "45 minutes today, on Networks.")
        run(kind="time", what="Thesis", value="120")
        self.assertEqual(answer_now(self.app, "How long did I study this week?").answer, "2 hours 45 minutes this week:\n- Thesis: 2 hours\n- Networks: 45 minutes")
        self.assertEqual(answer_now(self.app, "How long did I work on the thesis this week?").answer, "2 hours this week, on Thesis.")
        for text in ("Which source could I cite for TCP congestion control?", "I need three papers about coral reefs", "Give me some scientific literature on sleep"):
            self.assertIn("open each one and check it", sources_meant(text), text)
        for text in ("Where is the source code?", "Is it open source?", "The printer is out of paper"):
            self.assertEqual(sources_meant(text), "", text)

    def test_my_projects_at_once(self):
        from sakura import everyday
        asked = everyday.meant("What are my projects?", date(2026, 12, 31))
        rows = [{"title": "Shelf", "last": None, "fields": {}}, {"title": "Balcony garden", "last": {"note": "deeper pots"}, "fields": {}}]
        self.assertEqual(asked.say({"items": rows}), "2 projects:\n- Shelf\n- Balcony garden: deeper pots")
        self.assertEqual(asked.say({"items": rows[1:]}), "One project: Balcony garden: deeper pots")
        self.assertIsNone(asked.say({"items": []}))  # then it may be about code, and the model has it

    def test_petg_as_it_is_heard(self):
        for heard, right in (("How much peck is left?", "How much PETG is left?"), ("How much water did I drink to day?", "How much water did I drink today?"), ("How much black pig do I have?", "How much black PETG do I have?"), ("I bought a spool of Black Pet for 2,400.", "I bought a spool of Black PETG for 2,400."),
                             ("I printed a bracket. It took 34 grams of the pec.", "I printed a bracket. It took 34 grams of the PETG."), ("What temperature does Peck need?", "What temperature does PETG need?"), ("I have a kilo of pet.", "I have a kilo of PETG.")):
            self.assertEqual(tidy(heard), right)
        for text in ("I bought 2 kg of pet food", "How much is a pet?", "I have a pet", "Pick a card", "How much pet food do I have?", "A pig weighs 100 kg"):
            self.assertEqual(tidy(text), text)

    def test_a_date_among_the_fields_is_the_date(self):
        done = self.app.executor.execute("records.add", {"kind": "bill", "title": "Rent", "fields": json.dumps({"amount": 900, "currency": "NPR", "due": "2027-01-12"})}, actor="user", source="cli")
        self.assertEqual((done.status, self.app.records.list("bill")[0]["next_due"]), ("succeeded", "2027-01-12"))

    def test_a_list_as_a_model_writes_it(self):
        for written, things in (("[rice]", "rice"), ("[rice, two pens]", "rice,two pens"), ('["rice", "two pens"]', "rice,two pens"), ("rice, two pens", "rice,two pens"), ("Two pens", "Two pens")):
            with self.subTest(written):
                capability, args = parse_step(f"todo.board_add name=Shopping what=eggs more={written}", self.app.registry)
                self.assertEqual(",".join(args["more"]), things)
                self.assertEqual(parse_step(format_step(capability, args), self.app.registry)[1], args)
        capability, args = parse_step('todo.board_add name=Shopping what=eggs more=["salt, coarse", "rice"]', self.app.registry)
        self.assertEqual(list(parse_step(format_step(capability, args), self.app.registry)[1]["more"]), ["salt, coarse", "rice"])

    def test_an_invoice_that_came_is_a_bill(self):
        shown = self.preview("plan.run", {"steps": ['records.add kind=invoice title=Invoice 4471 fields={"amount": 18500, "currency": "NPR", "from": "Bikash"} due=2027-01-12', "reminder.set message=Invoice 4471 is due when: 2027-01-10 09:00"]})
        self.assertIn("add the bill", shown["steps"][0]["effect"])
        self.assertIn("Bikash", str(shown["steps"][0]))
        self.assertIn("10 January", str(shown["steps"][1]))
        with self.assertRaisesRegex(CapabilityError, "came to the owner is kind=bill"):
            self.preview("records.add", {"kind": "invoice", "title": "Invoice 4471", "fields": '{"amount": 5}'})

    def test_a_date_with_am_or_pm(self):
        for text, same in (("2031-01-10 9am", "2031-01-10T09:00"), ("2031-01-10 at 12:30 pm", "2031-01-10T12:30"), ("2031-01-10T9:15 PM", "2031-01-10T21:15"), ("2031-01-10 12am", "2031-01-10T00:00")):
            self.assertEqual(parse_when(text), parse_when(same), text)
        with self.assertRaises(JobError):
            parse_when("2031-01-10 13pm")

    def test_nobody_is_asked_for_what_cannot_be_done(self):
        with self.assertRaisesRegex(CapabilityError, "a bill needs its date"):
            self.preview("records.add", {"kind": "bill", "title": "Rent", "fields": '{"amount": 900}'})
        self.app.records.add("task", "Water the plants")
        with self.assertRaisesRegex(CapabilityError, "already an open task"):
            self.preview("records.add", {"kind": "task", "title": "water the plants"})

    def test_a_step_that_needs_what_an_earlier_one_makes(self):
        (self.home / "Documents").mkdir()
        (self.home / "Documents" / "costs.txt").write_text("Hotel 7500\n")
        folder = self.home / "Documents" / "Trip"
        with mock.patch.dict("os.environ", {"HOME": str(self.home)}), self.assertRaisesRegex(CapabilityError, r"step 3, files.read: there is no such file.*Nothing ran\. Call plan\.run with the steps before this one"):
            self.preview("plan.run", {"steps": [f"files.folder path={folder}", f"files.move path={self.home}/Documents/costs.txt folder={folder}", f"files.read path={folder}/costs.txt"]})
        self.assertFalse(folder.exists())


if __name__ == "__main__":
    unittest.main()
