import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from support import make_app

from sakura.contacts import city_today
from sakura.gateway import Gateway
from sakura.instant import answer_now
from sakura.nepal import (
    BS_MAX_YEAR,
    BS_MIN_YEAR,
    BS_MONTH_DAYS,
    BS_MONTHS_EN,
    BS_MONTHS_NE,
    FESTIVAL_KINDS,
    FESTIVALS,
    NepalError,
    ad_to_bs,
    bs_iso,
    bs_month_length,
    bs_new_year,
    bs_to_ad,
    build_calendar_payload,
    calendar_coverage,
    date_payload,
    find_next_event,
    format_ad_long,
    format_bs,
    parse_ad,
    parse_bs,
    plan_festival_reminder,
    to_devanagari,
    today_events,
    upcoming_events,
    weekday_name,
)

REPO = Path(__file__).resolve().parents[1]


class NepalConversionTests(unittest.TestCase):
    def test_table_anchors_integrity_and_known_dates(self):
        self.assertEqual(sorted(BS_MONTH_DAYS), list(range(BS_MIN_YEAR, BS_MAX_YEAR + 1)))
        for year in range(BS_MIN_YEAR, BS_MAX_YEAR + 1):
            lengths = BS_MONTH_DAYS[year]
            self.assertEqual(len(lengths), 12)
            self.assertTrue(all(29 <= length <= 32 for length in lengths), year)
            self.assertEqual(
                sum(lengths),
                (bs_new_year(year + 1) - bs_new_year(year)).days,
                f"BS year {year} length does not match its new-year anchors",
            )
        self.assertEqual(bs_new_year(2081), date(2024, 4, 13))  # leap-year anchor
        self.assertEqual(bs_new_year(2082), date(2025, 4, 14))
        self.assertEqual(bs_new_year(2083), date(2026, 4, 14))
        self.assertEqual(bs_new_year(2084), date(2027, 4, 14))
        self.assertEqual(bs_new_year(2085), date(2028, 4, 13))  # leap-year anchor
        self.assertEqual(bs_new_year(2000), date(1943, 4, 14))
        known = {
            (2026, 4, 14): (2083, 1, 1),
            (2026, 10, 21): (2083, 7, 4),
            (2026, 11, 8): (2083, 7, 22),
            (2026, 11, 15): (2083, 7, 29),
            (2026, 12, 26): (2083, 9, 11),
            (2027, 1, 15): (2083, 10, 1),
            (2027, 3, 21): (2083, 12, 7),
            (2027, 4, 14): (2084, 1, 1),
        }
        for (year, month, day), expected in known.items():
            parts = ad_to_bs(date(year, month, day))
            self.assertEqual((parts["year"], parts["month"], parts["day"]), expected)
            self.assertEqual(bs_to_ad(*expected), date(year, month, day))
        # Full round-trip over every day in the supported range.
        total = 0
        for year in range(BS_MIN_YEAR, BS_MAX_YEAR + 1):
            for month in range(1, 13):
                length = bs_month_length(year, month)
                for day in (1, length):
                    ad = bs_to_ad(year, month, day)
                    parts = ad_to_bs(ad)
                    self.assertEqual((parts["year"], parts["month"], parts["day"]), (year, month, day))
                for day in range(1, length + 1):
                    ad = bs_to_ad(year, month, day)
                    parts = ad_to_bs(ad)
                    self.assertEqual((parts["year"], parts["month"], parts["day"]), (year, month, day))
                    total += 1
        self.assertEqual(total, (bs_new_year(BS_MAX_YEAR + 1) - bs_new_year(BS_MIN_YEAR)).days)
        # Out of range and invalid inputs fail clearly.
        for bad_date in (date(1943, 4, 13), date(2034, 4, 14)):
            with self.assertRaises(NepalError):
                ad_to_bs(bad_date)
        for raw in ("2083-13-01", "2083-00-10", "2083-01-00", "2083-01-32", "1999-01-01", "2091-01-01", "bad"):
            with self.subTest(raw=raw):
                with self.assertRaises(NepalError):
                    parse_bs(raw)
        for bad in ("2026-02-30", "2026-13-01", "26-12-2026", "today"):
            with self.subTest(bad=bad):
                with self.assertRaises(NepalError):
                    parse_ad(bad)
        with self.assertRaises(NepalError):
            bs_to_ad(2083, 1, 32)
        with self.assertRaises(NepalError):
            bs_to_ad(1999, 1, 1)
        self.assertEqual(parse_bs("2083/9/11"), (2083, 9, 11))
        self.assertEqual(parse_bs("2083-09-11"), (2083, 9, 11))

    def test_formatting_nepali_digits_and_payload_provisional(self):
        self.assertEqual(len(BS_MONTHS_EN), 12)
        self.assertEqual(len(BS_MONTHS_NE), 12)
        self.assertEqual(format_bs(date(2026, 12, 26)), "11 Poush 2083")
        self.assertEqual(format_bs(date(2026, 12, 26), "ne"), "११ पुष २०८३")
        self.assertEqual(format_bs("2026-10-21"), "4 Kartik 2083")
        self.assertEqual(format_ad_long(date(2026, 12, 26)), "26 December 2026")
        self.assertEqual(to_devanagari("2083-09-11"), "२०८३-०९-११")
        self.assertEqual(weekday_name(date(2026, 12, 26)), "Saturday")
        self.assertEqual(weekday_name(date(2026, 12, 26), "ne"), "शनिबार")
        payload = date_payload(date(2026, 12, 26), input_kind="ad")
        self.assertEqual(payload["ad"], "2026-12-26")
        self.assertEqual(payload["bs"], "2083-09-11")
        self.assertEqual(payload["bs_formatted"], "11 Poush 2083")
        self.assertEqual(payload["bs_nepali"], "११ पुष २०८३")
        self.assertEqual(payload["bs_month_name"], "Poush")
        self.assertEqual(payload["bs_month_name_np"], "पुष")
        self.assertEqual((payload["bs_year"], payload["bs_month"], payload["bs_day"]), (2083, 9, 11))
        self.assertFalse(payload["bs_provisional"])
        self.assertEqual(payload["input"], "ad")
        future = date_payload(date(2027, 4, 14), input_kind="bs")
        self.assertEqual(future["bs"], "2084-01-01")
        self.assertTrue(future["bs_provisional"])  # BS 2084+ projection
        self.assertEqual(bs_iso(2083, 9, 11), "2083-09-11")


