# What to build

Proposals. The owner decides which of them to take and in which order. Each is `subject.action {arguments}`, and goes into
the file of its subject.

**●** means that its command was run on this computer on 23 December 2026 and prints what is needed. All others are from
their manuals, so try them first. The computer runs Ubuntu with KDE Plasma on Wayland, and has two screens, a battery and
two graphics chips.

## Start with these

| Capability | What it does | How | The check, and what to look out for |
| --- | --- | --- | --- |
| `bluetooth.connected` ● | What is connected | written: copy it from this folder | |
| `theme.set {style}` | Dark or light desktop | written: copy it from this folder | |
| `screen.brightness` ● | How bright each screen is | `qdbus6 org.kde.ScreenBrightness /org/kde/ScreenBrightness/display0 org.kde.ScreenBrightness.Display.Brightness`, and `.MaxBrightness`, `.Label` | Compare with `/sys/class/backlight/*/brightness` for the built-in screen. `display1` is the second screen |
| `screen.set_brightness {percent}` | Make it brighter or darker | the same object, `.SetBrightness VALUE 0` | Read it again. Not below 5, so that the screen never goes black |
| `power.profile` ● | Which power profile is on | `powerprofilesctl get` | `powerprofilesctl list` marks it with a star |
| `power.set_profile {profile}` | performance, balanced or power-saver | `powerprofilesctl set` | `powerprofilesctl get` |
| `player.playing` ● | What is playing, and where | `qdbus6` lists `org.mpris.MediaPlayer2.*`. Ask each for `Metadata` and `PlaybackStatus` | Names change with every start: look them up each time |
| `player.pause {playing}` | Pause or go on | `.Player.Pause` or `.Player.Play` on the same object | `PlaybackStatus` with `kit.wait`. Not `PlayPause`, which cannot be repeated safely |
| `ports.listening {port}` ● | Which program listens on a port | `ss -tlnpH` | `ss` shows programs of other users only without a name: say so |
| `updates.waiting` ● | Which updates are waiting | `apt list --upgradable` | It reads a saved list: tell how old `/var/lib/apt/periodic/update-success-stamp` is |

## The desktop

| Capability | What it does | How | The check, and what to look out for |
| --- | --- | --- | --- |
| `screen.displays` ● | Screens, their size, rate and scale | `kscreen-doctor -j` | `modes` has the size of `currentModeId` |
| `screen.night_light` ● | Whether warm colours are on, and until when | `qdbus6 org.kde.KWin.NightLight /org/kde/KWin/NightLight` and a property | Times are seconds since 1970 |
| `screen.lock` | Lock the screen | `loginctl lock-session` | `loginctl show-session --property=LockedHint` with `kit.wait` |
| `screen.shot {output}` | Save a picture of the screen | `spectacle --background --nonotify --fullscreen --output FILE` | The file is new and starts like a PNG. Refuse a file that exists |
| `desktop.switch {number}` | Go to another virtual desktop | property `current` of `org.kde.KWin /VirtualDesktopManager` | Read it again |
| `desktop.wallpaper {path}` | Change the wallpaper | `plasma-apply-wallpaperimage FILE` | Find out first how to read the one in use: without that there is no preview and no undo |
| `keyboard.layout` ● | Which layout is on | `qdbus6 org.kde.keyboard /Layouts getLayout` | `getLayoutsList` needs `--literal` |
| `keyboard.set_layout {layout}` | Change it | `setLayout INDEX` | Read it again |
| `clipboard.read` ● | The text that was copied last | `wl-paste --no-newline` | Look at `wl-paste --list-types` first, and refuse when it has `x-kde-passwordManagerHint` or no text. At most 2,000 characters |
| `clipboard.write {text}` | Copy a text | `wl-copy -- TEXT` | `wl-paste`. It stays in the background: make sure that `kit.run` comes back |
| `apps.find {name}` | Is a program installed, and what is it called | `.desktop` files in `/usr/share/applications`, `/var/lib/snapd/desktop/applications` and `~/.local/share/applications` | |
| `apps.open {name}` | Start a program | `gtk-launch ID`, with an id that `apps.find` found | A new process with that program, with `kit.wait` |
| `apps.default_for {kind}` ● | What opens a kind of file | `xdg-mime query default application/pdf` | |

## Files

A model only reaches the current folder, because of the names of the path arguments. Folders and links inside it can still
lead elsewhere: use `Path.resolve()` where it matters, and never show hidden files.

| Capability | What it does | How | The check, and what to look out for |
| --- | --- | --- | --- |
| `files.recent {path, days}` | What changed lately | `fdfind --type f --changed-within 3d . PATH` | The times of the files. At most 30 |
| `files.largest {path}` | What takes up the space | `du --all --one-file-system --block-size=1 PATH` | `du` ends with an error when it may not read something: `ok=(0, 1)`, and say so |
| `files.duplicates {path}` | Files that are the same | Python: same size first, then `hashlib` | Compare one pair byte by byte. Set a limit on files and size |
| `files.find_text {path, words}` | Where a text stands | `rg --fixed-strings --line-number --max-count 3 -- WORDS PATH` | Exit code 1 means nothing found. Cut long lines |
| `files.make_folder {path}` | A new folder | `mkdir PATH` | It is there, and it is empty |
| `files.copy {input, output}` | Copy, never overwrite | `cp --no-clobber --recursive --preserve=timestamps` | Every file has the same content. Refuse a target that exists |
| `files.move {input, output}` | Move or rename, never overwrite | `mv --no-clobber` | Gone there, and here with the same size |
| `files.checksum {path}` | SHA-256 of a download | `sha256sum` | `hashlib` gets the same |
| `files.kind {path}` | What a file really is | `file --brief --mime-type` | |
| `project.notes {path}` | Where TODO and FIXME stand | `rg --count-matches "TODO|FIXME" PATH` | Write the words in two parts in the code: a file that says TODO is not loaded |
| `trash.list` | What is in the trash | the notes that `trash.py` reads already | |
| `archive.list {path}` | What is in an archive | `tar --list --file`, `unzip -Z1` | |
| `archive.unpack {input, output}` | Unpack into a new folder | `tar --extract --file X --directory NEW`, `unzip -n -d NEW` | Every listed file is there. Refuse names with `..` and a target that exists. Say how large it gets |
| `archive.pack {input, output}` | Make an archive | `tar --create --auto-compress --file` | List it again |

