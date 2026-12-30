# Talking with Sakura

Say what you want instead of typing it, and let Sakura answer with a voice if you like. Everything happens on this computer: no sound and no text
goes to a service, and no sound is written to the disk.

## Set it up once

```bash
bash scripts/install-voice.sh             # in Sakura's folder; 900 MB to download, 1.2 GB on the disk
```

It needs `curl`, `uv`, `bubblewrap` and a microphone. While Sakura listens it uses about 1.5 GB of memory. Speech is understood in English; answers in
Nepali are read by a Nepali voice.

## Have a conversation

```bash
sakura talk --try                         # read six sentences aloud and see what she hears; nothing is carried out or kept
sakura talk                               # until you say "goodbye", or two minutes of silence
sakura talk --once                        # one question and its answer
sakura talk --aloud                       # with a voice this time; --silent for writing only
```

Alarms and reminders need `sakura jobs on` once; she offers it when it is missing. A television may talk in the room: she follows the voice that is near, and a voice
that is much quieter than yours counts for nothing in a conversation.

Speak when you hear the two soft tones. Sakura lowers its voice while you talk over it. You may take a breath in the middle of a sentence.

| Say | What happens |
| --- | --- |
| "Stop" | Sakura stops speaking, or gives up what it is working on |
| "Sakura, ..." while it speaks | it stops and does the new thing. In a conversation the name is not needed |
| "Say that again" | the last answer once more |
| "Go on" | the rest of a long answer. All of it is on the screen too |
| "Goodbye", "That's all" | the conversation ends |

For a key that starts it, add a shortcut with the command `sakura talk --once` in the shortcut settings of your desktop. What was heard and answered
then appears as pop-ups.

## At once, without a question

A few things run as soon as you say them, like a key on the keyboard. Each is harmless and taken back by saying the opposite:

- "Play some music", "Play Yellow by Coldplay", "Play the album Parachutes": songs from your music folder, in your music player
- "Play half an hour of music", "Coldplay for 40 minutes": your own songs, as many as fit. When it is quiet, the time is up
- "Pause the music", "Next song", "Resume the music": whatever plays in a browser or a player
- "Turn it up", "Turn the volume down to 30 percent", "Mute the sound"
- "Lock the screen", "Take a screenshot"
- "Read what I copied", "Translate what I copied", "Copy that". Each look at the clipboard needs a yes on the screen, and she never reads what a password manager marked as secret
- "Turn on the news feed", then "What is the news?"
- "Open YouTube", "search YouTube for lo-fi music" or "show me Thamel on the map": it opens in your browser. Only your own words do this, for well-known sites, and as a request of its own
- "Write a mail to Ram that I am late", then "Open the draft": it opens in your mail program, and you press Send
- "What does the insurance file say?", "Summarise the newest PDF in my downloads"
- "Schedule gym every Monday and Thursday at seven am", then "Cancel the next gym" or "Cancel gym for good"
- "Remind me to pay rent on the first of every month at nine in the morning", "Remind me every weekday at 9 am to stretch"
- "Turn on do not disturb for 45 minutes", "Turn off do not disturb"
- "How much time is left on the timer?", "What can you do?"
- "Open Firefox", "Switch to the Firefox window", "Minimize this window" (windows need KDE Plasma)
- "Start a 25 minute focus session", "I'm starting to work on the report", "how long is left?", "I'm done working". The minutes are noted
- "I drank two glasses of water", "I ran 5 km", then "how much water did I drink today?"
- "Asha's number is 984 123 4567", "the electricity bill of 2300 rupees is due on January 10th", "I paid the electricity bill"
- "How do you say where is the hospital in Nepali?": the Nepali voice says it
- "My name is Kiran": she keeps it after a yes, and signs letters with it
- A question instead of a yes: she answers it, and then asks once more what was still open
- "Remember that the spare key is with Hari", then "who has the spare key?"
- "I took two paracetamols", "when did I last take a paracetamol?"
- "Water the plants every three days", "I watered the plants", "when do I have to water them again?"
- "No, it's spelled K-I-R-A-N", "her name is spelled S-U-N-I-T-A": for a name that was heard wrong
- "How many days until Dashain?", "read my last note"
- "Search the web for momo recipes": the results open in your browser
- "Why is there no sound?", "play the sound through the headphones"
- Two small things in one sentence: "add milk to my shopping list and remind me to buy it at six"
- "Set a timer for ten minutes". It rings like a reminder, to the second

This holds only for these plain words. "Pause the music at ten" goes to the model, which asks you before it does anything.

