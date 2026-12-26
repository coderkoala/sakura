import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from support import env_with_fake_bin, make_app, write_executable
from test_post import post_entry

from sakura import feeds, rules
from sakura.focus import be_quiet, start_timer
from sakura.rules import check, load_rules, sleeps_until, tick

NOW = datetime(2026, 12, 26, 12, 0).astimezone()  # noon here, a Saturday
MINUTE = timedelta(minutes=1)


class RuleCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        (self.tmp / "home").mkdir()
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)
        quiet = mock.patch.dict("os.environ", {"DISPLAY": "", "WAYLAND_DISPLAY": ""})
        quiet.start()
        self.addCleanup(quiet.stop)

    def rules(self, text):
        path = self.app.paths.rules_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        self.app.rules = load_rules(path)
        self.assertIsNone(self.app.rules.problem)

    def told(self):
        return [row["body"] for row in self.app.db.conn.execute("SELECT body FROM notifications ORDER BY id")]

    def log(self):
        return [(each["rule"], each["did"]) for each in feeds._get(self.app.db, "rules.log", [])]

    def mail(self, number, sender, subject, body="Hello"):
        self.app.mail.insert_normalized(post_entry(number, sender, subject, body, "2026-12-26", "", True, "inbox", ""))


class FileTests(RuleCase):
    def test_the_template_is_right_and_a_mistake_is_named(self):
        self.rules(rules.TEMPLATE)
        self.assertEqual(sorted(self.app.rules.rules), ["boss", "coffee", "disk", "forgotten", "friday", "meeting", "morning", "pause"])
        for text, said in (('[rules.x]\nwhen = "moon"', "when must be"), ('[rules.x]\nwhen = "disk"', "needs: over"), ('[rules.x]\nwhen = "time"\nat = "25:00"', "time such as"),
                           ('[rules.x]\nwhen = "disk"\nover = 80\nagain = "10s"', "at least 5m"), ('[rules.x]\nwhen = "mail"\nagain = "1h"', "for what lasts"), ('[rules.x]\nwhen = "unit"\nexec = "rm"', "unknown settings"),
                           ('[rules.x]\nwhen = "unit"\ndo = "run"', "goes together"), ('[rules.x]\nwhen = "battery"', "over or under"), ('[sleep]\nfrom = "22:00"', "until must be")):
            with self.subTest(text):
                self.app.paths.rules_path.write_text(text)
                config = load_rules(self.app.paths.rules_path)
                self.assertIn(said, config.problem)
                self.assertEqual(config.rules, {})

    def test_sleep_goes_over_midnight(self):
        self.rules('[sleep]\nfrom = "22:30"\nuntil = "07:00"')
        for hour, minute, day in ((12, 0, None), (22, 29, None), (22, 30, 27), (3, 0, 26), (7, 0, None)):
            with self.subTest(hour=hour, minute=minute):
                end = sleeps_until(self.app.rules, NOW.replace(hour=hour, minute=minute))
                self.assertEqual(end.day if end else None, day)


