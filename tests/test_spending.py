import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from support import make_app

from sakura.gateway import Gateway
from sakura.instant import answer_now
from sakura.spending import SpendingError, build_spending_summary, spending_lines

REPO = Path(__file__).resolve().parents[1]


class SpendingCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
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

    def add_expense(self, app, text):
        capture = app.captures.add(text, source="test")
        return app.captures.route(capture["id"])

    def seed(self, app):
        for text in (
            "expense: 450 NPR lunch on 2026-12-26",
            "expense: 300 NPR groceries on 2026-12-24",
            "expense: 500 NPR hotel on 2026-12-22",
            "expense: 20 USD book on 2026-12-21",
            "expense: 0.10 USD gum on 2026-12-21",
            "expense: 0.20 USD candy on 2026-12-21",
            "expense: 800 NPR rent on 2026-12-15",
            "expense: 5 USD coffee on 2026-12-14",
            "expense: 10 EUR film on 2026-12-16",
            "expense: 999 NPR old on 2026-12-12",
            "expense: 999 NPR future on 2026-12-27",
        ):
            result = self.add_expense(app, text)
            self.assertEqual(result["destination"], "expense")


class SpendingSummaryTests(SpendingCase):
    def test_summary_currencies_previous_window_today_largest_recent_and_validation(self):
        app = self.open_app()
        self.seed(app)
        output = build_spending_summary(app, end_date=date(2026, 12, 26), days=7)
        self.assertEqual(
            (output["as_of"], output["from_date"], output["to_date"], output["days"], output["currency"]),
            ("2026-12-26", "2026-12-20", "2026-12-26", 7, None),
        )
        self.assertEqual(
            output["previous_window"],
            {"from_date": "2026-12-13", "to_date": "2026-12-19"},
        )
        self.assertEqual(output["count"], 6)
        self.assertEqual([c["currency"] for c in output["currencies"]], ["EUR", "NPR", "USD"])
        by_code = {item["currency"]: item for item in output["currencies"]}
        npr = by_code["NPR"]
        self.assertEqual(
            (npr["total"], npr["count"], npr["average"], npr["today"], npr["delta"], npr["direction"]),
            ("1250.00", 3, "416.67", {"total": "450.00", "count": 1}, "450.00", "up"),
        )
        self.assertEqual(
            (npr["previous"]["from_date"], npr["previous"]["to_date"], npr["previous"]["total"], npr["previous"]["count"]),
            ("2026-12-13", "2026-12-19", "800.00", 1),
        )
        self.assertEqual(
            (npr["largest"]["id"], npr["largest"]["amount"], npr["largest"]["note"], npr["largest"]["spent_on"]),
            (3, "500.00", "hotel", "2026-12-22"),
        )
        usd = by_code["USD"]
        self.assertEqual(
            (usd["total"], usd["count"], usd["average"], usd["today"], usd["delta"], usd["direction"]),
            ("20.30", 3, "6.77", {"total": "0.00", "count": 0}, "15.30", "up"),
        )
        self.assertEqual((usd["previous"]["total"], usd["previous"]["count"]), ("5.00", 1))
        self.assertEqual(usd["largest"]["amount"], "20.00")
        eur = by_code["EUR"]
        self.assertEqual(
            (eur["total"], eur["count"], eur["average"], eur["delta"], eur["direction"], eur["largest"]),
            ("0.00", 0, None, "-10.00", "down", None),
        )
        self.assertEqual((eur["previous"]["total"], eur["previous"]["count"]), ("10.00", 1))
        self.assertEqual([e["id"] for e in output["recent"]], [1, 2, 3, 6, 5, 4])
        self.assertEqual(output["recent"][0]["note"], "lunch")
        self.assertEqual(output["recent"][0]["amount"], "450.00")

        filtered = build_spending_summary(app, end_date=date(2026, 12, 26), days=7, currency="npr")
        self.assertEqual(filtered["currency"], "NPR")
        self.assertEqual(filtered["count"], 3)
        self.assertEqual([c["currency"] for c in filtered["currencies"]], ["NPR"])
        self.assertEqual([e["id"] for e in filtered["recent"]], [1, 2, 3])
        lower = build_spending_summary(app, end_date=date(2026, 12, 26), days=7, currency="usd")
        self.assertEqual((lower["currency"], lower["count"]), ("USD", 3))
        only_prev = build_spending_summary(app, end_date=date(2026, 12, 26), days=7, currency="eur")
        self.assertEqual((only_prev["count"], only_prev["currencies"][0]["direction"]), (0, "down"))
        none = build_spending_summary(app, end_date=date(2026, 12, 26), days=7, currency="JPY")
        self.assertEqual((none["currency"], none["count"], none["currencies"], none["recent"]), ("JPY", 0, [], []))
        self.assertIn("No expenses recorded for JPY", "\n".join(spending_lines(none)))

        today = build_spending_summary(app, end_date=date(2026, 12, 26), days=1)
        self.assertEqual((today["from_date"], today["count"]), ("2026-12-26", 1))
        self.assertEqual(today["currencies"][0]["total"], "450.00")
        self.assertEqual(today["currencies"][0]["previous"]["total"], "0.00")

        lines = spending_lines(output)
        self.assertEqual(lines[0], "Spending — last 7 day(s) ending 2026-12-26")
        self.assertIn(
            "NPR: 1,250.00 across 3 expense(s) (average 416.67); today 450.00; "
            "previous 7 day(s): 800.00 (up 450.00)",
            lines,
        )
        self.assertIn("- largest: NPR 500.00 on 2026-12-22 — hotel", lines)
        self.assertIn(
            "USD: 20.30 across 3 expense(s) (average 6.77); today 0.00; "
            "previous 7 day(s): 5.00 (up 15.30)",
            lines,
        )
        self.assertIn(
            "EUR: 0.00 across 0 expense(s); today 0.00; previous 7 day(s): 10.00 (down 10.00)",
            lines,
        )
        self.assertIn("Recent:", lines)
        self.assertIn("- 2026-12-26 NPR 450.00 lunch [#1]", lines)

        for days in (0, 367, True, "7"):
            with self.subTest(days=days):
                with self.assertRaises(SpendingError):
                    build_spending_summary(app, end_date=date(2026, 12, 26), days=days)
        for code in ("US", "USDD", "12", "U1D", 1):
            with self.subTest(code=code):
                with self.assertRaises(SpendingError):
                    build_spending_summary(app, end_date=date(2026, 12, 26), days=7, currency=code)
        self.assertEqual(len(app.captures.export_expenses()), 11)

    def test_empty_and_verified_capability(self):
        app = self.open_app()
        output = build_spending_summary(app, end_date=date(2026, 12, 26), days=30)
        self.assertEqual(
            (output["count"], output["currencies"], output["recent"]),
            (0, [], []),
        )
        text = "\n".join(spending_lines(output))
        self.assertIn("Spending — last 30 day(s) ending 2026-12-26", text)
        self.assertIn("No expenses recorded in the 30 day(s) ending 2026-12-26.", text)
        self.assertIn('Add one with: sakura capture "expense: 450 NPR lunch"', text)

        cap = app.registry.get("spending.summary")
        self.assertTrue(cap.model_local_only)
        self.assertTrue(cap.on_shelf)
        self.assertEqual(cap.risk, frozenset({"read"}))
        preview = app.executor.execute("spending.summary", {}, dry_run=True)
        self.assertEqual(preview.status, "preview")
        self.assertFalse(preview.preview["mutates"])
        result = app.executor.execute(
            "spending.summary", {"on": "2026-12-26", "days": 7}, actor="user", source="cli"
        )
        self.assertEqual(result.status, "succeeded", result.error)
        self.assertTrue(result.verification["passed"])
        self.assertEqual(result.output["count"], 0)
        for args in (
            {"on": "2026-02-30"},
            {"days": 0},
            {"days": 367},
            {"days": True},
            {"currency": "US"},
            {"currency": "USDD"},
        ):
            with self.subTest(args=args):
                bad = app.executor.execute("spending.summary", args, actor="user", source="cli")
                self.assertNotEqual(bad.status, "succeeded")

        self.add_expense(app, "expense: 100 NPR lunch on 2026-12-26")
        verify = cap.verify_fn(
            app.executor.context(), {"on": "2026-12-26", "days": 7}, result.output
        )
        self.assertFalse(verify.passed)
        self.assertIn("changed", verify.message)

    def test_instant_cli_gateway(self):
        app = self.open_app()
        self.add_expense(app, "expense: 450 NPR lunch on 2026-12-26")
        self.add_expense(app, "expense: 300 NPR groceries on 2026-12-24")
        self.add_expense(app, "expense: 800 NPR rent on 2026-12-15")
        today = date(2026, 12, 26)
        cap = app.registry.get("spending.summary")
        with mock.patch("sakura.spending.city_today", return_value=today):
            for question, args in cap.examples:
                with self.subTest(question=question):
                    answer = answer_now(app, question)
                    self.assertIsNotNone(answer)
                    self.assertEqual(answer.capability_id, "spending.summary")
                    expected_days = args.get("days", 30)
                    self.assertEqual(answer.args.get("days", 30), expected_days)
                    self.assertIn("Spending — last ", answer.answer)
                    self.assertIn("NPR:", answer.answer)
                    self.assertTrue(answer.result.verification["passed"])

        res = self.run_cli("spending", "--on", "2026-12-26", "--days", "7", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        result = json.loads(res.stdout)
        self.assertEqual(result["status"], "succeeded")
        self.assertTrue(result["verification"]["passed"])
        self.assertEqual(result["output"]["count"], 2)
        self.assertEqual(result["output"]["currencies"][0]["total"], "750.00")
        self.assertEqual(result["output"]["currencies"][0]["previous"]["total"], "800.00")
        self.assertEqual(result["output"]["currencies"][0]["direction"], "down")
        res = self.run_cli("spending", "--on", "2026-12-26", "--days", "7", "--currency", "npr", "--details")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("provenance: user -> CLI capability (spending.summary)", res.stdout)
        self.assertIn("Spending — last 7 day(s) ending 2026-12-26 (NPR)", res.stdout)
        self.assertIn("NPR: 750.00 across 2 expense(s)", res.stdout)
        self.assertIn("verification: passed", res.stdout)
        for args in (
            ("spending", "--on", "2026-02-30"),
            ("spending", "--days", "0"),
            ("spending", "--days", "367"),
            ("spending", "--currency", "US"),
        ):
            with self.subTest(args=args):
                bad = self.run_cli(*args)
                self.assertEqual(bad.returncode, 1)
                self.assertIn("error:", bad.stdout + bad.stderr)

        said: list[str] = []
        gateway = Gateway(app, output_fn=said.append, interactive=False)
        with mock.patch("sakura.spending.city_today", return_value=today):
            self.assertTrue(gateway.handle_line("spending"))
            text = "\n".join(said)
            self.assertIn("Spending — last 30 day(s) ending 2026-12-26", text)
            self.assertIn("verification: passed", text)
            said.clear()
            self.assertTrue(gateway.handle_line("spending today"))
            text = "\n".join(said)
            self.assertIn("last 1 day(s) ending 2026-12-26", text)
            self.assertIn("NPR: 450.00 across 1 expense(s)", text)
            said.clear()
            self.assertTrue(gateway.handle_line("spending week"))
            text = "\n".join(said)
            self.assertIn("last 7 day(s) ending 2026-12-26", text)
            self.assertIn("down 50.00", text)
            said.clear()
            self.assertTrue(gateway.handle_line("spending month"))
            self.assertIn("last 30 day(s) ending 2026-12-26", "\n".join(said))
            said.clear()
            self.assertTrue(gateway.handle_line("spending 7"))
            self.assertIn("last 7 day(s)", "\n".join(said))
            said.clear()
            self.assertTrue(gateway.handle_line("spending nonsense"))
            self.assertIn("usage: spending", "\n".join(said))


if __name__ == "__main__":
    unittest.main()
