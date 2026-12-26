# R56: filing, attachments, claims, forms

Requirement `R56`. Code: `src/sakura/filing.py`, `filing_cli.py`. Tests: `tests/test_filing.py`. Kind: `detail`.

- All of it is a command of the owner; the model cannot file anything. Text is read on this computer (`pdftotext`, `pandoc`, `tesseract`).
- **Filing.** The name and then the text decide the folder, in the order of `FOLDERS`. What it cannot tell stays where it is. A file gets the first date in its
  text that is not in the future, else the date of the file. A file that is already kept there, byte for byte, is named and not moved. Nothing is
  overwritten. If one move fails, those before it go back.
- **Attachments** come from the `.eml` file that the mail was imported from; the database keeps the text only. The sender's file name loses folders and
  control characters. Programs are not saved.
- **A claim** copies the papers into `Claims/`, lists what is missing and has a letter. It sends nothing.
- **Forms.** Numbers of papers show their last three characters unless `--show` is given. They are kept in the database like all records, not encrypted on their own.
