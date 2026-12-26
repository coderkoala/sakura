# R61: pictures, receipts, media, readings

Requirement `R61`. Code: `src/sakura/pictures.py`, `pictures_cli.py`. Tests: `tests/test_pictures.py`. Kind: `scan`.

- **Scan** keeps the recognised text (up to 3500 characters) and where the file is. The file is neither copied nor moved. A second scan of a file replaces its text.
- **Receipt** shows what it read and saves nothing without `--yes`, because recognition makes mistakes. A receipt is known again by its content or by the number of
  the payment. A day such as 5/12/2026 can be read in two ways and is asked for. eSewa, Khalti, IME Pay, Fonepay and ConnectIPS are named from the screenshot; no account is used.
- **Media** only reads. Copies are files with the same SHA-256.
- **Readings** of disks, heat and failed services are taken by the jobs worker every six hours, so that `sakura machine` can say when a disk is full.
- Only English text recognition is installed on ElDayn; Devanagari needs `tesseract-ocr-nep`.
