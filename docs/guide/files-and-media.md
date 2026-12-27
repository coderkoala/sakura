# Files and media

Everything that moves files shows a plan first. Nothing is deleted for good: files go to the trash of your desktop, and
`?undo` brings them back.

## Tidying

```text
?tidy sort ~/Downloads                    into Documents/, Images/, Audio/ ...
?tidy sort ~/Downloads by extension       or: by date
?tidy clean ~/Downloads --older-than 30 --ext tmp,log --max 50
?tidy convert ~/Music to mp3
?pdf merge all.pdf a.pdf b.pdf
?pdf split report.pdf ~/Documents/pages
?music convert podcast.mp3 to opus
?undo
```

- **sort** takes the files right in the folder, at most 500. Hidden files, links and subfolders stay. Nothing is overwritten: a second `a.pdf` becomes `a (2).pdf`.
- **clean** looks up to four levels deep for files older than `--older-than` days (30 if left out; 0 is any age), at most `--max` (50). They go to the trash.
- **convert** uses `ffmpeg`. Each result is checked before it gets its name, and the originals stay.
- **pdf** never writes over a file, and checks the result. It uses `pdfunite` and `pdfseparate`.
- **undo** takes back the last change, and the one before it the next time. It first checks that all of it can be taken back.

## Finding things

```text
?files find large PDFs
?files find pdf in ~/Documents
?disk ~/Downloads                         what takes the room
?compare old.xlsx new.xlsx                cell by cell; documents line by line
? find the pdf I downloaded yesterday
```

## Putting papers where they belong

```bash
sakura file ~/Downloads/scan.pdf          # says where, and under which name
sakura file ~/Downloads/scan.pdf --yes    # moves it; sakura undo takes it back
sakura file --mail 12 --yes               # the attachments of a mail
sakura retire ~/Documents/Old --years 7   # files nobody changed for years; --yes moves them to the trash
```

## Downloads, photos, media

```bash
sakura shelve                             # finished downloads into Pictures by month, Videos and Music; asks first
sakura media ~/Videos                     # photos by month, copies, videos without subtitles; changes nothing
sakura scan whiteboard.jpg                # keeps the text of a photo, so that searches find it
sakura receipt esewa.png                  # amount, day and shop; --yes makes it an expense
```

Text in pictures is recognised by `tesseract` on this computer.

## People in photos

This finds out who is in which photo, on this computer only. It is a separate install of about 270 MB, and it looks at
nothing until you say so.

```bash
bash scripts/install-faces.sh             # once; needs curl, uv and bwrap
sakura faces look ~/Pictures
sakura faces groups
sakura faces name Asha ~/Pictures/party.jpg
sakura faces find Asha
sakura faces forget --all                 # deletes everything about faces
```

Think of the others in your photos, too: they did not agree to this.