class TickTests(RuleCase):
    def test_a_time_fires_once_a_day_also_late(self):
        self.rules('[rules.pill]\nwhen = "time"\nat = "13:00"\nsay = "Take it"\n[rules.past]\nwhen = "time"\nat = "09:00"\n[rules.monday]\nwhen = "time"\nat = "13:00"\ndays = ["mon"]')
        for later in (0, 59, 60, 61, 300):
            tick(self.app, NOW + later * MINUTE)
        self.assertEqual(self.told(), ["Take it"])
        tick(self.app, NOW + timedelta(days=1, hours=6))
        self.assertEqual(self.told(), ["Take it", "Take it", "past"], "a rule does not fire for a time before it was written")

    def test_an_event_before_and_after(self):
        start = NOW + 30 * MINUTE
        self.app.calendar.add_event(summary="Standup", start=start.isoformat(), end=(start + 15 * MINUTE).isoformat())
        self.rules('[rules.soon]\nwhen = "event"\nbefore = 10\nsay = "{what} in {minutes}"\n[rules.notes]\nwhen = "ended"\nwords = "standup"\ndo = "todo"\nsay = "Notes of {what}"')
        for later in range(0, 60, 1):
            tick(self.app, NOW + later * MINUTE)
        self.assertEqual(self.told(), ["Standup in 10"])
        self.assertEqual([each["title"] for each in self.app.records.list("task")], ["Notes of Standup"])

    def test_mail_that_was_there_before_is_left_alone(self):
        self.mail(1, "boss@x.org", "Old")
        self.rules('[rules.boss]\nwhen = "mail"\nfrom = "boss@"\ndo = "todo"\nsay = "Answer {what}"\n[rules.bill]\nwhen = "mail"\nwords = "invoice, bill"')
        tick(self.app, NOW)
        self.mail(2, "boss@x.org", "Budget")
        self.mail(3, "shop@x.org", "Your bill")
        self.mail(4, "shop@x.org", "A billion offers")
        for later in (1, 2):
            tick(self.app, NOW + later * MINUTE)
        self.assertEqual([each["title"] for each in self.app.records.list("task")], ["Answer boss@x.org: Budget"])
        self.assertEqual(self.told(), ["shop@x.org: Your bill"])

    def test_a_state_is_told_again_only_when_asked_or_when_it_came_back(self):
        self.rules('[rules.once]\nwhen = "disk"\nover = 80\nsay = "once"\n[rules.often]\nwhen = "disk"\nover = 80\nagain = "1h"\nsay = "often"')
        usage = lambda percent: mock.patch("sakura.rules.shutil.disk_usage", return_value=mock.Mock(used=percent, free=100 - percent))
        with usage(90):
            for later in range(0, 121, 10):
                tick(self.app, NOW + later * MINUTE)
        self.assertEqual((self.told().count("once"), self.told().count("often")), (1, 3))
        with usage(70):
            tick(self.app, NOW + 200 * MINUTE)
        with usage(90):
            tick(self.app, NOW + 201 * MINUTE)
        self.assertEqual(self.told().count("once"), 2)

    def test_what_is_due_and_a_folder(self):
        folder = self.tmp / "home" / "drop"
        folder.mkdir()
        self.app.watchers.add("drop", str(folder))
        self.app.records.add("bill", "Rent", due="2026-12-26")
        self.rules('[rules.bills]\nwhen = "due"\nkind = "bill"\n[rules.drop]\nwhen = "file"\nfolder = "drop"')
        with mock.patch("sakura.rules.city_today", return_value=NOW.date()):
            tick(self.app, NOW)
            (folder / "scan.pdf").write_text("x")
            tick(self.app, NOW + MINUTE)
            tick(self.app, NOW + 2 * MINUTE)
        self.assertEqual(self.told(), ["Rent (bill) is due 2026-12-26", "new in drop: scan.pdf"])

    def test_a_rule_can_only_read(self):
        self.rules('[rules.look]\nwhen = "time"\nat = "12:01"\nrun = "todo.stale"\n[rules.write]\nwhen = "time"\nat = "12:01"\nrun = "files.write"\nargs = {path = "~/x", content = "y"}\n[rules.none]\nwhen = "time"\nat = "12:01"\nrun = "no.such"')
        problems = {each["rule"]: each["problem"] for each in check(self.app, NOW)}
        self.assertIsNone(problems["look"])
        self.assertTrue(problems["write"] and problems["none"], problems)
        tick(self.app, NOW)
        tick(self.app, NOW + MINUTE)
        self.assertEqual(sorted(self.log()), [("look", "told"), ("none", "failed"), ("write", "failed")])
        self.assertFalse((self.tmp / "home" / "x").exists())
        self.assertEqual(len(self.app.approvals.list()), 0)

    def test_a_feed_that_is_off_is_not_asked_and_said_once(self):
        self.rules('[rules.air]\nwhen = "air"\nover = 100\n[rules.dollar]\nwhen = "rate"\ncurrency = "usd"\nover = 150')
        with mock.patch("sakura.feeds.load", side_effect=AssertionError("asked")):
            tick(self.app, NOW)
            tick(self.app, NOW + MINUTE)
        self.assertEqual(sorted(self.log()), [("air", "failed"), ("dollar", "failed")])
        feeds.switch(self.app.db, "air", True)
        with mock.patch("sakura.feeds.load", side_effect=feeds.FeedError("no answer")) as load:
            for later in range(2, 12):
                tick(self.app, NOW + later * MINUTE)
        self.assertEqual(load.call_count, 1, "a feed that does not answer is not asked each minute")
        with mock.patch("sakura.feeds.load", return_value={"data": {"index": 180}}):
            tick(self.app, NOW + 60 * MINUTE)
        self.assertEqual(self.told(), ["the air in Kathmandu has an index of 180"])

    def test_sleep_and_quiet_hold_but_nothing_is_lost(self):
        self.rules('[sleep]\nfrom = "12:00"\nuntil = "13:00"\n[rules.a]\nwhen = "time"\nat = "12:10"\n[rules.b]\nwhen = "time"\nat = "12:10"\nthrough = true')
        tick(self.app, NOW)
        tick(self.app, NOW + 10 * MINUTE)
        self.assertEqual(sorted(self.log()), [("a", "held"), ("b", "told")])
        tick(self.app, NOW + 60 * MINUTE)
        tick(self.app, NOW + 61 * MINUTE)
        self.assertEqual(self.told()[2:], ["1 thing came while it was quiet: sakura jobs notifications"])

    def test_check_changes_nothing(self):
        self.app.records.add("bill", "Rent", due="2026-12-20")
        self.rules('[rules.bills]\nwhen = "due"')
        dump = lambda: list(map(tuple, self.app.db.conn.execute("SELECT * FROM session_state")))
        before = dump()
        self.assertTrue(check(self.app, NOW)[0]["would"])
        self.assertEqual((dump(), self.told()), (before, []))

    def test_one_broken_rule_does_not_stop_the_others_or_reminders(self):
        self.rules('[rules.bad]\nwhen = "unit"\n[rules.bills]\nwhen = "due"')
        self.app.records.add("bill", "Rent", due="2026-12-20")
        with mock.patch("sakura.machine._failed_units", side_effect=RuntimeError("boom")):
            tick(self.app, NOW)
        self.assertEqual(sorted(self.log()), [("bad", "failed"), ("bills", "told")])
        self.app.jobs.submit_reminder("tea")
        self.app.jobs.each_minute = mock.Mock(side_effect=RuntimeError("boom"))
        self.assertEqual(self.app.jobs.worker(once=True), 1)
        self.assertIn("tea", self.told())

    def test_a_timer_that_ran_out_says_so_once(self):
        start_timer(self.app, "Report", 25, datetime.now(timezone.utc) - timedelta(minutes=26))
        for _ in range(3):
            self.app.jobs.worker(once=True)
        self.assertEqual(self.told(), ["Time is up: Report"])

    def test_a_forgotten_timer(self):
        self.rules('[rules.still]\nwhen = "timer"\nover = 60\nagain = "1h"')
        start_timer(self.app, "Report", None, NOW)
        for later in (0, 60, 61, 62, 121, 122):
            tick(self.app, NOW + later * MINUTE)
        self.assertEqual([each.split("?")[0] for each in self.told()], ["still on Report"] * 2)

    def test_a_pause_counts_from_the_last_lock(self):
        self.rules('[rules.pause]\nwhen = "desk"\nover = 50\nagain = "50m"\nsay = "up"')
        locked, told = {}, []
        with mock.patch("sakura.machine._ask", side_effect=lambda ctx, *argv: "3" if "show-user" in argv else "yes" if locked.get("on") else "no"):
            for later in range(0, 200):
                locked["on"] = later == 90
                before = len(self.told())
                tick(self.app, NOW + later * MINUTE)
                told += [later] if len(self.told()) > before else []
            self.assertEqual(told, [51, 142, 192], "locked at 90, so the next is 51 minutes after 91")
            tick(self.app, NOW + 400 * MINUTE)
            tick(self.app, NOW + 401 * MINUTE)
        self.assertEqual(len(self.told()), 3, "it slept in between")

    def test_hours_that_are_kept_free(self):
        self.rules('[rules.friday]\nwhen = "protected"\nfrom = "13:00"\nuntil = "17:00"\ndays = ["fri"]')
        friday = (NOW + timedelta(days=6)).replace(hour=12)
        for name, start, hours in (("Before", friday, 1), ("Into", friday, 2), ("Long", friday.replace(hour=9), 10), ("Saturday", friday + timedelta(days=1, hours=2), 1), ("Later", friday + timedelta(days=21, hours=2), 1)):
            self.app.calendar.add_event(summary=name, start=start.isoformat(), end=(start + timedelta(hours=hours)).isoformat())
        for later in (0, 1):
            tick(self.app, NOW + later * MINUTE)
        self.assertEqual(sorted(each.split(" ")[0] for each in self.told()), ["Into", "Long"])


