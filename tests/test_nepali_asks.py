"""What is asked every day in Nepali, in both scripts."""

import unittest
from datetime import date, datetime

from sakura.everyday import _spent_in_nepali, meant
from sakura.nepali import nepali_meant, now_said, spent_asked

NOW = datetime(2026, 12, 31, 19, 50)


class NepaliAsksTests(unittest.TestCase):
    def test_the_time_and_the_day(self):
        for text in ("kati bajyo?", "ahile kati bajyo", "Kati bajyo hola?"):
            self.assertEqual(now_said(text, NOW), "Sanjha 7:50 bajyo.", text)
        for text in ("कति बज्यो?", "अहिले कति बज्यो"):
            self.assertEqual(now_said(text, NOW), "साँझ ७:५० बज्यो।", text)
        for text in ("aaja kun gate ho?", "aaja kati gate ho", "Aaja ko miti ke ho?", "aaja ke bar ho"):
            self.assertEqual(now_said(text, NOW), "Aaja 16 Poush 2083, Bihibar (31 December 2026).", text)
        self.assertEqual(now_said("आज कति गते हो?", NOW), "आज १६ पुष २०८३, बिहिबार (३१ डिसेम्बर २०२६)।")
        for text in ("kati baje uthne?", "bholi kun gate ho?", "gate kholnu", "kati ho?"):
            self.assertIsNone(now_said(text, NOW), text)

    def test_what_was_spent(self):
        for text, asked in (("aaja kati kharcha bhayo?", (0, False)), ("hijo maile kati kharcha gare", (1, False)), ("आज कति खर्च भयो?", (0, True)), ("kharcha kati bhayo", None)):
            self.assertEqual(spent_asked(text), asked, text)
        self.assertEqual(meant("aaja kati kharcha bhayo?", date(2026, 12, 31)).capability, "spending.summary")
        output = {"not_counted_yet_in_capture_inbox": 0, "currencies": [{"currency": "NPR", "count": 1, "total": "450"}], "recent": [{"note": "tarkari"}]}
        self.assertEqual(_spent_in_nepali(0, False)(output), "Aaja 450 rupaiya kharcha bhayo: tarkari")
        self.assertEqual(_spent_in_nepali(1, True)(output), "हिजो ४५० रुपैयाँ खर्च भयो: tarkari")
        self.assertEqual(_spent_in_nepali(0, True)({**output, "currencies": []}), "आज कुनै खर्च लेखिएको छैन।")

    def test_rain_is_no_recipe(self):
        from sakura.feeds import feed_for

        for text in ("bholi pani parcha?", "भोलि पानी पर्छ?", "aaja ko mausam kasto chha?"):
            self.assertEqual(feed_for(text), "weather", text)
        self.assertIsNone(feed_for("pani deu"))

    def test_how_the_model_answers(self):
        for text in ("malai momo banauna sikau", "मलाई मःम बनाउन सिकाऊ", "yo kasari kaam garchha?"):
            self.assertIn("plain ENGLISH", nepali_meant(text), text)
        self.assertIn("one or two kind sentences", nepali_meant("malai thakai lageko chha"))
        self.assertIn("Devanagari", nepali_meant("मलाई थकाइ लागेको छ"))
        for text in ("What does malai mean?", "How do I cook momo?", "Remind me to call Asha", "translate म ढिलो हुनेछु to English", "ho ho ho"):
            self.assertEqual(nepali_meant(text), "", text)


if __name__ == "__main__":
    unittest.main()
