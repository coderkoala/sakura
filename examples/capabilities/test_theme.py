from pathlib import Path

from library_case import LibraryCase


class ThemeTests(LibraryCase):
    folder = Path(__file__).parent

    def setUp(self):
        super().setUp()
        self.computer["scheme"] = "BreezeLight"
        self.programs["plasma-apply-colorscheme"] = self.apply

    def apply(self, what):
        if what != "--list-schemes":
            self.computer["scheme"] = what
            return ""
        marks = {self.computer["scheme"]: " (current color scheme)"}
        return "Schemes:\n" + "".join(f" * {name}{marks.get(name, '')}\n" for name in ("BreezeDark", "BreezeLight", "Oxygen"))

    def test_it_switches_and_says_what_was_there_before(self):
        self.assertEqual(self.preview("theme.set", style="dark"), "switch the desktop to dark colours. It uses BreezeLight now")
        # `changes` runs it three times: without approval, with programs that only claim success, and for real.
        self.assertEqual(self.changes("theme.set", style="dark"), {"colours": "BreezeDark"})

    def test_only_known_words_are_accepted(self):
        self.assertIn("dark, light", self.fails("theme.set", style="BreezeDark; reboot"))