class ShowTests(RuleCase):
    def test_a_reminder_goes_through_sleep_and_tags_do_not(self):
        log = self.tmp / "log"
        fake = self.tmp / "bin"
        fake.mkdir()
        write_executable(fake / "notify-send", f'#!/bin/sh\nprintf "%s\\n" "$@" >> {log}\n')
        self.app.jobs.asleep = lambda: True
        with mock.patch.dict("os.environ", {**env_with_fake_bin(fake), "DISPLAY": ":9"}):
            self.app.jobs.submit_reminder("-u <b>tea</b>")
            self.app.jobs.worker(once=True)
            self.assertIn("-u &lt;b&gt;tea", log.read_text())
            log.write_text("")
            be_quiet(self.app.db, 10)
            self.app.jobs.submit_reminder("coffee")
            self.app.jobs.worker(once=True)
            self.assertEqual(log.read_text(), "")

    def test_what_rules_said_goes_with_the_records(self):
        self.app.records.add("bill", "Rent", due="2026-12-20")
        self.rules('[rules.bills]\nwhen = "due"')
        tick(self.app, NOW)
        self.assertTrue(self.told() and self.log())
        self.app.data.delete("records", apply=True)
        self.assertEqual((self.told(), self.log()), ([], []))


if __name__ == "__main__":
    unittest.main()
