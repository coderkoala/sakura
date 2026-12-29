"""A file by the name that somebody says: found when it can be only one, and never guessed."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sakura import filed
from support import make_app
from test_talk import Mouth, Session

from sakura import talk


class FiledTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        for name in ("Documents/Household.xlsx", "Documents/health insurance 2026.txt", "Documents/notes/ideas.md", "Downloads/holiday.jpg", "Downloads/holiday (1).jpg", "Documents/Taxes/bill.pdf",
                     ".ssh/budget.txt", ".config/secret plan.txt", "Documents/report draft.txt", "Documents/ReportFinal.docx"):
            (self.home / name).parent.mkdir(parents=True, exist_ok=True)
            (self.home / name).write_text("x")

    def meant(self, text, last=None):
        found = filed.wanted(text, self.home, last)
        return found and (found.tool, {key: value.removeprefix(f"{self.home}/") for key, value in found.args.items()})

    def test_a_folder_of_the_home(self):
        (self.home / "Downloads").mkdir(exist_ok=True)
        for text in ("Open my downloads", "open the downloads folder"):
            found = filed.wanted(text, self.home, None)
            self.assertEqual((found.tool, found.args) if hasattr(found, "tool") else tuple(found), ("files.open", {"path": str(self.home / "Downloads")}), text)

    def test_a_plain_name(self):
        for text, tool, args in (
            ("Copy the household spreadsheet to my downloads.", "files.copy", {"path": "Documents/Household.xlsx", "folder": "Downloads"}),
            ("Copy the household's spreadsheet to my download.", "files.copy", {"path": "Documents/Household.xlsx", "folder": "Downloads"}),
            ("Please make a copy of the ideas file.", "files.copy", {"path": "Documents/notes/ideas.md"}),
            ("Convert the household spreadsheet to PDF.", "files.to_pdf", {"path": "Documents/Household.xlsx"}),
            ("Make a PDF of the report draft file", "files.to_pdf", {"path": "Documents/report draft.txt"}),
            ("Move the health insurance document into my taxes folder.", "files.move", {"path": "Documents/health insurance 2026.txt", "folder": "Documents/Taxes"}),
            ("Rename the ideas file to garden ideas.", "files.rename", {"path": "Documents/notes/ideas.md", "name": "garden ideas.md"}),
            ("How big is my documents folder?", "files.size", {"path": "Documents"}),
            ("How large is the taxes folder?", "files.size", {"path": "Documents/Taxes"}),
            ("Open the ideas file.", "files.open", {"path": "Documents/notes/ideas.md"}),
            ("Print the household spreadsheet", "files.print", {"path": "Documents/Household.xlsx"}),
        ):
            self.assertEqual(self.meant(text), (tool, args), text)

    def test_what_is_not_plain_is_left_to_the_model(self):
        for text in ("Copy the holiday photo to my downloads.", "Copy the budget file to my documents.", "Open the secret plan file.", "Open Firefox.", "Open the report draft.", "How big is the moon?", "How big is it?",
                     "Move the dentist to Friday.", "Put milk on my shopping list.", "Copy it to my downloads.", "Rename the ideas file to ../x.", "Copy the report file to my downloads.",
                     "Copy the ideas file to my downloads and send it to Asha.", "Move the ideas file to the bank folder.", "Put the meeting in my calendar.", "Print the photo.", "Convert it to PDF."):
            self.assertIsNone(self.meant(text), text)

    def test_it_is_the_file_before(self):
        last = self.home / "Documents/Household.xlsx"
        self.assertEqual(self.meant("How big is it?", last), ("files.size", {"path": "Documents/Household.xlsx"}))
        self.assertEqual(self.meant("Copy it to my downloads.", last)[1]["folder"], "Downloads")
        self.assertIsNone(self.meant("How big is it?", self.home / "gone.txt"))

    def test_one_of_those_that_were_just_named(self):
        answer = "3 files, the newest first: holiday (1).jpg, holiday.jpg, report draft.txt."
        for text, says, name in (("Open the last one.", "Open it.", "report draft.txt"), ("How big is the second one?", "How big is it?", "holiday.jpg"), ("Copy the first file to my documents.", "Copy it to my documents.", "holiday (1).jpg")):
            said, path = filed.nth(text, [answer, "holiday.jpg is 3 kilobytes."], self.home)
            self.assertEqual((said, path.name), (says, name))
        for text, before in (("Open the fifth one.", answer), ("Open the last one.", "Friday at 10.30 or Monday."), ("Open Firefox.", answer), ("Open the first one.", "budget.txt")):
            self.assertIsNone(filed.nth(text, [before], self.home), text)

    def test_spoken(self):
        app = make_app(self.home)
        self.addCleanup(app.close)
        with mock.patch.dict(os.environ, {"HOME": str(self.home)}):
            session, mouth = Session(), Mouth("Yes.", "No.")
            talking = talk.Talk(app, mouth, aloud=True, tell=lambda who, text: None, decide=lambda payload: self.fail("no screen"), session=session)
            self.assertIn("is in Downloads now", talking.answer("Copy the household spreadsheet to my downloads."))
            self.assertIn("copy Household.xlsx in Documents to Downloads. Shall I?", mouth.spoken[0])
            self.assertIn("1 byte", talking.answer("How big is it?"))
            self.assertEqual(talking.answer("Rename the ideas file to plans."), "I left it as it is.")
            self.assertTrue((self.home / "Documents/notes/ideas.md").exists())
            self.assertEqual(session.asked, [])
            talking.answer("How are you?")
            talking.answer("How big is it?")
            self.assertEqual(session.asked, ["How big is it?"], "something else was said, so nobody knows what it is")


if __name__ == "__main__":
    unittest.main()
