import tempfile
import unittest
from pathlib import Path

from support import make_app

from sakura.nepali_words import days, in_english


class NepaliWordsTests(unittest.TestCase):
    def test_the_tool_that_fits_is_offered(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        app = make_app(Path(tmp.name).resolve())
        self.addCleanup(app.close)
        find = lambda text: [each.id for each in app.planner.shelf.find(text)][:6]
        for text, tool in (
            ("डेन्टिस्टलाई बिहीबार बिहान ११ बजे सारिदेऊ", "calendar.move"), ("भोलिको बैठक रद्द गर", "calendar.cancel"), ("आज तरकारीमा ४५० खर्च भयो", "money.spent"),
            ("म भोलि कति बेला फुर्सद छु?", "calendar.available"), ("मैले औषधि खाएँ", "records.log"), ("आशाको नम्बर कति हो?", "contacts.find"),
            ("मेरो रगत समूह बिर्सिदेऊ", "memory.forget"), ("आशालाई भोलि फोन गर्न सम्झाऊ", "reminder.set"), ("डिस्कमा कति ठाउँ खाली छ", "disk.space"),
            ("यो वर्ष १२ किताब पढ्ने लक्ष्य राख", "goals.add"), ("मेरो यो हप्ता के के छ?", "calendar.list"),
        ):
            self.assertIn(tool, find(text), text)
        for text in ("तिमीलाई कस्तो छ?", "नेपालको राजधानी के हो?", "जीवनको अर्थ के हो?"):
            self.assertEqual(find(text), [], text)

        for text, tool in (
            ("dentist lai bihibar bihana 11 baje sarideu", "calendar.move"), ("bholi ko meeting radda gara", "calendar.cancel"), ("aja tarkari ma 450 kharcha bhayo", "money.spent"),
            ("malai bholi asha lai phone garna samjhau", "reminder.set"), ("mero blood group birsideu", "memory.forget"), ("asha ko number kati ho?", "contacts.find"),
            ("ma bholi kati bela fursad chhu", "calendar.available"), ("maile ausadhi khaye", "records.log"), ("mero yo hapta ke ke chha?", "calendar.list"),
        ):
            self.assertIn(tool, find(text), text)
        self.assertEqual(find("timi lai kasto chha?"), [])

    def test_days(self):
        for text, day in (("bihibar bihana", "Thursday"), ("Aitabar", "Sunday"), ("sombar ma", "Monday"), ("mangalbar", "Tuesday"), ("budhabar", "Wednesday"),
                          ("sukrabar", "Friday"), ("shanibar", "Saturday"), ("बिहीबारको बैठक", "Thursday"), ("भोलिको बैठक", "tomorrow"), ("parsi", "the day after tomorrow")):
            self.assertTrue(days(text).endswith(f" is {day}"), (text, days(text)))
        self.assertEqual(days("a bar on thursday, parsing"), "")

    def test_english_is_left_alone(self):
        for text in ("open the file", "call me when the bill is paid", "ho ho ho, merry christmas", "what is the number of the meeting", "mera is a brand", "Aja sent a photo", "rename the file birthday"):
            self.assertEqual(in_english(text), "", text)

    def test_words(self):
        self.assertEqual(in_english("move the dentist"), "")
        self.assertIn("remind", in_english("मलाई सम्झाऊ।"))
        self.assertIn("remember", in_english("यो याद राख"))
        self.assertNotIn("remember", in_english("मलाई सम्झाऊ"))