## Documents and pictures

| Capability | What it does | How | The check, and what to look out for |
| --- | --- | --- | --- |
| `pdf.info {path}` | Pages, size, title | `pdfinfo` | |
| `pdf.text {path, page}` | The text of one page | `pdftotext -f 3 -l 3 -layout FILE -` | An empty page may be a scan: point to `image.text` |
| `pdf.pictures {input, output, page}` | A page as a picture | `pdftoppm -png -singlefile -f 3 -l 3` | |
| `image.text {path}` | Read the text in a picture | `tesseract FILE stdout -l eng` | English is the only language installed |
| `document.convert {input, output}` | Word, Markdown, HTML and others | `pandoc --sandbox`, and `libreoffice --headless --convert-to pdf --outdir DIR FILE` for office files | Without `--sandbox`, pandoc can load things from the network |
| `qr.make {text, output}` | A QR code | `qrencode --output FILE -- TEXT` | A new PNG |
| `video.info {path}` | Length, size, sound | `ffprobe -v error -protocol_whitelist file -print_format json -show_format -show_streams` | Playlists can point to the network, hence the whitelist |
| `printer.status` ● | Printers and what waits | `lpstat -p -d -o` | Two entries are one device here |
| `printer.print {path, copies}` | Print a file | `lp -n 2 FILE` | `irreversible`. `lpstat -o` or `-W completed` has the job number |

## The computer

| Capability | What it does | How | The check, and what to look out for |
| --- | --- | --- | --- |
| `temperature.now` ● | How hot it is, and the fan | `/sys/class/hwmon/*/name`, `temp*_input` (thousandths), `fan*_input` | Only some have labels. `k10temp` is the processor |
| `disks.status` ● | Disks and sticks, and how full | `lsblk --json --bytes -o NAME,SIZE,FSTYPE,FSAVAIL,MOUNTPOINT,RM` | Leave out `loop` devices: these are snaps |
| `disks.unmount {name}` | "Can I unplug the stick?" | `udisksctl unmount -b /dev/sda1` | Only where `RM` is true. Gone from `/proc/mounts` |
| `usb.devices` | What is plugged in | `lsusb` | |
| `boot.last` ● | Since when it is running, and how long the start took | `btime` in `/proc/stat`, `systemd-analyze time` | |
| `services.failed` ● | Services that failed | `systemctl --failed --output=json`, and with `--user` | An empty list is good news: say it that way |
| `logs.errors {hours}` ● | What went wrong lately | `journalctl -p err --since "-2 hours" --output=json --output-fields=SYSLOG_IDENTIFIER,MESSAGE` | Group by program and count. One short line each: logs can hold private things |
| `packages.info {name}` | Is it installed, and which version | `dpkg-query --show` | Exit code 1 means not installed |
| `packages.owner {path}` | Which package a file belongs to | `dpkg --search` | |
| `fonts.find {name}` | Is a font installed | `fc-list : family` | |
| `programs.stop {name}` | Stop a program that hangs | `kill NUMBER` | `irreversible`: unsaved work is lost, and the card has to say so. Only the user's own. Gone, with `kit.wait` |
| `network.known` | Saved Wi-Fi networks | `nmcli -t -f NAME,TYPE connection show` | Never with `--show-secrets` |
| `network.wifi {on}` | Turn Wi-Fi on or off | `nmcli radio wifi off` | `nmcli radio wifi`. The card has to say when it is the only connection |
| `bluetooth.turn {on}` | Turn Bluetooth on or off | `bluetoothctl power off` | `bluetoothctl show` |

## Without any program

| Capability | What it does | How | The check, and what to look out for |
| --- | --- | --- | --- |
| `calculator.work_out {expression}` | Exact arithmetic, which the model gets wrong | a small parser with `fractions` | `eval` is not allowed. Limit the length and every power. The check works it out in another order or with `decimal` |
| `units.convert {amount, unit, to}` | Miles, pounds, litres, degrees | a table | Convert back |
| `clock.elsewhere {zone}` | The time in another place | `zoneinfo` | Cities that people say are not always the name of the zone |
| `clock.days_until {date}` | How long until a day | `datetime` | |
| `project.scripts {path}` | What can be run in this project | `package.json`, `composer.json`, `pyproject.toml`, `Makefile` | Names and commands only. It runs nothing |

## Not for the library now

- **Anything on the network,** also exchange rates, weather and mail. The owner decides about that first.
- **`git` and `docker`.** Both can be made to run any program. They need a design of their own.
- **Suspend, restart, shut down.** Nothing is left to check whether it worked.
- **Reminders and timers.** They belong to Sakura's jobs, not to a program in the background.
- **Lists of files as an argument,** for example to join PDFs. Policy only looks at single paths so far.
