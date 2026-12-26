import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from support import make_app

from sakura import onpages
from sakura.records import RecordError
from sakura.webpage import SiteRefused, WebError

NOW = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)
TODAY = date(2026, 12, 26)
LINK = "https://shop.example/x"


class PageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        (self.tmp / "home").mkdir()
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)
        self.asked = []
        self.says = ["hello"]

    def read(self, address):
        self.asked.append(address)
        if isinstance(self.says, Exception):
            raise self.says
        return SimpleNamespace(url=address, blocks=self.says)

    def look(self, item, *says):
        self.says = list(says)
        return onpages.look(self.app, item, NOW, self.read)["told"]

    def notes(self):
        return [each["body"] for each in self.app.db.conn.execute("SELECT body FROM notifications ORDER BY id").fetchall()]

    def test_numbers(self):
        cases = {"Price: Rs. 1,25,000.50 now": 125000.5, "Price 12": 12.0, "price\nNPR 99,999": 99999.0, "Price -3.5%": -3.5}
        for text, expected in cases.items():
            with self.subTest(text):
                self.assertEqual(onpages.what_it_says(text.split("\n"), {"find": "Price", "number": "yes"})[1], expected)
        for text in ("Cost 12", "Price on request", "Price" + " x" * 200 + " 12"):
            with self.subTest(text), self.assertRaises(RecordError):
                onpages.what_it_says([text], {"find": "price", "number": "yes"})

    def test_a_number_that_changes(self):
        item = onpages.add(self.app, "Laptop", LINK, find="price", number=True)
        self.assertEqual([self.look(item, f"Price {each}") for each in (100, 100, 90)], ["", "", "90, before 100 (-10.0%)"])
        self.assertEqual([each["value"] for each in self.app.records.log_of(item["id"])], [90, 100], "the newest first")

    def test_a_limit_is_told_once_for_each_crossing(self):
        item = onpages.add(self.app, "Laptop", LINK, find="price", below=90)
        told = [self.look(item, f"Price {each}") for each in (100, 95, 89, 80, 95, 85)]
        self.assertEqual(told, ["", "", "89, below 90", "", "", "85, below 90"])

    def test_text_that_changes(self):
        item = onpages.add(self.app, "News", LINK, find="release")
        self.assertEqual(self.look(item, "Release 1", "advert one"), "")
        self.assertEqual(self.look(item, "Release 1", "advert two"), "")
        self.assertEqual(self.look(item, "Release 2", "Release 1", "advert"), "new: Release 2")

    def test_the_worker(self):
        for name in ("A", "B", "C"):
            onpages.add(self.app, name, f"{LINK}{name}")
        self.assertEqual([onpages.look_when_due(self.app, NOW + timedelta(minutes=each), self.read) for each in range(3)], [2, 1, 0])
        self.says = ["other"]
        self.assertEqual(onpages.look_when_due(self.app, NOW + timedelta(hours=25), self.read), 2)
        self.assertEqual(self.notes(), ["new: other", "new: other"])
        for item in self.app.records.list("page"):
            self.app.records.delete(item["id"])
        onpages.look_when_due(self.app, NOW, self.read)
        self.assertEqual(self.app.db.conn.execute("SELECT COUNT(*) FROM session_state WHERE key LIKE 'focus.page.%'").fetchone()[0], 0)

    def test_a_refusal_is_final(self):
        item = onpages.add(self.app, "A", LINK)
        self.says = SiteRefused("shop.example refuses")
        onpages.look_when_due(self.app, NOW, self.read)
        for day in range(1, 5):
            onpages.look_when_due(self.app, NOW + timedelta(days=day), self.read)
        self.assertEqual((len(self.asked), len(self.notes())), (1, 1))
        onpages.again(self.app, item)
        self.says = WebError("no answer")
        for day in range(5, 15):
            onpages.look_when_due(self.app, NOW + timedelta(days=day), self.read)
        self.assertEqual((len(self.asked), len(self.notes())), (6, 2))

    def test_another_site_and_bad_addresses(self):
        item = onpages.add(self.app, "A", LINK)
        found = onpages.look(self.app, item, NOW, lambda address: SimpleNamespace(url="https://evil.example/", blocks=["x"]))
        self.assertIn("another site", found["problem"])
        for address, how in ((f"{LINK}?token=abc", {}), (LINK, {"above": 3.0}), (LINK, {"hours": 0})):
            with self.subTest(address, **how), self.assertRaises(RecordError):
                onpages.add(self.app, "B", address, **how)
        for address in ("ftp://x.example", "https://me:pw@x.example", "http://127.0.0.1/"):
            with self.subTest(address), self.assertRaises(WebError):
                onpages.add(self.app, "B", address)


class FileTests(unittest.TestCase):
    setUp = PageTests.setUp

    def test_csv(self):
        item = self.app.records.add("measure", "Weight", fields={"unit": "kg"})
        path = self.tmp / "w.csv"
        path.write_text("Date,Weight (kg),Note\n2026-12-01,70.5,a\n2026/12/02,70.1,\nnonsense,1,\n2027-01-01,60,\n2026-12-01,70.5,again\n")
        self.assertEqual(onpages.take_csv(self.app, item, path, TODAY)["new"], 2)
        self.assertEqual(self.app.records.log_of(item["id"]), [])
        onpages.take_csv(self.app, item, path, TODAY, yes=True)
        self.assertEqual(sorted((each["on_date"], each["value"]) for each in self.app.records.log_of(item["id"])), [("2026-12-01", 70.5), ("2026-12-02", 70.1)])
        self.assertEqual(onpages.take_csv(self.app, item, path, TODAY, yes=True)["new"], 0)
        with self.assertRaisesRegex(RecordError, "no column"):
            onpages.take_csv(self.app, item, path, TODAY, value="none")

    def test_dearer(self):
        item = self.app.records.add("subscription", "Music", due="2026-10-01")
        for day, value in (("2026-10-01", 500), ("2026-11-01", 600)):
            self.app.records.log(item["id"], value=value, on=day, today=TODAY)
        self.assertEqual([(each["title"], each["more"]) for each in onpages.dearer(self.app.records)], [("Music", 20.0)])


if __name__ == "__main__":
    unittest.main()
