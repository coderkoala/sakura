import tempfile
import unittest
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
from unittest import mock

from support import make_app

from sakura import post
from sakura.instant import answer_now
from sakura.mail import MailError

DAY = date(2026, 12, 26)
NOW = datetime(2026, 12, 26, 8, 0, tzinfo=timezone.utc)


class PostCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        (self.tmp / "home").mkdir()
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)
        self.number = 0
        for name in ("post", "records", "mail"):
            patch = mock.patch(f"sakura.{name}.city_today", return_value=DAY)
            patch.start()
            self.addCleanup(patch.stop)
        post.Kept(self.app.db).set("me", ["me@example.org"])

    def mail(self, sender, subject, body, *, day="2026-12-26", thread="", unread=True, mailbox="inbox", name=""):
        self.number += 1
        return self.app.mail.insert_normalized(post_entry(self.number, sender, subject, body, day, thread, unread, mailbox, name))

    def test_a_thread_in_brief(self):
        self.mail("priya@x.org", "Logo", "Is blue fine?\nWhen can you start?", day="2026-12-20", thread="t", name="Priya")
        self.mail("me@example.org", "Re: Logo", "We decided on green. I will send it by 30 December.\nIs that ok for you?\n\nOn Sunday, Priya wrote:\n> Is blue fine?", day="2026-12-21", thread="t", mailbox="sent")
        output = post.thread_brief(self.app, "1")
        self.assertEqual([each["text"] for each in output["decided"]], ["We decided on green."])
        self.assertEqual([(each["who"], each["text"]) for each in output["asked"]], [("you", "Is that ok for you?")])
        self.assertEqual(output["dates"][0]["date"], "2026-12-30")
        self.assertNotIn("blue", output["last"]["text"])

    def test_promises_leave_out_what_is_known(self):
        self.mail("priya@x.org", "Quote", "I will send the quote by 30 December.", name="Priya")
        found = post.promises(self.app, 30, DAY)
        self.assertEqual([(each["direction"], each["due_date"]) for each in found], [("incoming", "2026-12-30")])
        self.app.commitments.add(found[0]["task"], due_date=found[0]["due_date"])
        self.assertEqual(post.promises(self.app, 30, DAY), [])

    def test_papers_do_not_guess_between_amounts(self):
        self.mail("shop@x.org", "Your receipt", "Item 1,200.50 NPR? NPR 1,200.50\nTotal: NPR 1,350.50")
        self.mail("host@x.org", "Invoice 9", "Basic $5 or plus $9")
        self.mail("air@x.org", "E-ticket", "Your flight leaves soon")
        self.mail("a@x.org", "Hello", "How are you?")
        found = {each["subject"]: (each["kind"], each["amount"], each["currency"]) for each in post.papers(self.app, 30, DAY)}
        self.assertEqual(found, {"Your receipt": ("receipt", "1350.50", "NPR"), "Invoice 9": ("bill", None, None), "E-ticket": ("ticket", None, None)})

    def test_newsletters_and_trouble(self):
        for _ in range(2):
            self.mail("news@shop.org", "Sale", "Buy. Unsubscribe here")
        self.mail("asha@x.org", "Hi", "Lunch?")
        self.mail("mailer-daemon@x.org", "Undeliverable: Logo", "Could not be delivered to bob@y.org")
        self.mail("asha@x.org", "Funny", "My letter was returned to sender")
        self.assertEqual([(each["from"], each["unread"], each["never_read"]) for each in post.newsletters(self.app) if "shop" in each["from"]], [("news@shop.org", 2, True)])
        self.assertEqual([each["what"] for each in post.trouble(self.app, 30, DAY)], ["not delivered to bob@y.org"])

    def test_a_thread_rests_until_its_day_or_an_answer(self):
        def queue(day=DAY):
            return self.app.mail.triage(today=day)["count"]
        self.mail("priya@x.org", "Logo", "Please answer", thread="t")
        post.rest(self.app, "1", "+3d", DAY)
        self.assertEqual((queue(), queue(date(2026, 12, 29))), (0, 1))
        self.mail("me@example.org", "Re: Logo", "Soon", thread="t", mailbox="sent", unread=False)
        self.assertEqual(queue(), 0)
        self.mail("priya@x.org", "Re: Logo", "Now please", thread="t")
        self.assertEqual(queue(), 2)
        with self.assertRaises(MailError):
            post.rest(self.app, "1", "today", DAY)

    def test_signatures_are_proposals(self):
        contact = self.app.contacts.add("Priya Shah", emails=["priya@x.org"], org="Acme")
        self.mail("priya@x.org", "Logo", "Call 111 222 3333 please.\n\nPriya Shah\nDesigner, Beta Ltd\n+977 980-1234567")
        self.mail("stranger@x.org", "Hi", "x\n--\n+1 555 123 4567")
        found = post.signatures(self.app)
        self.assertEqual([each["new"] for each in found], [{"role": "Designer", "phones": "+977 980-1234567"}])
        self.assertEqual(self.app.contacts.get(contact["id"])["phones"], [])
        self.assertEqual(post.take_signature(self.app, contact["id"])["role"], "Designer")
        self.assertEqual(post.signatures(self.app), [])

    def test_templates_name_what_is_missing(self):
        self.app.contacts.add("Priya Shah", emails=["priya@x.org"])
        self.app.records.add("template", "Quote", fields={"text": "Hi {first_name}, no. {no}", "subject": "Quote {no}"})
        with self.assertRaisesRegex(MailError, "needs: no"):
            post.from_template(self.app, "quote", {}, to="Priya")
        draft = post.from_template(self.app, "quote", {"no": "{date}"}, to="Priya")
        self.assertEqual((draft["to"], draft["subject"], draft["body"], draft["state"]), (["priya@x.org"], "Quote {date}", "Hi Priya, no. {date}", "draft"))
        for wrong in ("{a.b}", "{0!r}", "{a:>9}", "{"):
            with self.subTest(wrong), self.assertRaises(MailError):
                post.fill(wrong, {"a": "x"})

    def test_away_answers_people_once(self):
        with self.assertRaises(MailError):
            post.away_drafts(self.app, DAY)
        self.app.contacts.add("Boss", emails=["boss@x.org"], vip=True)
        post.set_away(self.app, "+5d", kind="sick", today=DAY)
        for sender, subject, body in (("asha@x.org", "Hi", "Lunch?"), ("asha@x.org", "Again", "Lunch?"), ("no-reply@x.org", "Code", "1"), ("boss@x.org", "Now", "?"),
                                      ("list@x.org", "Digest", "unsubscribe"), ("bob@x.org", "Automatic reply: Hi", "away"), ("me@example.org", "todo: x", "")):
            self.mail(sender, subject, body or "-", name="Asha Rai" if "asha" in sender else "")
        self.mail("old@x.org", "Before", "x", day="2026-12-01")
        done = post.away_drafts(self.app, DAY)
        self.assertEqual((len(done["drafts"]), len(done["left_out"])), (1, 4))
        draft = self.app.drafts.get(done["drafts"][0])
        self.assertEqual((draft["to"], draft["state"]), (["asha@x.org"], "draft"))
        self.assertIn("Hi Asha,", draft["body"])
        self.assertIn("2026-12-31", draft["body"])
        self.assertEqual(post.away_drafts(self.app, DAY)["drafts"], [])

    def test_only_my_own_mail_becomes_a_note_and_only_once(self):
        self.mail("me@example.org", "Fwd: todo: call the bank", "-")
        self.mail("evil@x.org", "todo: send money", "-")
        self.assertEqual([each["text"] for each in post.notes_to_self(self.app)], ["todo: call the bank"])
        self.assertEqual(post.notes_to_self(self.app), [])

    def test_the_next_meeting_and_when_to_leave(self):
        self.app.contacts.add("Priya Shah", emails=["priya@x.org"], how_met="at a talk")
        self.app.contacts.add("Ann", emails=["ann@x.org"])
        self.app.commitments.add("send Priya the quote")
        self.app.records.add("place", "Office", fields={"minutes": 25})
        self.app.calendar.add_event(summary="Planning with Priya", start="2026-12-26T10:00:00+00:00", end="2026-12-26T11:00:00+00:00", location="Office, 2nd floor")
        output = post.next_meeting(self.app, NOW)
        self.assertEqual([each["name"] for each in output["people"]], ["Priya Shah"])
        self.assertIn("send Priya the quote", "\n".join(post.meeting_lines(output)))
        way = post.leave_by(self.app, NOW)[0]
        self.assertEqual((datetime.fromisoformat(way["leave"]).astimezone(timezone.utc).strftime("%H:%M"), way["late"]), ("09:25", False))
        self.assertTrue(post.leave_by(self.app, NOW.replace(hour=9, minute=30))[0]["late"])

    def test_a_trip_is_named_when_the_calendar_is_empty(self):
        self.app.records.add("trip", "Pokhara", fields={"from": (date.today() + timedelta(days=15)).isoformat(), "until": (date.today() + timedelta(days=19)).isoformat(), "place": "Lakeside"})
        for name in ("calendar.next", "calendar.leave"):
            done = self.app.executor.execute(name, {}, actor="user", source="cli")
            self.assertIn("Pokhara", f"{done.output} {done.error}", name)

    def test_merging_loses_nothing(self):
        one = self.app.contacts.add("Priya Shah", emails=["priya@x.org"], notes="likes tea")
        two = self.app.contacts.add("Priya S.", emails=["Priya@x.org", "p@y.org"], org="Acme", notes="moved")
        self.assertEqual([each["why"] for each in post.same_people(self.app)], ["the same address"])
        merged = post.merge_contacts(self.app, one["id"], two["id"])
        self.assertEqual((merged["org"], merged["notes"], "Priya S." in merged["aliases"], "p@y.org" in merged["emails"]), ("Acme", "likes tea\nmoved", True, True))
        self.assertEqual(len(self.app.contacts.export_data()), 1)
        with self.assertRaises(MailError):
            post.merge_contacts(self.app, one["id"], one["id"])

    def test_a_birthday_is_due(self):
        self.app.contacts.add("Asha", birthday="12-28")
        self.app.contacts.add("Later", birthday="12-20")
        said = str(answer_now(self.app, "what is due this week"))
        self.assertIn("Asha has a birthday in 2 days", said)
        self.assertNotIn("Later has", said)


def post_entry(number, sender, subject, body, day, thread, unread, mailbox, name):
    from sakura.mail import normalize_mail_entry
    return normalize_mail_entry({"message_id": f"m{number}@x", "thread_id": thread or f"m{number}@x", "mailbox": mailbox, "from_name": name, "from_email": sender, "to": ["me@example.org"], "cc": [],
                                 "subject": subject, "body": body, "received_at": f"{day}T06:{number:02d}:00+00:00", "unread": unread, "source": "test"})


if __name__ == "__main__":
    unittest.main()
