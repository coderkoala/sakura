"""Chance: every side comes up, and nothing outside the limits."""

from test_instant import InstantCase

from sakura.instant import answer_now


class ChanceTests(InstantCase):
    def run_it(self, what, **args):
        return self.app.executor.execute(what, args, actor="user", source="deterministic")

    def test_both_sides_of_a_coin_come_up(self):
        self.assertEqual({self.run_it("chance.coin").output["side"] for _each in range(40)}, {"heads", "tails"})
        self.assertIn(answer_now(self.app, "Flip a coin.").answer, ("Heads.", "Tails."))

    def test_a_number_stays_within_its_limits(self):
        seen = {each for _round in range(12) for each in self.run_it("chance.number", low=1, high=6, count=20).output["numbers"]}
        self.assertEqual(seen, {1, 2, 3, 4, 5, 6})
        self.assertIn("above the smallest", self.run_it("chance.number", low=6, high=1).error)
        self.assertRegex(answer_now(self.app, "Roll two dice.").answer, r"^[1-6] and [1-6], together \d+\.$")
        self.assertRegex(answer_now(self.app, "Pick a number between one and ten.").answer, r"^\d+\.$")
