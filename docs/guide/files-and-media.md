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

## Find your photos, and make an album

```bash
sakura photos Pokhara --since 2026-03     # by place and time; also --until, --person, --folder
sakura photos --since 2025 --until 2025   # a whole year, day by day
sakura photos Pokhara --album "Pokhara 2026"
```

Or say "show me the photos from Pokhara in March" and "make an album of them".

The time and place come from what the camera wrote into each photo. Sakura knows 22 towns of Nepal and some 400 large cities of the world, and counts what is within 30 kilometres. A photo without a place is found by a trip of that name in your records, or by the name of its folder. Only JPEG files are read for the place. She does not know what is *in* a photo. Every search reads the photos anew, and no list of where you were is kept.

An album is a folder in `Pictures/Albums` with a page, `index.html`, and smaller copies of up to 120 photos. The copies do not contain the place, the time or the camera, but the page names the days and the towns, so look at it before you give it away. `sakura undo` moves an album to the trash.

## Making pictures

Sakura draws new pictures from words, on this computer and without internet. It is a separate install of 6.6 GB, and it needs a graphics chip with Vulkan and 8 GB of free memory.

```bash
bash scripts/install-paint.sh             # once; run it again when the connection broke off
sakura paint "a red fox in a snowy forest at dusk, storybook illustration" --shape wide
sakura paint "a shop sign that says 'SAKURA TEA', evening light, photo" --size large --name sign
```

Or say it: "Make me a picture of a lighthouse in a storm". She asks first. Pictures land in `Pictures/Sakura`, nothing is written over, and `sakura undo` puts the last one in the trash.

- On a laptop with two graphics chips she draws on the one that shares the main memory, so the language model goes on answering. Measured on a Radeon 780M: 27 seconds for `small` (512), 49 for a wide `medium`, 94 for `large` (1024).
- With only one graphics card, a picture needs 5.5 GB free on it. When the language model holds the card, she says so and draws nothing.
- "Now make it night" draws the last picture again: the scene stays, and figures come out alike but not the same. In the terminal: `sakura paint "the same fox at night" --like last`, or the name of the picture.
- The same made-up figure in many pictures: "Remember the figure Momo: a chubby orange cartoon cat with a blue scarf and a white belly", and then "draw Momo on a beach". In the terminal: `sakura records add figure Momo "looks=a chubby orange cartoon cat with a blue scarf"`, then `sakura paint "Momo on a beach"`. The more exact the words, the more alike it comes out. Small marks may be missing: a black spot over one ear was, in three of three pictures.
- She does not know what you or your friends look like, unless you train a portrait (below). The words you gave are written into the file, so look at that before you pass a picture on.

## A portrait of yourself

She can learn what you look like from your own photos, and then draw you. This is a separate install of about 26 GB, and it
needs an NVIDIA card with 8 GB. You start every step yourself, in the terminal; the model has no tool to train anything.

```bash
bash scripts/install-portrait.sh          # once, after install-paint.sh
sakura portrait check ~/Pictures/me       # which photos are good enough; keeps nothing
sakura portrait new Mira ~/Pictures/me --looks "short black hair, round glasses" --kind woman
sakura portrait train mira                # 600 steps, about 40 minutes; do it again to go on
sakura portrait try mira                  # nine pictures: three scenes at three strengths, about six minutes
sakura portrait use mira --version 1800 --strength 1.1
sakura paint "Mira on a mountain at sunrise, watercolour" --portrait mira
sakura portrait forget mira               # deletes the copies of the photos and the training
```

- **Photos:** 15 to 40, with only you in them, near and far, in different light, clothes and places. Small, blurred and double ones are named.
  They are copied without their data about camera and place, into a folder that only you can read. The programs that see them have no network.
- **Text:** every photo gets a line of text beside it. Add what is *not* you ("wearing a red jacket, on a beach"), or it is learned as part of you.
- **Training:** the language model rests meanwhile, so Sakura does not answer. A timer of the system starts it again even when the terminal is
  closed. It is saved every 100 steps, and Ctrl+C keeps those. 1,500 to 3,000 steps in all are usual.
- **How good it gets** is not known yet: it was tried with a made-up robot and 400 steps, where a description with `--looks` helped more than the training.
- **Only of yourself, or of an adult who agreed.** You are asked once. Nothing sexual or degrading is drawn with a portrait, and a name in
  the words alone does not call one up: it takes `--portrait`, or your yes to a question that names it.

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
