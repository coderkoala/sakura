"""The two sounds that music is taken out with, and the filter that does it (that one only where numpy is installed)."""

import importlib.util
import sys
import time
import unittest
from unittest import mock

from sakura import ears, tracks
from sakura.voice_worker import Without

COUNT = 3200


def flow(first: str, rest: str) -> list[str]:
    """A made-up recorder: 20 ms at a time, each sample tells which one it is."""
    return [sys.executable, "-c", f"import sys, time, struct\nn = 0\ntime.sleep({first})\nwhile True:\n    sys.stdout.buffer.write(struct.pack('<320h', *((n + i) % 30000 for i in range(320)))); sys.stdout.buffer.flush(); n += 320\n    time.sleep({rest})"]


class TracksTests(unittest.TestCase):
    def test_both_are_given_together_and_do_not_slip(self):
        made = tracks.Tracks((flow("0", "0.01"), flow("0.1", "0.01")))
        self.addCleanup(made.close)
        apart, end = [], time.monotonic() + 10
        while len(apart) < 12 and time.monotonic() < end:
            if both := made.take(COUNT):
                self.assertEqual([len(each) for each in both], [COUNT, COUNT])
                mic, played = (memoryview(each).cast("h")[COUNT // 2 - 1] for each in both)
                apart.append((played - mic) % 30000)
            time.sleep(0.02)
        self.assertGreaterEqual(len(apart), 12)
        self.assertEqual(len(set(apart[3:])), 1, apart)

    def test_nothing_is_given_while_one_is_missing(self):
        made = tracks.Tracks((flow("0", "0.01"), [sys.executable, "-c", "import time; time.sleep(30)"]))
        self.addCleanup(made.close)
        time.sleep(0.6)
        self.assertIsNone(made.take(COUNT))

    def test_without_the_programs_it_is_quiet(self):
        made = tracks.Tracks((["/no/such/program"], ["/no/such/program"]))
        self.assertIsNone(made.take(COUNT))
        made.close()

    def test_the_filter_is_told_whether_she_speaks(self):
        made = ears.Ears.__new__(ears.Ears)
        made._tracks, sent = mock.Mock(), []
        made._send = lambda kind, body: sent.append((kind, body[:4]))
        made.sent, made.spoke_until = 10.0, -1.0
        for saying, attentive, both, wanted in (("", True, (b"m" * COUNT, b"p" * COUNT), (b"T", b"\1\0\0\0")), ("Hello.", True, (b"m" * COUNT, b"p" * COUNT), (b"T", b"\0\0\0\0")), ("Hello.", False, (b"m" * COUNT, b"p" * COUNT), (b"T", b"\2\0\0\0")), ("", True, None, (b"A", b"ssss"))):
            made.saying, made.attentive, made._tracks.take.return_value = saying, attentive, both
            made.feed(b"s" * COUNT)
            self.assertEqual(sent[-1], wanted)


@unittest.skipUnless(importlib.util.find_spec("numpy"), "numpy is only in the environment for speech")
class WithoutTests(unittest.TestCase):
    def setUp(self):
        import numpy

        self.np, self.chance = numpy, numpy.random.default_rng(1)
        self.without = Without(numpy)

    def left(self, seconds: int, voice: float = 0.0) -> float:
        """How much louder or quieter the last second got, in decibels."""
        np = self.np
        played = self.chance.normal(size=16_000 * seconds) * 0.1
        mic = played * 0.7
        said = np.sin(np.arange(len(mic)) * 0.2) * voice
        mic = mic + said
        out = []
        for at in range(0, len(mic) - 1599, 1600):
            now = self.without.next(mic[at : at + 1600], played[at : at + 1600])
            if now is not None:
                out.append(now)
        end = np.concatenate(out[-10:])
        return float(10 * np.log10((end @ end) / (mic[-16_000:] @ mic[-16_000:]) + 1e-12))

    def test_music_goes_and_a_voice_stays(self):
        self.assertLess(self.left(4), -20)
        self.assertGreater(self.left(2, voice=0.2), -4)

    def test_it_finds_the_way_again_when_the_two_slip(self):
        np = self.np
        played = self.chance.normal(size=16_000 * 12) * 0.1
        heard = np.concatenate([np.roll(played, 1500)[: 16_000 * 5], np.roll(played, 1200)[16_000 * 5 :]]) * 0.7
        out = [self.without.next(heard[at : at + 1600], played[at : at + 1600]) for at in range(0, len(heard), 1600)]
        self.assertIsNone(out[0], "it has not learned the way yet")
        out = np.concatenate([np.ones(1600) if each is None else each for each in out])
        for second in (4, 11):
            self.assertLess(np.abs(out[16_000 * second :][:16_000]).max(), 0.05, second)

    def test_it_measures_how_far_the_two_are_apart(self):
        np = self.np
        for late in (-1600, -200, 0, 3000, 9000):  # samples; below zero the microphone hears it before it is told
            with self.subTest(late):
                without = Without(np)
                played = self.chance.normal(size=16_000 * 9) * 0.1
                heard = np.roll(played, late) * 0.7
                out = [without.next(heard[at : at + 1600], played[at : at + 1600]) for at in range(0, len(heard), 1600)]
                self.assertTrue(all(each is None or len(each) == 1600 for each in out))
                self.assertIsNotNone(out[-1])
                self.assertLess(np.abs(np.concatenate(out[-10:])).max(), 0.05)

    def test_while_she_speaks_it_is_only_for_her_name(self):
        self.assertFalse(self.without.good_enough(0))
        self.left(4)
        self.assertFalse(self.without.good_enough(0), "nothing else played before she spoke")
        self.assertTrue(self.without.good_enough(1))
        self.assertEqual([self.without.good_enough(each) for each in (0, 2)], [False, True])

    def test_silence_leaves_the_sound_as_it_came(self):
        zero = self.np.zeros(1600)
        self.assertIsNone(self.without.next(zero, zero))


if __name__ == "__main__":
    unittest.main()