- "Remind me in twenty minutes to take the rice off the stove", "Remind me to call Ram tomorrow at 5 pm", "Remind me every morning at eight to take my medicine"
- "Wake me up at six", "Set an alarm for 7 pm". While it rings: "Stop", "Turn it off", "Five more minutes" or "Snooze", without her name and on a locked screen too
- "I spent four hundred and fifty rupees on lunch"
- "Add milk, eggs and bread to my shopping list"
- "Remind me to take my medicine every eight hours for five days", or "until Friday". She says when it comes for the last time
- "My son is choking": she says at once to call an ambulance and what to do until it comes. It works without the language model. It is what first aid courses teach, for thirteen dangers, and no doctor
- "Undo that", within ten minutes, for a reminder, expense, contact, note, list or event

Sakura says what it understood. If it is not sure, for example about "at seven", the model takes over and asks for a yes.

### Shutting down

"Shut down the computer" and "Restart the computer" are confirmed on the screen and happen a minute later. "Cancel the shutdown" stops it at once.

### The alarm

It rings beside a pop-up until you press a button or say "stop the alarm", for at most five minutes, and again ten minutes later until you press Done. It starts softly and gets louder.
A volume below 60% is raised while it rings and put back afterwards. The computer has to be on and awake: Sakura cannot wake it from sleep. The sound comes from the current output, so
unplug headphones. A timer or quiet time does not hold it back.

## With a yes

"Import my bank statement", "Import the contacts file I downloaded" and "Import the calendar file" take the newest such file in Downloads. See [Importing files](this-computer.md#importing-files).


Turning Wi-Fi or Bluetooth on or off and connecting a paired Bluetooth device ("Connect to my JBL speaker") can be approved by voice. Closing a window is decided on the screen,
because it cannot be taken back.

## Hands free

Off until you switch it on:

```bash
sakura listen on                          # also after the next login
sakura listen                             # is the microphone on, and what is set
sakura listen off
```

Say "Hey Sakura" (Saa-ku-ra) and what you want, in one go or after a short pause: "Hey Sakura, what is due this week?" To tell whether it was called, Sakura turns
speech in the room into text on this computer. What does not begin with its name is dropped at once: it is not shown, not kept and not in any log. While the
screen is locked, nobody gets an answer. The [tray icon](this-computer.md#on-the-desktop) shows that the microphone is on, and can switch it off.

## The voice

```bash
sakura listen set reply on                # read answers out
sakura listen set reminders on            # read reminders out, beside their pop-up
sakura listen set voice emma              # or bella, nicole, sarah, sky, isabella
sakura listen set speed fast              # slow, normal, fast
sakura listen set name jarvis             # what you call it
sakura say "Dinner is ready"              # read any text out
```

"Say it slower" repeats the last answer slowly, once; the setting stays as it is.

By voice: "speak slower", "speak normally", "use another voice", "use Emma's voice", "read my reminders out loud", "stop reading my reminders out loud". With reminders on, what
Sakura shows every day ("every morning at eight tell me my tasks") is read out too, except while the screen is locked. `reply` is only changed here, because a spoken yes counts with it.

Long answers are cut after a few sentences, and tables, links and folders are left for the screen. A reminder that looks private is announced without its words.

## What a spoken yes can do

What you say goes the same way as what you type: the same checks, approvals and log.

- **A change on this computer that can be undone** can be approved by voice. Sakura reads out exactly what it will do, with every value, and asks "Shall I?". The ID of an event or reminder that it names is only on the screen.
  The same holds for several such changes at once, when each of
  them can be undone. Only a plain "yes", "go ahead" or the like counts. "Yes, but at ten" does not: Sakura changes that
  and asks again. "What?" repeats the question.
- **Everything else is decided on the screen:** what cannot be undone, commands, mail, other computers, and anything too long to read out. A video or a guest can say
  yes too. Without a voice (`reply` off), every approval is on the screen.

Sakura may mishear you. Look at the pop-up or listen to what it reads out, above all for names and numbers.

## When it does not work

| What you see | What to do |
| --- | --- |
| "the program for speech is not installed" | run `bash scripts/install-voice.sh` |
| It does not hear you | choose the right microphone in the sound settings of the desktop, and look at its level |
| It answers itself | Sakura takes its own voice out of the microphone, which needs PipeWire with `pactl`. Without that, use headphones |
| It answers a video | give it another name: `sakura listen set name ...` |
| The first answer takes long | the model is being loaded; Sakura says "One moment" |
| "The language model is not running" | when Sakura could start it, wait: your question is answered without asking again. Otherwise see [Models](../models.md); plain requests work without one |

If you only have a recording, see [voice memos](notes-and-documents.md#voice).
