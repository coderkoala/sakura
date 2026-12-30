# This computer

## Is it all right?

```bash
sakura machine                            # what is wrong, what changed, when a disk will be full
sakura status                             # memory, disks, graphics card
sakura up                                 # after a start: is everything there
```

`?checkup` gives a verdict, at most five findings and one next step. `?log nginx` or `?log FILE` says what a log complains about. Or
ask: "is anything wrong here", "what is using port 8080", "which app uses the most memory".

```bash
sakura machine network                    # connection, router, names or provider: where the trouble is
sakura machine updates                    # what waits, what is about security, whether a restart is due
sakura machine clean                      # what takes room, and what would clear it; deletes nothing
sakura machine clear pip                  # clears one of them, after your yes
sakura machine keys                       # age and end of SSH and GPG keys
sakura machine timers                     # timers and containers
sakura machine container shop-db          # why it stopped, what its log complains about; --restart asks first
sakura machine servers                    # programs you started that still listen
sakura machine heat                       # how warm it got each day
sakura machine cert example.org           # when a certificate ends; connects to that site
sakura sites                              # the same for all your `site` records
```

The forecast for full disks needs three readings over at least two days. Each `sakura machine` takes one.

## Settings

```bash
sakura do sound.set_volume --args '{"percent": 40}'
sakura do screen.set_brightness --args '{"percent": 50}'
sakura do power.set_profile --args '{"profile": "power-saver"}'
sakura do battery.status
sakura do temperature.now
sakura do packages.owner --args '{"path": "/usr/bin/ls"}'
```

Or in words: "mute the sound", "set the volume to 40". `sakura capabilities sound` shows what there is.

## Backups

Sakura does not make backups. It tells you when yours are too old or cannot be read.

```bash
sakura records add backup Laptop path=/mnt/disk/backup days=2
sakura backups                            # how old each one is
sakura backups prove Laptop               # opens the newest one and reads it through
```

`?backup FILE` checks one file: ZIP, TAR, SQLite and Sakura's own exports. Reading a backup is not the same as restoring it. Try that, too.

## Your phone

Sakura reaches your phone with KDE Connect, inside your own network and without a service in between. Pair the phone in KDE Connect
first.

```bash
sakura phone                              # which devices are paired
sakura phone use "My phone"               # alerts may go there; sakura phone off ends it
sakura remind "call home" in 20m --phone
sakura send photo.jpg phone
sakura phone inbox ~/Phone                # what the phone shares into this folder is taken in
sakura phone buttons                      # what to enter in KDE Connect for Done, Later, What is next
sakura board Shopping --add milk --send   # a shared list; what is ticked on the phone comes back
```

An alert that does not reach the phone is kept and told later, for at most 12 hours. This has been tried between two copies
of KDE Connect, and not yet with a real phone.

## On the desktop

```bash
sakura tray on                            # an icon: what is next, a note, quiet
sakura clip                               # what the copied text is good for
sakura clip on                            # offer that after each copy; off ends it
sakura say "Dinner is ready"
sakura hotkey --instructions              # how to open the question window with a key
```

The clipboard watcher skips what password managers mark as secret, and stores nothing.

### Windows, screenshots and radios

```bash
sakura do windows.list
sakura do windows.arrange --args '{"action":"show","program":"firefox"}'    # show, minimize, maximize or restore
sakura do screen.shot                     # into Pictures/Screenshots
sakura do radio.status                    # Wi-Fi, Bluetooth and its devices
sakura do radio.device --args '{"device":"JBL","connect":true}'             # one that is already paired
```

Windows need KDE Plasma. Sakura sees which programs have a window, not the titles.

### Importing files

```bash
sakura do money.import                    # the newest .csv in Downloads: what was spent becomes expenses
sakura do money.import --args '{"path":"~/Downloads/bank.csv","leave_out":"transfer, loan"}'
sakura do contacts.import                 # the newest .vcf
sakura do calendar.import                 # the newest .ics
```

You see what will be added first. An expense with the same day and amount, a person with the same name, number or address, and an event that is there already are not added again.
`sakura undo` takes a whole import back. Excel files have to be saved as CSV first.

### Archives and files that are there twice

```bash
sakura do files.unpack                    # the newest zip or tar file in Downloads, into a new folder beside it
sakura do files.pack --args '{"path":"~/Documents/Trip"}'
sakura do files.duplicates                # in Downloads, or give a path
sakura do tidy.duplicates                 # the extra ones go to the trash, one of each stays
```

An archive that wants to write outside its folder, has links or a password in it, or would fill the disk is refused. 7z and rar files are not supported.

### Undo

`sakura undo` takes back the newest change: a reminder, expense, contact, note, record, list or event goes back to how it was, and files go back to where they were. If it was changed again
since then, it stays as it is and Sakura says so. What you delete is not kept for undo.

### The hotkey window

`sakura hotkey --instructions` prints what to enter in the shortcut settings of KDE; Sakura does not change them itself. Type a question and press Enter. The answer
appears in the window, and the conversation is not saved. When something needs your approval, the window shows the exact action, and **Deny** is the default.

### Reading the screen

Off by default. When it is on, the local model can ask to read the active window or the whole screen. Every picture needs its own yes, also when you ask for it yourself.
The text is recognised on this computer, and the picture is deleted right after. It needs KDE's `spectacle` and `tesseract`.

```bash
sakura screen                # off/ask, missing tools or display
sakura screen on             # same as ask; saves [screen] mode = "ask"
sakura screen off
sakura do screen.read --args '{"scope":"active"}'    # asks before capturing
```

## Is Sakura itself all right?

```bash
sakura self-health                        # is the timer alive, did reminders really arrive
sakura health                             # installation, storage, models, tools
sakura logs keep 90                       # delete technical logs after 90 days; off keeps them
```

`self-health` looks for silent failures: a reminder that was due and never shown, a job that hangs, a worker that was not seen
for three minutes. It exits with 1 when something is red.
