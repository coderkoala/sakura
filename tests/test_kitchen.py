"""Recipes for more people, by what is there, and with care for the guests."""

import io
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, timedelta
from fractions import Fraction
from types import SimpleNamespace
from unittest import mock

from library_case import LibraryCase
from sakura import kitchen as k, kitchen_cli
from sakura.contacts import city_today
from sakura.records import RecordError


class KitchenTests(LibraryCase):
    def setUp(self):
        super().setUp()
        self.store = self.app.records
        self.dal = self.store.add("recipe", "Dal", fields={"ingredients": ["200 g lentils", "1 onion, chopped", "salt to taste", "2 tbsp ghee"], "steps": ["Wash the lentils.", "Boil for 20 to 25 minutes."], "serves": 4, "minutes": 40})
        self.store.add("recipe", "Peanut noodles", fields={"ingredients": ["300 g noodles", "1/2 cup peanut butter", "2 eggs"], "minutes": 15})

    def test_amounts(self):
        for line, factor, wanted in (("200 g lentils", 1.5, "300 g lentils"), ("1 onion, chopped", 1.5, "1 1/2 onion, chopped"), ("1/2 cup milk", 3, "1 1/2 cup milk"), ("½ cup milk", 2, "1 cup milk"), ("1½ cups rice", 2, "3 cups rice"),
                                     ("2-3 eggs", 2, "4-6 eggs"), ("salt to taste", 9, "salt to taste"), ("1.5 kg potatoes", 0.5, "0.8 kg potatoes"), ("3 cloves garlic", Fraction(1, 3), "1 cloves garlic"), ("2% milk", 2, "2% milk"), ("1/0 cup", 2, "1/0 cup"),
                                     ("1 pinch saffron", Fraction(1, 50), "1/8 pinch saffron"), ("100g flour", 2, "200g flour")):
            self.assertEqual(k.scaled(line, Fraction(factor)), wanted, line)

    def test_for_more_people(self):
        table = k.for_table(self.app, "dal", 6, [])
        self.assertEqual((table["serves"], table["ingredients"][0], table["ingredients"][3]), (6, "300 g lentils", "3 tbsp ghee"))
        unknown = k.for_table(self.app, "noodles", 6, [])
        self.assertEqual(unknown["ingredients"][0], "300 g noodles")
        self.assertIn("as written", "\n".join(k.table_lines(unknown)))
        with self.assertRaises(RecordError):
            k.for_table(self.app, "pizza", None, [])

    def test_what_a_guest_cannot_eat(self):
        self.store.add("gift", "Asha food", fields={"who": "Asha Rai", "note": "likes blue. Allergic to nuts"})
        self.app.memory.add("user", "Mira is vegetarian; Ravi eats all")
        self.store.add("gift", "Bikash food", fields={"who": "Bikash", "note": "vegan"})
        asha, bikash, mira = k.for_table(self.app, "noodles", None, ["asha", "Bikash", "Mira"])["guests"]
        self.assertEqual((asha["notes"], asha["in_it"]), (["Allergic to nuts"], ["1/2 cup peanut butter"]))
        self.assertIn("2 eggs", bikash["in_it"])
        self.assertEqual((mira["notes"], mira["in_it"]), (["Mira is vegetarian"], []))
        self.app.memory.add("user", "I am allergic to eggs")
        self.assertEqual(k.for_table(self.app, "noodles", None, ["me"])["guests"][0]["in_it"], ["2 eggs"])
        said = "\n".join(k.table_lines(k.for_table(self.app, "dal", None, ["asha", "Ravi"])))
        self.assertIn("look yourself", said)
        self.assertIn("no note on what Ravi cannot eat. Ask.", said)

    def test_what_to_cook(self):
        self.assertEqual([each["title"] for each in k.ideas(self.store, ["eggs", "noodles"], None, city_today())["ideas"]], ["Peanut noodles"])
        self.assertEqual(k.ideas(self.store, ["eggs", "noodle"], None, city_today())["ideas"][0]["missing"], ["1/2 cup peanut butter"])
        self.assertEqual([each["title"] for each in k.ideas(self.store, [], 20, city_today())["ideas"]], ["Peanut noodles"])
        self.store.log(self.dal["id"], on=(city_today() - timedelta(days=9)).isoformat())
        ordered = k.ideas(self.store, [], None, city_today())["ideas"]
        self.assertEqual([(each["title"], each["days_ago"]) for each in ordered], [("Peanut noodles", None), ("Dal", 9)])

    def test_step_by_step(self):
        self.assertEqual([kitchen_cli.seconds_of(each) for each in ("Boil for 8 to 10 minutes", "1 hour", "30 seconds", "Stir", "Heat to 180 degrees")], [480, 3600, 30, 0, 0])
        args = SimpleNamespace(name=["dal"], people=6, guest=[], have="", minutes=None, go=True, json=False)
        with mock.patch("builtins.input", side_effect=["", "", "t", "", "y"]), mock.patch.object(kitchen_cli, "_wait") as timer, redirect_stdout(io.StringIO()) as out, redirect_stderr(out):
            self.assertEqual(kitchen_cli._cmd_cook(self.app, args), 0)
        timer.assert_called_once_with(1200)
        self.assertIn("300 g lentils", out.getvalue())
        self.assertEqual(self.store.log_of(self.dal["id"])[0]["on_date"], date.today().isoformat())

    def test_the_tools(self):
        done = self.app.executor.execute("records.recipe", {"name": "Dal", "people": 2})
        self.assertEqual((done.status, done.output["ingredients"][0]), ("succeeded", "100 g lentils"))
        self.assertEqual(self.app.executor.execute("records.cook", {"minutes": 60}).status, "succeeded")

    def test_when_it_is_offered(self):
        shelf = self.app.planner.shelf
        for said, wanted in (("What shall we have for dinner tonight", True), ("How do I make my dal for six", True), ("The 450 for lunch is wrong, take it out", False)):
            self.assertEqual("- records.cook " in shelf.offer(said, roomy=True) or "- records.recipe " in shelf.offer(said, roomy=True), wanted, said)
        self.assertIn("spending.summary", shelf.offer("What did I spend for lunch", roomy=True))
