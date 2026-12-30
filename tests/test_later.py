"""Patterns that are built when they are first used."""

import re
import unittest

from sakura.later import Pattern


class LaterTests(unittest.TestCase):
    def test_it_is_built_once_and_works_like_the_real_one(self):
        late = Pattern(r"(?P<what>tea|coffee)", re.I)
        self.assertIsNone(late._made)
        self.assertEqual(late.search("Green TEA")["what"], "TEA")
        made = late._made
        self.assertEqual((late.sub("x", "tea tea"), late.pattern, late._made is made), ("x x", r"(?P<what>tea|coffee)", True))

    def test_all_of_them_can_be_built(self):
        from sakura import asked, everyday, keys, meant, said, talk, told, urgent

        found = [each for module in (asked, everyday, keys, meant, said, talk, told, urgent) for each in vars(module).values() if isinstance(each, Pattern)]
        self.assertGreater(len(found), 200)
        for each in found:
            self.assertTrue(each.pattern)


if __name__ == "__main__":
    unittest.main()
