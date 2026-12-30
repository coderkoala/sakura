import unittest

from test_books import Here, pack

from sakura import books, guides, knowledge

NOTE = "<p>An awesome member of our community made this guide. It was not created by iFixit staff.</p>"


def guide(title, steps, note="", extra=""):
    inside = "".join(f"<h3>Step {number}</h3><ul><li>{step}</li></ul>" for number, step in enumerate(steps, 1))
    return title.replace(" ", "_"), f"<html><body><h1>{title}</h1><p>Sam Author</p><p>Time Required: 10 minutes</p>{note}<h2>Tools</h2><ul><li>Spudger</li><li>T5 Torx Screwdriver</li></ul>{inside}{extra}<h2>3 comments</h2><p>first!</p></body></html>"


LONG = "Loosen the screw and lift the cover with great care, then put it on a soft cloth beside the device."
PAGES = (
    guide("Acme Phone 6 Battery Replacement", [LONG] * 5 + ["DE: Nur auf Deutsch"], extra="<p>Take your e-waste to a recycler.</p>"),
    guide("Acme Phone 6 Battery", ["Buy"]),
    guide("Acme Phone 7 Battery Replacement", [LONG] * 5),
    guide("How to Fix an Acme Phone 6 Battery", [LONG] * 5 + ["Wipe the drive"], NOTE),
    guide("Dishwasher Not Draining", [LONG] * 80),
    ("Stuck", "<html><body><h1>Stuck</h1><p>@stuck56986</p></body></html>"),
    guide("Business Relationships", [LONG] * 5),
)


class GuideTests(Here):
    def setUp(self):
        super().setUp()
        self.fill("repair", pages=PAGES, leads=())

    def titles(self, question):
        return [each["title"] for each in self.reference.search(question)]

    def test_the_guide_for_this_device_and_no_spare_part(self):
        self.assertEqual(self.titles("How do I replace the battery of my Acme Phone 6?"), ["Acme Phone 6 Battery Replacement", "How to Fix an Acme Phone 6 Battery"])
        self.assertEqual(self.titles("My Acme Phone 9 battery is broken"), [])

    def test_all_of_it_in_order(self):
        text = self.reference.search("replace Acme Phone 6 battery")[0]["text"]
        self.assertIn("Tools:\nSpudger, T5 Torx Screwdriver", text)
        self.assertLess(text.index("Step 1:"), text.index("Step 5:"))
        for none in ("Deutsch", "Sam Author", "first!", "e-waste"):
            self.assertNotIn(none, text)

    def test_what_a_member_wrote_says_so(self):
        self.assertIn(guides.BY_A_MEMBER, self.reference.search("replace Acme Phone 6 battery")[1]["text"])

    def test_a_long_one_goes_on(self):
        found = self.reference.search("my dishwasher does not drain")[0]
        page, steps = self.reference.page(found["id"]), 0
        self.assertEqual(page["text"], found["text"])
        while True:
            steps += page["text"].count("Loosen the screw")
            if not page["next"]:
                break
            page = self.reference.page(page["next"])
        self.assertEqual(steps, 80)

    def test_how_it_is_matters_less_than_what_it_is(self):
        self.assertIn("Dishwasher Not Draining", self.titles("my dishwasher is stuck"))

    def test_the_steps_are_not_pushed_out_by_a_long_introduction(self):
        long = [("Introduction", (), "\n".join(["Some words about it. " * 10] * 30 + ["Warning: discharge the battery first."])), ("Step 1", (), "Open it.")]
        text = guides.in_order(long, "A Replacement")
        self.assertLess(len(text), 2000)
        self.assertIn("discharge the battery", text)
        self.assertIn("Open it.", text)

    def test_what_is_no_repair(self):
        self.assertEqual(self.titles("my relationship is broken"), [])
        self.assertFalse(guides.asked("My friend is stuck"))
        self.assertTrue(guides.asked("My zipper is stuck"))
        for text in ("Remind me to replace the Acme Phone 6 battery", "When did I replace the Acme Phone 6 battery?", "I replaced the Acme Phone 6 battery"):
            self.assertEqual(knowledge.from_reference(text, self.reference), [], text)

    def test_the_model_gets_it_with_the_question(self):
        given = knowledge.from_reference("My dishwasher is not draining", self.reference)
        self.assertEqual(given[0]["title"], "Dishwasher Not Draining")
        small, large = knowledge.prompt_block(given), knowledge.prompt_block(given, True)
        self.assertLess(len(small), 3200)
        self.assertGreater(len(large), len(small))

    def test_without_the_library(self):
        self.reference.remove("repair")
        self.assertEqual(knowledge.from_reference("My dishwasher is not draining", self.reference), [])
        self.assertIsInstance(self.books, books.Books)
        self.assertTrue(pack())


if __name__ == "__main__":
    unittest.main()