class NepalCalendarTests(unittest.TestCase):
    def test_dataset_sorted_valid_and_known_dates(self):
        self.assertGreater(len(FESTIVALS), 50)
        dates = [item.date for item in FESTIVALS]
        self.assertEqual(dates, sorted(dates))
        self.assertTrue(all(item.kind in FESTIVAL_KINDS for item in FESTIVALS))
        self.assertTrue(all(0 <= item.lead_days <= 365 for item in FESTIVALS))
        self.assertTrue(all(item.aliases for item in FESTIVALS))
        pairs = [(item.date, item.id) for item in FESTIVALS]
        self.assertEqual(len(pairs), len(set(pairs)))
        by_key = {(item.id, item.date.isoformat()): item for item in FESTIVALS}
        dashain = by_key[("dashain", "2026-10-21")]
        self.assertEqual(dashain.name, "Vijaya Dashami (Dashain)")
        self.assertEqual(date_payload(dashain.date)["bs"], "2083-07-04")
        self.assertFalse(dashain.provisional)
        self.assertEqual(dashain.lead_days, 14)
        self.assertIn("dashain", dashain.aliases)
        self.assertEqual(by_key[("chhath", "2026-11-15")].lead_days, 7)
        self.assertEqual(by_key[("holi", "2027-03-21")].provisional, False)
        self.assertEqual(by_key[("terai_holi", "2027-03-22")].scope, "Terai")
        # BS 2083 events are confirmed; BS 2084 lunar events are provisional; New Year 2084 is fixed.
        for item in FESTIVALS:
            bs_year = date_payload(item.date)["bs_year"]
            if bs_year == 2083:
                self.assertFalse(item.provisional, item)
            elif item.date > date(2027, 4, 14):
                self.assertTrue(item.provisional, item)
        self.assertFalse(by_key[("nepali_new_year", "2027-04-14")].provisional)
        self.assertTrue(by_key[("dashain", "2027-10-10")].provisional)
        coverage = calendar_coverage()
        self.assertEqual(coverage["bs_years"], [2083, 2084])
        self.assertEqual(coverage["official_through_bs"], 2083)
        self.assertEqual(coverage["provisional_bs_years"], [2084])
        self.assertEqual(coverage["from"], "2026-04-14")
        self.assertEqual(coverage["to"], "2028-03-10")
        self.assertIn("Ministry of Home Affairs", coverage["sources"]["2083"])
        self.assertIn("AajaPatro", coverage["sources"]["2084"])

    def test_upcoming_queries_today_and_lead_windows(self):
        today = date(2026, 12, 26)
        self.assertEqual(today_events(today), [])
        self.assertEqual([item.name for item in today_events(date(2026, 12, 25))], ["Christmas Day"])
        upcoming = upcoming_events(today, within_days=30)
        self.assertEqual(
            [(item.date.isoformat(), item.name) for item in upcoming],
            [
                ("2026-12-30", "Tamu Lhosar"),
                ("2027-01-11", "Prithvi Jayanti / National Unity Day"),
                ("2027-01-15", "Maghe Sankranti / Maghi"),
            ],
        )
        self.assertEqual(len(upcoming_events(today)), 12)  # default 90-day window
        self.assertEqual(upcoming_events(today, within_days=0), [])
        self.assertEqual([item.name for item in upcoming_events(date(2026, 12, 25), within_days=0)], ["Christmas Day"])
        # Exact id/alias lookup returns the main festival only.
        dashain = upcoming_events(today, query="dashain")
        self.assertEqual([(item.date.isoformat(), item.id) for item in dashain], [("2027-10-10", "dashain")])
        tihar = upcoming_events(today, query="tihar")
        self.assertEqual([(item.date.isoformat(), item.id) for item in tihar], [("2027-10-29", "tihar")])
        holi = upcoming_events(today, query="holi")
        self.assertEqual([(item.date.isoformat(), item.provisional) for item in holi],
                         [("2027-03-21", False), ("2028-03-10", True)])
        losar = upcoming_events(today, query="losar")
        self.assertEqual([item.name for item in losar], ["Tamu Lhosar", "Sonam Lhosar", "Gyalpo Lhosar"])
        self.assertEqual(upcoming_events(today, query="nothing-like-this"), [])
        self.assertEqual(upcoming_events(today, kind="holiday", within_days=30)[0].name, "Prithvi Jayanti / National Unity Day")
        # Lead-up windows and alert dates.
        holi_2027 = [item for item in FESTIVALS if item.id == "holi" and item.date.year == 2027][0]
        before = build_calendar_payload(date(2027, 3, 18), query="holi")
        event = before["events"][0]
        self.assertEqual((event["days_until"], event["alert_on"], event["in_lead_window"]), (3, "2027-03-14", True))
        early = build_calendar_payload(date(2027, 3, 13), query="holi")["events"][0]
        self.assertEqual((early["days_until"], early["in_lead_window"]), (8, False))
        on_day = build_calendar_payload(date(2027, 3, 21), query="holi")
        self.assertTrue(on_day["today"][0]["is_today"])
        self.assertTrue(on_day["events"][0]["is_today"])
        self.assertEqual(holi_2027.lead_days, 7)
        # today_only payload reports today without upcoming events.
        christmas = build_calendar_payload(date(2026, 12, 25), today_only=True)
        self.assertEqual((christmas["count"], christmas["today_only"]), (0, True))
        self.assertEqual([item["name"] for item in christmas["today"]], ["Christmas Day"])
        nothing = build_calendar_payload(date(2026, 12, 26), today_only=True)
        self.assertEqual(nothing["today"], [])
        # Errors.
        for kwargs in (
            {"within_days": -1},
            {"within_days": 1001},
            {"within_days": True},
            {"kind": "spaceship"},
            {"query": "   "},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(NepalError):
                    build_calendar_payload(today, **kwargs)
        self.assertEqual(find_next_event("dashain", today).date, date(2027, 10, 10))
        with self.assertRaises(NepalError):
            find_next_event("nothing", today)
        with self.assertRaises(NepalError):
            find_next_event("   ", today)
        with self.assertRaises(NepalError):
            find_next_event("dashain", date(2029, 1, 1))

    def test_plan_lead_up_reminder_messages_and_errors(self):
        now = datetime(2026, 12, 26, 6, 0, tzinfo=timezone.utc)
        plan = plan_festival_reminder(
            "dashain", today=date(2026, 12, 26), now=now, tz=timezone.utc
        )
        self.assertEqual(plan["event"]["id"], "dashain")
        self.assertEqual(plan["event"]["date"], "2027-10-10")
        self.assertTrue(plan["event"]["provisional"])
        self.assertEqual(plan["days_before"], 14)
        self.assertEqual(plan["reminder_date"], "2027-09-26")
        self.assertEqual(plan["due_local"], "2027-09-26T09:00:00+00:00")
        self.assertEqual(plan["due_at"], "2027-09-26T09:00:00+00:00")
        self.assertIn("Vijaya Dashami (Dashain) is in 14 day(s)", plan["message"])
        self.assertIn("Sunday, 10 October 2027", plan["message"])
        self.assertIn("24 Ashwin 2084 BS", plan["message"])
        self.assertIn("provisional date", plan["message"])
        custom = plan_festival_reminder(
            "holi", days_before=7, time_text="08:30", today=date(2027, 3, 1),
            now=datetime(2027, 3, 1, 6, 0, tzinfo=timezone.utc), tz=timezone.utc,
        )
        self.assertEqual(custom["event"]["date"], "2027-03-21")
        self.assertFalse(custom["event"]["provisional"])
        self.assertEqual(custom["due_at"], "2027-03-14T08:30:00+00:00")
        self.assertIn("Fagu Purnima / Holi (Hills) is in 7 day(s)", custom["message"])
        self.assertNotIn("provisional date", custom["message"])
        day_of = plan_festival_reminder(
            "holi", days_before=0, time_text="23:00", today=date(2027, 3, 20),
            now=datetime(2027, 3, 20, 6, 0, tzinfo=timezone.utc), tz=timezone.utc,
        )
        self.assertEqual(day_of["due_at"], "2027-03-21T23:00:00+00:00")
        self.assertIn("is today", day_of["message"])
        # Past lead time, bad time, bad days_before and unknown festival.
        with self.assertRaises(NepalError) as ctx:
            plan_festival_reminder(
                "dashain", days_before=0, time_text="09:00", today=date(2026, 10, 21),
                now=datetime(2026, 10, 21, 12, 0, tzinfo=timezone.utc), tz=timezone.utc,
            )
        self.assertIn("already past", str(ctx.exception))
        for kwargs in (
            {"days_before": -1},
            {"days_before": 366},
            {"days_before": True},
            {"time_text": "9am"},
            {"time_text": "24:00"},
            {"time_text": "12:60"},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(NepalError):
                    plan_festival_reminder("holi", today=date(2026, 12, 26), now=now, tz=timezone.utc, **kwargs)


class NepalCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.sakura_home = self.tmp / "sakura-home"
        self.env = dict(os.environ)
        for key in list(self.env):
            if key.startswith(("SAKURA_", "ATUIN_", "BLE_")):
                self.env.pop(key, None)
        self.env["PYTHONPATH"] = str(REPO / "src")
        self.env["HOME"] = str(self.home)
        self.env["SAKURA_HOME"] = str(self.sakura_home)
        self.env["SAKURA_CONFIG"] = str(self.sakura_home / "config.toml")
        self.env["TZ"] = "UTC"
        self.addCleanup(self._tmp.cleanup)

    def open_app(self):
        app = make_app(self.tmp)
        self.addCleanup(app.close)
        return app

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "sakura", *args],
            env=self.env,
            cwd=str(self.tmp),
            text=True,
            capture_output=True,
            timeout=30,
        )


