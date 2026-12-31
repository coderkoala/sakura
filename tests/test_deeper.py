"""The library's answer is the sentence with the number, out of the right article."""

import unittest

from sakura.knowledge import from_reference

TRENCH = "The Mariana Trench is the deepest oceanic trench on Earth. " + "It lies in the western Pacific Ocean, east of some islands. " * 3 + "The maximum known depth is 10,935 meters at the southern end of a small valley in its floor."


class Library:
    """Two articles: one that only sounds like the question, and the one that says it."""

    def sure(self, question, limit=2, alone=False):
        return [{"id": 5_000_000_000, "set": "wikipedia", "title": "PANDAS", "heading": "", "text": "An illness of children that begins after an infection.", "named": True}]

    def search(self, query, only="", limit=6):
        return [{"id": 3_000_000_001, "set": "wikipedia", "title": "Mariana Trench", "heading": "", "text": TRENCH[:80], "named": True}] if query == "Mariana Trench" else []

    def page(self, number, most):
        return {"text": TRENCH}


class DeeperTests(unittest.TestCase):
    def test_the_sentence_with_the_number(self):
        [found] = from_reference("how deep is the ocean?", Library())
        self.assertEqual(found["title"], "Mariana Trench")
        self.assertIn("10,935 meters", found["snippet"])

    def test_an_illness_is_no_animal(self):
        self.assertEqual(from_reference("what do pandas eat?", Library()), [])
        self.assertEqual([each["title"] for each in from_reference("what is PANDAS?", Library())], ["PANDAS"])

    def test_a_broken_library_is_no_trouble(self):
        broken = Library()
        broken.page = lambda number, most: 1 / 0
        self.assertEqual(from_reference("how deep is the ocean?", broken), [])


if __name__ == "__main__":
    unittest.main()
