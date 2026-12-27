"""Where a sentence begins and ends, with and without a television. Made-up loudness, no sound."""

import unittest

from sakura.voice_worker import Near

STEP = 0.032


def cut(*parts):
    """(seconds, decibels), None for silence. What happened, and when."""
    near, clock, out = Near(), 0.0, []
    for seconds, level in parts:
        for _ in range(round(seconds / STEP)):
            clock += STEP
            if did := near.next(level is not None, -80.0 if level is None else level, STEP):
                out.append((did, round(clock, 1), round(near.after, 1) if did == "ends" else None))
    return out


class NearTests(unittest.TestCase):
    def test_silence_ends_a_sentence(self):
        self.assertEqual(cut((2, -30), (1, None)), [("begins", 0.0, None), ("ends", 2.8, 0.0)])
        self.assertEqual([each[0] for each in cut((2, -30), (0.5, None), (1, -30), (1, None))], ["begins", "ends"])

    def test_nobody_has_to_keep_their_voice_up(self):
        self.assertEqual([each[0] for each in cut((1.5, -30), (0.8, -46), (1, None))], ["begins", "ends"])  # a soft last word
        self.assertEqual([each[0] for each in cut((0.8, -45), (1.5, -30), (1, None))], ["begins", "ends"])  # and a soft first one

    def test_a_voice_over_a_television(self):
        did = cut((6, -50), (2, -30), (6, -50), (0.6, None), (0.7, -50), (2, -30), (3, -50))
        self.assertEqual([each[0] for each in did], ["begins", "jumps", "ends", "begins", "jumps", "ends", "begins"][: len(did)])
        self.assertAlmostEqual(did[1][1], 6.0, delta=0.15)
        self.assertAlmostEqual(did[2][1], 8.8, delta=0.15)  # soon after the words
        self.assertAlmostEqual(did[2][2], 0.5, delta=0.15)  # and what the television said meanwhile is cut off

    def test_a_television_of_the_same_loudness_is_not_taken_apart(self):
        self.assertEqual([each[0] for each in cut((5, -35), (5, -31), (5, -36), (1, None))], ["begins", "ends"])

    def test_the_longest_sentence(self):
        self.assertEqual([each[0] for each in cut((31, -30))][:2], ["begins", "ends"])


if __name__ == "__main__":
    unittest.main()