class NepalCapabilityAndCliTests(NepalCase):
    def test_instant_answers_verified_capabilities_and_previews(self):
        app = self.open_app()
        with mock.patch("sakura.nepal.city_today", return_value=date(2026, 12, 26)):
            today_ans = answer_now(app, "what is today's nepali date")
            self.assertIsNotNone(today_ans)
            self.assertEqual(today_ans.capability_id, "nepal.date")
            self.assertIn("11 Poush 2083", today_ans.answer)
            self.assertIn("११ पुष २०८३", today_ans.answer)
            self.assertTrue(today_ans.result.verification["passed"])
            ad_ans = answer_now(app, "what is 2083-09-11 in english date")
            self.assertIsNotNone(ad_ans)
            self.assertEqual(ad_ans.capability_id, "nepal.date")
            self.assertIn("26 December 2026", ad_ans.answer)
            self.assertTrue(ad_ans.result.verification["passed"])
            dashain = answer_now(app, "when is dashain")
            self.assertIsNotNone(dashain)
            self.assertEqual(dashain.capability_id, "nepal.calendar")
            self.assertIn("Dashain (Vijaya Dashami)", dashain.answer)
            self.assertIn("10 October 2027", dashain.answer)
            self.assertIn("not final yet", dashain.answer)
            self.assertTrue(dashain.result.verification["passed"])
            holi = answer_now(app, "when is holi")
            self.assertIsNotNone(holi)
            self.assertIn("Holi in the hills is in 85 days", holi.answer)
            self.assertIn("21 March 2027", holi.answer)
            upcoming = answer_now(app, "what festivals are coming up")
            self.assertIsNotNone(upcoming)
            self.assertEqual(upcoming.capability_id, "nepal.calendar")
            self.assertIn("Tamu Lhosar", upcoming.answer)
            self.assertIn("Maghe Sankranti", upcoming.answer)
            self.assertTrue(upcoming.result.verification["passed"])
            no_holiday = answer_now(app, "is today a holiday in nepal")
            self.assertIsNotNone(no_holiday)
            self.assertTrue(no_holiday.answer.startswith("No —"))
            self.assertIn("26 December 2026", no_holiday.answer)
        with mock.patch("sakura.nepal.city_today", return_value=date(2026, 12, 25)):
            yes_holiday = answer_now(app, "is today a holiday in nepal")
            self.assertIsNotNone(yes_holiday)
            self.assertTrue(yes_holiday.answer.startswith("Yes —"))
            self.assertIn("Christmas Day", yes_holiday.answer)
        # Capabilities are read-only, local-only, on the shelf and verifiable.
        for cap_id in ("nepal.date", "nepal.calendar"):
            cap = app.registry.get(cap_id)
            self.assertTrue(cap.model_local_only)
            self.assertTrue(cap.on_shelf)
            preview = app.executor.execute(cap_id, {}, dry_run=True)
            self.assertEqual(preview.status, "preview")
            self.assertFalse(preview.preview["mutates"])
        result = app.executor.execute("nepal.date", {"date": "2026-12-26"}, actor="user", source="cli")
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertTrue(result.verification["passed"])
        self.assertEqual(result.output["bs"], "2083-09-11")
        bs_result = app.executor.execute("nepal.date", {"bs_date": "2083-09-11"}, actor="user", source="cli")
        self.assertEqual(bs_result.status, "succeeded", bs_result.error)
        self.assertEqual(bs_result.output["ad"], "2026-12-26")
        self.assertEqual(bs_result.output["input"], "bs")
        with mock.patch("sakura.nepal.city_today", return_value=date(2026, 12, 26)):
            cal_result = app.executor.execute(
                "nepal.calendar", {"within_days": 30}, actor="model", source="model"
            )
            self.assertEqual(cal_result.status, "succeeded", cal_result.error)
            self.assertTrue(cal_result.verification["passed"])
            self.assertEqual(cal_result.output["count"], 3)
            today_result = app.executor.execute(
                "nepal.calendar", {"today_only": True}, actor="model", source="model"
            )
            self.assertEqual(today_result.status, "succeeded", today_result.error)
            self.assertTrue(today_result.verification["passed"])
            self.assertEqual(today_result.output["today"], [])
        for args in (
            {"date": "2026-02-30"},
            {"date": "2026-12-26", "bs_date": "2083-09-11"},
            {"date": "1940-01-01"},
        ):
            with self.subTest(args=args):
                bad = app.executor.execute("nepal.date", args, actor="user", source="cli")
                self.assertNotEqual(bad.status, "succeeded")
        for args in ({"within_days": 1001}, {"query": "   "}):
            with self.subTest(args=args):
                bad = app.executor.execute("nepal.calendar", args, actor="user", source="cli")
                self.assertNotEqual(bad.status, "succeeded")

    def test_gateway_read_only_nepal_commands(self):
        app = self.open_app()
        said: list[str] = []
        gateway = Gateway(app, output_fn=said.append, interactive=False)
        try:
            self.assertTrue(gateway.handle_line("nepal date 2026-12-26"))
            text = "\n".join(said)
            self.assertIn("provenance: local Bikram Sambat date conversion", text)
            self.assertIn("2026-12-26 (Saturday) = 2083-09-11 BS = 11 Poush 2083", text)
            said.clear()
            self.assertTrue(gateway.handle_line("nepal date --bs 2083-09-11"))
            self.assertIn("= 2083-09-11 BS =", "\n".join(said))
            said.clear()
            self.assertTrue(gateway.handle_line("nepal festival dashain"))
            text = "\n".join(said)
            self.assertIn('Upcoming matching "dashain"', text)
            self.assertIn("verification: passed", text)
            said.clear()
            self.assertTrue(gateway.handle_line("nepal today"))
            today_text = "\n".join(said)
            self.assertTrue(
                "Today in the Nepal calendar" in today_text
                or "Today: no listed Nepal festival or public holiday." in today_text
            )
            said.clear()
            self.assertTrue(gateway.handle_line("nepal calendar 30"))
            text = "\n".join(said)
            self.assertIn("Upcoming in the next 30 day(s)", text)
            self.assertIn("verification: passed", text)
        finally:
            app.close()

    def test_cli_date_calendar_and_remind(self):
        res = self.run_cli("nepal", "date", "2026-12-26", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        payload = json.loads(res.stdout)
        self.assertEqual(
            (payload["ad"], payload["bs"], payload["bs_formatted"], payload["bs_nepali"]),
            ("2026-12-26", "2083-09-11", "11 Poush 2083", "११ पुष २०८३"),
        )
        self.assertEqual(payload["input"], "ad")
        self.assertFalse(payload["bs_provisional"])
        res = self.run_cli("nepal", "date", "2083-09-11", "--bs", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        payload = json.loads(res.stdout)
        self.assertEqual((payload["ad"], payload["bs"], payload["input"]), ("2026-12-26", "2083-09-11", "bs"))
        res = self.run_cli("nepal", "date", "2027-04-14", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(json.loads(res.stdout)["bs_provisional"])
        res = self.run_cli("nepal", "date", "2026-12-26")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("2026-12-26 (Saturday) = 2083-09-11 BS = 11 Poush 2083", res.stdout)
        res = self.run_cli("nepal", "date", "2026-12-26", "--locale", "ne")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("११ पुष २०८३ (शनिबार)", res.stdout)
        for args in (
            ("nepal", "date", "2026-02-30"),
            ("nepal", "date", "2083-13-01", "--bs"),
            ("nepal", "date", "today", "--bs"),
        ):
            with self.subTest(args=args):
                bad = self.run_cli(*args)
                self.assertEqual(bad.returncode, 1)
                self.assertIn("error:", bad.stderr)

        res = self.run_cli("nepal", "calendar", "--query", "dashain", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        result = json.loads(res.stdout)
        self.assertEqual(result["status"], "succeeded")
        self.assertTrue(result["verification"]["passed"])
        self.assertEqual(result["output"]["query"], "dashain")
        self.assertEqual(result["output"]["coverage"]["bs_years"], [2083, 2084])
        expected = upcoming_events(city_today(), query="dashain")
        if expected:
            self.assertEqual(result["output"]["events"][0]["date"], expected[0].date.isoformat())
        res = self.run_cli("nepal", "calendar", "--today-only", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        today_result = json.loads(res.stdout)
        self.assertTrue(today_result["verification"]["passed"])
        self.assertTrue(today_result["output"]["today_only"])
        res = self.run_cli("nepal", "calendar", "--within-days", "30", "--details")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("provenance: user -> CLI capability (nepal.calendar)", res.stdout)
        self.assertIn("verification: passed", res.stdout)
        bad = self.run_cli("nepal", "calendar", "--within-days", "1001")
        self.assertEqual(bad.returncode, 1)

        # Lead-up reminder scheduling creates a real queued jobs reminder.
        event = find_next_event("dashain", city_today())
        res = self.run_cli("nepal", "remind", "dashain", "--days-before", "30", "--time", "09:00", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        scheduled = json.loads(res.stdout)
        job = scheduled["job"]
        self.assertEqual(job["kind"], "reminder")
        self.assertEqual(job["state"], "scheduled")
        self.assertEqual(scheduled["event"]["date"], event.date.isoformat())
        self.assertEqual(scheduled["days_before"], 30)
        expected_due = f"{(event.date - timedelta(days=30)).isoformat()}T09:00:00+00:00"
        self.assertEqual(job["due_at"], expected_due)
        self.assertIn("Vijaya Dashami (Dashain) is in 30 day(s)", job["payload"]["message"])
        app = self.open_app()
        stored = app.jobs.get(job["id"])
        self.assertEqual(stored["payload"]["message"], job["payload"]["message"])
        self.assertEqual(stored["due_at"], expected_due)
        res = self.run_cli("nepal", "remind", "dashain", "--days-before", "365")
        self.assertEqual(res.returncode, 1)
        self.assertIn("already past", res.stderr)
        for args in (
            ("nepal", "remind", "not-a-festival"),
            ("nepal", "remind", "dashain", "--time", "9am"),
            ("nepal", "remind", "dashain", "--days-before", "999"),
        ):
            with self.subTest(args=args):
                bad = self.run_cli(*args)
                self.assertEqual(bad.returncode, 1)
                self.assertIn("error:", bad.stderr)


if __name__ == "__main__":
    unittest.main()
