# R61: pictures, receipts, media, readings

Requirement `R61`. Code: `src/sakura/pictures.py`, `pictures_cli.py`. Tests: `tests/test_pictures.py`. Kind: `scan`.

- **Scan** keeps the recognised text (up to 3500 characters) and where the file is. The file is neither copied nor moved. A second scan of a file replaces its text.
- **Receipt** shows what it read and saves nothing without `--yes`, because recognition makes mistakes. A receipt is known again by its content or by the number of
  the payment. A day such as 5/12/2026 can be read in two ways and is asked for. eSewa, Khalti, IME Pay, Fonepay and ConnectIPS are named from the screenshot; no account is used.
- **Media** only reads. Copies are files with the same SHA-256.
- **Readings** of disks, heat and failed services are taken by the jobs worker every six hours, so that `sakura machine` can say when a disk is full.
- Only English text recognition is installed on ElDayn; Devanagari needs `tesseract-ocr-nep`.

## Into the libraries (27 December 2026)

`sakura shelve [Downloads|Desktop|Pictures]` and the tool `media.shelve` (`shelving.py`, `tests/test_shelving.py`) move finished downloads: photos to `Pictures/2026-12`, films and series with their subtitles to `Videos`,
songs to `Music`. Each move is shown and needs an exact approval; nothing is overwritten, and `?undo` takes all of it back. The month of a photo is what the camera wrote into a JPEG, else the date in its name, else
that of the file; a camera date in other formats is not read. A download that still runs, a file changed in the last two minutes, links and folders stay where they are. There is no index of faces.
