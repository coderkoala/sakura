# Getting started

## What you need

- **Linux** with **Python 3.11 or newer** and SQLite with FTS5. Nothing is installed from PyPI.
- **Bash** for the `?` shortcut. Without it, everything works as `sakura ...`.
- A Python built with GNU readline, as Linux distributions ship it. With libedit, some keys at the prompt do not work.

Everything else is optional. Sakura uses a program when it is there, and says so when it is missing:

| For | Program |
| --- | --- |
| answers from a model | a local `llama-server` ([llama.cpp](https://github.com/ggml-org/llama.cpp)) or another OpenAI-compatible server |
| converting media, PDFs | `ffmpeg`; `pdfunite`, `pdfseparate`, `pdftotext` (poppler) |
| indexing DOCX and EPUB | `pandoc` |
| text in pictures and on the screen | `tesseract`; for the screen also `spectacle` |
| secrets, sealed notes, encrypted exports | `age` |
| notifications, the timer | `notify-send`, `systemd` |
| the phone | KDE Connect |
| sound, brightness, power profile | `wpctl`, KDE Plasma, `powerprofilesctl` |
| hotkey window, tray icon | PyQt6; the hotkey window can use `kdialog` instead |
| the browser window | Node 22 or newer |
| the coding agent | Node and `npm`, `bwrap` (bubblewrap) |
| pull requests and checks on GitHub | `gh`, signed in |

## Install

```bash
git clone --depth 1 --branch v2.0.0-rc.2 https://github.com/coderkoala/sakura.git
cd sakura
./scripts/install.sh --dry-run     # shows what it would do
./scripts/install.sh
```

The installer links `~/.local/bin/sakura` into this folder and puts the Bash integration into
`~/.config/sakura/sakura.bash`. It needs no root, downloads nothing and does not touch your shell settings. So keep the
folder, and add this line to `~/.bashrc` yourself:

```bash
source ~/.config/sakura/sakura.bash
```

Open a new terminal and look around:

```bash
sakura health        # what is set up, what is missing
? what time is it in Tokyo
sakura               # the gateway: type, read, Ctrl-D leaves
```

A `model roles: unavailable` in `sakura health` is normal until you [connect a model](models.md).

To try Sakura without installing it, or without touching your data, give it a throwaway home:

```bash
SAKURA_HOME=$(mktemp -d) ./bin/sakura
```

## Switch on reminders

Reminders, rules and scheduled jobs need something that wakes Sakura. That is a systemd timer of your own user, which looks
once a minute:

```bash
sakura jobs on
```

Try it, then check that everything is alive:

```bash
sakura remind "it works" in 1m
sakura self-health
```

`self-health` is red while something is missing, also when that is only a model that you do not want. Read which line it is.

`sakura jobs systemd install --dry-run` shows the two files that this writes.

## Talk with it

This is optional: 900 MB to download once, and then everything stays on this computer.

```bash
bash scripts/install-voice.sh      # in Sakura's folder; needs curl, uv and bubblewrap
sakura talk --aloud                # say "what time is it", and "goodbye" to end
```

More in [Talking](guide/talking.md): hands-free with "Hey Sakura", alarms, and what works at once.

## Tell it a little about you

None of this is required. Each line makes later answers better:

```bash
sakura mail me you@example.org                     # which mail address is yours
sakura docs add ~/notes                            # a folder it may search
sakura contacts add "Priya Sharma" --alias Priya --birthday 05-14
sakura records add bill Rent amount=25000 currency=NPR --due 2027-01-01
sakura memory add --scope user "I prefer short answers"
```

`sakura config init` writes the settings to `~/.config/sakura/config.toml`, where you can change them. See
[Configuration](configuration.md).

## Where things are

| | |
| --- | --- |
| `~/.config/sakura/` | `config.toml` and the other files that you write |
| `~/.local/share/sakura/sakura.db` | everything Sakura keeps |
| `~/.local/share/sakura/calendar.ics` | your calendar, an ordinary ICS file |
| `~/.config/systemd/user/sakura-*` | the timer and the model service, if you installed them |

Only your user can read the files Sakura writes. `SAKURA_HOME` moves all of its own files to one other folder.

## Back up and move to another computer

```bash
sakura data export --out ~/sakura-backup.json
sakura data verify ~/sakura-backup.json
sakura data restore ~/sakura-backup.json              # on the new computer: shows what it would do
sakura data restore ~/sakura-backup.json --apply
```

The export is not everything: see [what is in it](privacy-and-safety.md#backing-up-and-restoring). It can also be encrypted.

## Update

```bash
cd sakura
sakura data export --out ~/sakura-before-update.json
git fetch --depth 1 origin tag v2.0.0-rc.2      # the version you want
git checkout v2.0.0-rc.2
./scripts/install.sh
```

Each version is a tag, listed under [Releases](https://github.com/coderkoala/sakura/releases). For the newest state, which is not released,
clone without `--branch` and `--depth`. That also brings the history of the old engine, 300 MB.

The database is brought up to date the next time Sakura starts. An older Sakura may not understand it afterwards, which is why the
export comes first.

## Remove

```bash
systemctl --user disable --now sakura-jobs.timer      # if you installed it
sakura models service uninstall                       # if you installed it
rm ~/.local/bin/sakura ~/.config/sakura/sakura.bash
```

Take the `source` line out of `~/.bashrc`. Your data stays in `~/.local/share/sakura` and `~/.config/sakura` until you
delete these folders. That cannot be undone, and models may be stored in there too.

## Coming from 1.x

2.0 is a new program with the same name. The Rust engine that came from Open Interpreter is gone, and so are its commands.

- Data and settings of 1.x are not carried over. Nothing of them is deleted either.
- There is no prebuilt binary any more. Sakura runs from its folder.
- The old code stays on the `main` branch and under the tags up to `v1.0.0`.
- The license of 2.0 is Apache-2.0.
