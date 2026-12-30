# Changelog

## Unreleased

- New: whole libraries for the time without internet, in the same search as the manuals: Wikipedia, medicine, travel, repair, cooking (`sakura reference add travel`). "Do I have to tip in Berlin?" is answered from there, with its source. When somebody is hurt, the answer begins with calling for help. In a spoken or typed conversation Sakura looks there by herself before the model answers, and says so.
- New: Sakura draws pictures from words, on this computer (`sakura paint`, or "make me a picture of a lighthouse in a storm"). Set up once with `scripts/install-paint.sh`, 6.6 GB. The language model keeps answering meanwhile on a computer with two graphics chips. "Now make it night" draws the last one again: the scene stays, and figures come out alike.
- When somebody may be in danger ("my son is choking", "she's not breathing", "somebody drank bleach"), Sakura says at once to call an ambulance and what to do until it comes, to the end and without the language model. The number is told where it is known: Nepal 102, most of Europe 112, and some more.
- "Remind me when I leave the house to take the umbrella": Sakura says that she cannot tell when that is, and asks for a time. It was answered with the weather.
- Windows by the name of their program, at once: "switch to the terminal", "minimize Firefox", "bring back the file manager", "make this full screen". Before, it had to be "the Firefox window", and "terminal" was no program. "Close Firefox" and "shut down the computer at eleven" ask first, on the screen as before.
- "Which apps are open" needs no model.
- "What time is it in India", "in Boston", "in Pokhara" and "in Germany" are answered. Before, only the names of zones were known, and the answer was "unknown time zone". A country with several times asks for a city.
- Fixed: "what day is it in Tokyo" and "what time is it in the US" gave the time here.
- "What time is it in ten minutes" is worked out.
- One reminder by its name needs no model any more: "remind me about the gas bill on the fifth", "when is the gas bill reminder", "change the gas reminder to the sixth", "stop reminding me to stretch". "Snooze that for ten minutes" and "remind me again in an hour" are about the reminder that came within the last hour.
- "I meditated today" and "how often did I meditate this week". "Hari's email is hari at example dot org" goes into the contacts, also when it is spoken.
- Sums and dates are worked out exactly, without the language model: "half of 750", "15 plus 27 minus 3", "split 3400 between four people", "the tip on 1200 at ten percent", "how many days between January 1 and March 15", "what day is March 15".
- "What time is sunset" is calculated here, for 22 towns of Nepal, also without the internet. The language model needed a minute and a half for it.
- Questions about what is kept are looked up at once: "how much do I owe", "how much did I spend yesterday", "what time is my lunch on Friday", "is milk on the shopping list", "do we need anything from the store".
- "I need batteries" and "get some onions" go on the shopping list. "How long on the pasta", "add two minutes to the pasta timer", "wake me at 6:45 on weekdays" and "I gave Hari his money back" are understood at once.
- More is done without the language model: "I finished the passport thing", "mark the report as done", "we're out of coffee" (goes on the shopping list), "make a new list called holiday", "I walked 5000 steps", "book the dentist for Thursday at 9 am" (into the calendar), "add Asha Rai, phone ...", "open my downloads", "what day is it tomorrow" and "when is Easter".
- "Clear the shopping list" says so when the list is empty already.
- Who stumbles or corrects themselves is understood at once: "set a timer for ten, no, fifteen minutes", "delete the, the reminder", "on Friday, no wait, Saturday". These went to the language model and took five seconds.
- "Put dentist on Monday at three pm and remind me an hour before" is done at once, both of it. So is "and remind me an hour before" right after an event was entered or moved. That took up to 17 seconds.
- "Can you tell me what I have tomorrow", "is there anything on Sunday" and "remind me tomorrow at ten" need no model. "What time is it in London right now" knows London.
- "Undo that" after several files were moved or renamed puts all of them back, by voice. The answer to a move says where the files are now.
- "I slept badly, only five hours" is noted at once, like "I slept five hours".
- "Take the balloons off" finds "Balloons and decorations" on the list. A text that was reworded ("make it shorter") is saved under the name of what it is.
- What to do comes first when a medical article is looked up: first aid and treatment before history and statistics. "How do I treat a cut" finds wounds.
- A reminder that repeats can have an end: "remind me to take my medicine every eight hours for five days", "ten times", "until Friday". The question tells the last time.
- New: `sakura chat`, the conversation in pi's interface, with every tool that Sakura has. `q` approves, `w` denies, `e` says what to do instead. Looking at this computer needs no yes. When pi or the model cannot start, the built-in conversation opens.
- The keys `q`, `w` and `e` work in the built-in conversation too. `y` and `n` still do.
- New: `sakura reference`, manuals and programming documentation that are kept on this computer and searched without internet or a model.
- New: `code.try`. Sakura runs a short program in an empty sandbox to test an answer before she gives it. In `sakura chat` it is always in sight, so sums over a table come from a program and not from the model's head.
- Sakura begins with a long spoken answer while the model still writes it. A story began after 35 seconds and now begins after 11.
- "Add call the plumber to my to do list" makes a task, and it is on the list that is read out. "I slept seven hours", "I weigh 72 kilos" and "I took my vitamins" are noted at once. A little rest of an answer is said without a "go on".
- "Pause the timer" and "resume the timer". A task moves to another day, or off the to do list, as soon as it is said.
- "Save it" is a yes to a letter. What you tell her past an open question is not lost. No "[Your name]" at the end of a mail.
- Converting a picture, sound or film to a new file takes a spoken yes, and undo takes it back. Writing over a file still needs the screen.
- New: `files.copy`, `files.to_pdf` (LibreOffice, sealed off from the network) and `files.size`. These went through the shell before.
- "Put the ingredients on my shopping list" takes every line of the recipe. "Move my meeting with Ram an hour later" and "next Tuesday", where it is plain, need no model.
- A file whose name is plain is found without the model: "copy the household spreadsheet to my downloads", "convert the budget file to PDF", "how big is it". She names the file and asks.
- "Every morning at eight tell me the weather and my appointments" is set up at once, and "stop telling me the weather every morning" ends it (`time.every`, `time.not_every`). A rule that shows a single sentence no longer shows each letter on a line of its own.
- "Speak slower", "use another voice" and "read my reminders out loud" work by voice (`voice.set`), at once and with "undo that". What is shown every day is then read out too, one after the other, but not while the screen is locked.
- "What do you show me every morning?" is looked up (`time.each_day`) and no longer guessed from the conversation.
- After a pause, a question that needs no language model ("what is due this week?") no longer waits up to 20 seconds for the model to load.
- Names from your contacts are heard much better: "call Asha" was "call a shower". The recogniser favours them, on this computer only.
- "Remind me at six to buy milk" without a.m. or p.m. is set at once, for the next six o'clock of a waking day. She says the time back.
- Told in passing, kept at once: "Asha's number is 984 123 4567", "her birthday is on March 12th", "the electricity bill of 2300 rupees is due on January 10th", "I paid the electricity bill". A name that is new is asked for first.
- "Remind me every month on the 5th to pay the rent" is set at once, for nine in the morning unless you say when.
- A list for a dish gets all of its things in one go, and nothing is ticked off a list on which it is not. Sakura's own practice questions are no longer taken for your files.
- "Start a new note about the garden" asks what to write, and "add that the gate is broken" goes with it. Before, the first sentence for the note was lost. "Read me the garden note" reads all of it.
- After the reminders were read, "delete all of them" and "turn off the first one" are asked about at once. "How much does he still owe me?" knows who was meant. "Good night" ends the conversation.
- While the language model works for another program, Sakura says so instead of "One moment" and minutes of silence. An offer to switch on what wakes her is no longer dropped because something else was said.
- Names in several appointments and towns in a trip are put right when they were heard a little differently: "a shah" is Asha from your contacts, "Pakara" is Pokhara. "Read me the latest news" looks at the news feed.
- "Put the report at nine, the gym at twelve and groceries at five in my calendar tomorrow" makes all three at once (it was one of them, after 11 seconds), and one "undo that" takes them back. "I'm going to Pokhara from the fifth to the ninth of January" is kept as a trip at once.
- Fixed: after one change in the calendar was taken back, the one before it could not be. The file came back with other line ends and looked changed.
- "I only have time in the afternoon", said while a plan waits for a yes, changes the plan. Before, she asked "Yes, or no?" and then made the plan for the morning. What is still open is no longer told as declined.
- "I worked three hours on the report", "how many hours did I work this week?", "what's on my screen?" and "it's too loud" need no model. "Who won the world cup in 2022?" is answered with the web off, too.
- After an answer with files, "open the last one", "how big is the second one" and "copy the first one to my documents" need no model. "What did I download last?" names the file and its time once, not the name twice.
- "Cancel the washing one" ends that timer, and "goodbye" ends the conversation also while "Shall I?" is open.
- "I need to call the plumber, the dentist and my sister" makes three tasks at once, and "I called the dentist" ticks one off.
- "Which of my files did I change today?" is looked up at once in Downloads, Desktop, Documents and Pictures (the model took 42 seconds and did not know). "I called the dentist" while "Shall I?" is open is kept, and she says that it comes next.
- "How long until my flight on the ninth of January at six in the morning?" is worked out at once (it took the model 33 seconds), and "remind me three hours before that" knows what is meant.
- When a part of a sum was not heard ("2,300" as "300"), nothing is noted without asking. "How many grams are in three ounces?" is worked out at once.
- "Say it slower" repeats the last answer slowly instead of changing the setting. "What did I spend the most on this month?", "I paid the electricity bill today, 2300 rupees" and "read me my whole day tomorrow" need no model.
- Who says "I'm tired" or "I feel sad" gets a kind answer, not a demand for a number. "What can you not do?" is answered with what is true, not with what the model believes.
- "Remember that the spare key is with Hari" is asked about at once, without the model. One lost connection to a model that runs is tried again and not told as "not running".
- While "Shall I?" is open, "give me a recipe", "tell Asha …" and "move it to Wednesday" are understood as requests. Before, they were lost.
- "I took a paracetamol" is noted with its time, and "when did I last take a paracetamol?" says when and how many today. What was taken once is no longer due every day; a medicine that was added as such still is.
- Who asks a question instead of answering "Shall I?" gets the answer, and then she comes back to what she had asked, once. A fault in an instant answer no longer ends the conversation.
- With the first chore she offers to tell you every morning what is due.
- Chores: "water the plants every three days", "I watered the plants", "when do I have to water them again?" are kept and answered at once. "By March" is before March begins.
- A name that was heard wrong is spelled: "no, it's spelled K-I-R-A-N", "her name is spelled S-U-N-I-T-A". Letters are heard right where a name is not.
- "How many days until Dashain?" and "when is Holi?" are answered from the calendar at once, not from the model's memory. "Read my last note" too.
- "My name is Kiran" is kept after one yes, without waiting for the model, and "search the web for …" opens the results in the browser when Sakura may not search herself.
- "Cancel the dentist" cancels the dentist, also while she asks about a reminder for it. "I went for a run" is noted at once. The gaps of a letter, such as "[Your address]", are not read out.
- "How do you say thank you in Nepali?" is answered from a list of common phrases, and the Nepali voice says it, also in the middle of an English answer. Before, the model made some of them up.
- "Why is there no sound?" looks at the volume, the outputs and what plays (`sound.why`), and "play the sound through the headphones" changes the output (`sound.output`).
- "I drank two glasses of water", "I ran 5 km", "how much water did I drink today?": counted at once.
- The work timer by voice: "start a 25 minute focus session", "I'm starting to work on the report", "how long is left?", "I'm done working" (`focus.start`, `focus.stop`).
- Two small things in one sentence are done at once: "add milk to my shopping list and remind me to buy it at six". "Undo that" takes back both.
- A reminder "on the first" comes on the first of the coming month. "Call Ram on January 5th at 4 pm", "Friday at 5 pm" and "next week at 5 pm" were set for today, with the day in the title.
- "Read it to me", while Sakura waits for a yes, reads it once more. A "yes" after "say go on, and I read it" reads on. "Who is it to?" is answered without a pause.
- Ctrl-C always stops the waiting for piped text. It could be lost in one unlucky moment.
- "Am I free tomorrow afternoon", "am I free on Friday at three" and "when am I free on Thursday" are answered at once, for exactly that time.
- "Flip a coin", "roll two dice" and "pick a number between one and ten" are really drawn. The model used to make one up.
- "Whose birthday is next" also names one that is months away. "Is my battery okay" and "what are the biggest files in my downloads folder" need no model.
- "Read me my notes" is answered at once.
- What you declined is not proposed again a moment later, when you already ask for something else.
- "Change my alarm to seven", "turn off my alarm", "book an hour for the gym tomorrow at six pm" and "make it half an hour longer" are understood without the model. Switching an alarm off is still asked about.
- "Cancel yoga", when yoga comes every week, asks whether only the next time or every time is meant.
- "Move the dentist to Friday at ten" is done at once when exactly one event or reminder fits and the time is clear. Sakura says what she did, and "undo that" takes it back. "Cancel the bank reminder" is asked about at once, without waiting for the model.
- "No, at four", right after an appointment was entered or something was moved, corrects it at once.
- "Yoga every Monday at seven in the morning" is entered in the calendar at once, with all its times. When several fit, or an event repeats, she asks as before.
- "Read me the latest email" and "do I have any new mail" are answered at once, also when no mail was brought in yet.
- Hourly reminders can keep to days as well: "every hour on weekdays between nine and five".
- Reminders and events can come every 2 hours, every other day, every 2 weeks or every 3 months. Before, "every two hours" was offered as every hour. Hourly ones can keep to hours of the day: "every hour between nine and five".
- When you are speaking, "write me a packing list" is answered right away instead of being written into a file first, which was silent for half a minute and then needed a yes at the screen. "Save that as a file" keeps the answer that was just given, word for word, in Documents; "undo that" takes it away again. "Put that on my shopping list" takes over every line of a list she just gave.
- A poem or another text that was asked for is no longer introduced with "Nothing was changed just now".
- "Record a voice memo": Sakura writes down what you say until "that's all" and keeps it with your voice memos. "Never mind" throws it away, "undo that" takes it back. Only the words are kept, not the sound.
- "Start dictation": what you say is written sentence by sentence into the window in front, until "that's all".
- "Take a photo with the webcam" takes one picture and keeps it in Pictures, Camera. It needs `ffmpeg`.
- Keys by voice, in the window in front: "scroll down", "next tab", "go to the top", "reload the page", and "type ..." writes down what you say. The desktop asks once whether that is allowed. It works only on your own words, never for the language model, and there is no Enter key: sending or running what was written stays with your hand. It needs `python3-gi` and a desktop with the remote control portal, such as KDE Plasma.
- A stopwatch: "start a stopwatch", "how long has the stopwatch been running", "stop the stopwatch". There was none before, and the language model made up a time.
- An appointment that is said plainly ("put lunch with Asha in my calendar tomorrow at one", "dentist on 21 January at ten thirty") is entered at once, without the language model and without a question. Sakura says the day and the time and names what is there already, and "undo that" takes it back. Anything less plain is asked about as before.
- Fixed: "dentist on 21 January", said in December, was entered in the January that is over. A date without a year is the coming one now, unless it is told as something past.
- A short "stop" that the recogniser writes as "start then" or "stapen" still stops Sakura while she speaks or thinks.
- "Twenty five thousand" and "three fifty" are written down as $25,000 and $3.50. They are noted as rupees, with the offer to correct it. "Remind me the day after tomorrow at eight" is set at once.
- Times as they are spoken: the recogniser writes "six thirty" as 6.30 and "tomorrow" sometimes as to-morrow, and both sent an alarm to the language model. "Half past seven", "quarter to eight" and "in an hour and a half" are understood at once too.
- "I paid twelve hundred for electricity" is written down by the recogniser as $1,200, just like twelve hundred dollars. Sakura notes rupees, says so, and offers to correct it.
- "Do I have an alarm set?" names alarms only, and at once.
- Fixed: "remind me to call the bank at three tomorrow" was set for nine, with the text "Call the bank at three". Now it is three in the afternoon. "At seven tomorrow" could be either, so the model asks or decides.
- An event can get another length, place or title: "make it two hours long", "add that it's at the Himalayan Cafe" (`calendar.move`).
- Without the language model: "make it seven" right after an alarm or a reminder, "add five minutes" and "stop the timer".
- Fixed: "cancel the alarm", said while Sakura asked whether to move it, was taken for a no to moving it. She said "Okay, I won't do that", and the alarm stayed. Now it is cancelled, after its own question.
- "I have a headache" can be noted without a number from 1 to 10. "Set an alarm for six thirty tomorrow" is set at once.
- Lists by voice: "start a shopping list with milk, bread and eggs", "remove the bread" and "clear the list" work at once, without a question for each thing. "Undo that" brings a cleared list back.
- "Mute" and "unmute" work at once, also while a question is open.
- "How much space is left on my disk?" names each disk once and leaves out the memory and the graphics card.
- Fixed: for "I paid the rent on Friday" Sakura told the model the date of the coming Friday. Now it is the one that is over.
- A letter or mail in your name is sent back to the model when it says that you did something which you never mentioned, such as "I have already checked the thermostat" or "I have enclosed my passbook".
- "Make the text on the screen bigger" or "smaller", on KDE: everything on the main screen grows or shrinks by 25 points (`screen.set_size`).
- "Make it shorter" for a text file that Sakura wrote replaces it, and "undo that" brings the old text back. A file that somebody else wrote or changed is never overwritten.
- "Turn on dark mode" and "light mode", on KDE (`screen.set_theme`).
- While a question is open, "print it", "close it", "make the text bigger" and "I went running for thirty minutes" are no longer lost. An error while something is heard can no longer end the listening.
- The first spoken question after a break comes about ten seconds sooner: the model server keeps the fixed prompt in a file (about 330 MB) instead of reading it anew. To switch it on after an update: `sakura models service install`, then `sakura models service restart`.
- Fixed: a sleeping model never woke while somebody was still speaking, only with the question itself. An error in that was swallowed.
- Tasks by voice: "I need to renew my passport by the end of January" is noted at once, and "I've renewed my passport" ticks it off. "I need to call the dentist", without a day, takes one yes. "What do I still have to do?" is answered at once.
- Fixed: an answer such as "No printer is set up on this computer" lost that sentence when it was read out, because it looked like a claim that something was done.
- What the model adds of its own to a note ("Owner's task, noted Monday") is left out. The model is warmed up with the rules for speech, so the first spoken question takes about a second less.
- Faster: more questions of every day are answered at once, without the language model: "what do I have on Tuesday the twelfth", "do I owe anyone anything", "who owes me money", "what time is it in London when it's nine in the evening here",
  "how much have I spent this week", "when is my alarm", "when is the next holiday", "what's the date in Nepali" and "how many days until the fifteenth of January".
- Fixed: "undo that" by voice could take back something from an earlier conversation. When nothing was changed just now, Sakura names the last change and asks first.
- An event that repeats can be moved from now on: "move yoga to seven from now on". The earlier times stay. The question says whether one time or every later time is meant.
- Timers have names: "set a timer for ten minutes for the rice", "another one for the eggs", "how long does the rice still need?".
- Without the language model: "take the onions off again", "got the bread", "Bikash paid me back", "I owe Asha 350 for the cinema".
- New: note your sleep and mood by voice or in the chat (`wellbeing.add`), and hear about your sleep in one sentence. The first dose of a new medicine is noted in one step.
- "And remind me an hour before it", said while a question is open, belongs to that question. "Cancel it", right after an appointment was made, is about that appointment.
- Fixed: a file is found by its name also when the words of the question stand in other files. Converting a time without a second place gave the same time back. "The difference between a virus and bacteria" was taken for two files.
- Voice: when Sakura is called by name alone, a request that begins over her "Yes?" is not lost, and her "Yes?" is no part of it. Her name is heard in more forms over music, and a song is less often taken for the request.
- The install instructions leave out the history of the old engine: 3 MB to download instead of 300.

## 2.0.0-rc.2 (28 December 2026)

- The install instructions name one fixed version. All downloads of the setup scripts and the actions of the CI are pinned to an exact version.

- [Talk with Sakura](docs/guide/talking.md): `sakura talk` for a conversation, `sakura listen on` for "Hey Sakura", with answers and reminders read out if you like.
  Speech is recognised and made on this computer, in a program without a network. Needs `scripts/install-voice.sh` once.
- New: import a bank statement (`money.import`), contacts (`contacts.import`) and calendar files (`calendar.import`).
- New: undo also takes back reminders, expenses, contacts, notes, records and lists. Before, it knew only files and the calendar, and "undo that" offered an older change.
- New: reminders that come every hour, day or week: "Remind me every morning at eight to take my medicine".
- New: correct an expense (`money.correct`, "sorry, that was four hundred") or take it out (`money.forget`).
- Fixed: several things in one request failed when a value had a space in it, such as "Lunch with Sita". Two expenses in one sentence were noted as one.
- Fixed: a program for speech that ended while it started was sometimes taken as ready.
- New: read what you copied, after a yes each time, and copy a text (`screen.copied`, `screen.copy`).
- New: ask what a document says, or for a summary: text, PDF, Word and EPUB (`files.read`).
- Quicker answers: the tools of every day are in the fixed part of the prompt when the model has 16,000 tokens of context or more, so that no second round is needed to look for them.
- Fixed: temperatures of the processor and of disks were never read on Linux, and so never warned about. "How warm is my processor?" now has an answer.
- An event can be named with its day ("the lunch with Sita on Friday"), "the grocery list" is the shopping list, and a short list is read out in one go.
- Spelling a word is done letter by letter by Sakura and not by the model. "Copy that" copies the last answer. A question for a yes no longer reads out the ID of an event or a reminder that it names.
- New: skip or move one time of a reminder that repeats ("skip tomorrow's stretch"). The question for a yes says whether one time or every time is meant.
- Fixed: a reminder that was moved to a time without a day ("make it nine") went to today. It stays on its own day now.
- New: cancel every reminder about something at once ("stop reminding me to run"), at most five, each named in the question.
- By voice, a language model that is not running is started and waited for, and the question is answered without asking again. One that is asleep is woken while you speak. When there is none, Sakura says so and what still works.
- By voice, say how it should be instead when Sakura asks for a yes: "no, at ten", "yes, but on Saturday". It is a no, and she asks again with the change. "What?" repeats the question, and a no with something unclear after it is asked about: "How should it be?" A plain "no" right after a reminder, an expense or a list entry takes it back.
- Fixed: approving a new checklist or packing list crashed, in the chat as well as by voice. A step can be ticked off by its words ("tick off the socks").
- Reminders with the same words can be told apart by their day ("move Thursday's haircut reminder"). A fault in one spoken answer no longer ends the conversation.
- The questions for a yes are shorter by voice: a day, a time or a switch that the sentence already names is not read out a second time, and a file in your home folder is "a.txt in Documents".
- Fixed: the spoken question for joining PDFs read the files out garbled. They are now named one after the other, in their order.
- Fixed: a value was left out of a spoken question when it only happened to be part of another one, such as 10 in "10:00".
- Changing or deleting a calendar event names its day instead of its ID, and tidying a repository names the branches that go.
- Fixed: a window whose program has a hyphen in its name, such as google-chrome, could not be shown, minimized or closed.
- Fixed: an alarm stayed silent when `systemd-run` was missing or failed, and when its pop-up could not be shown. It rings now.
- A ringing alarm ends with "stop" or "turn it off", and "five more minutes" or "snooze" puts it off, without her name and on a locked screen.
- Fixed: a timer or a reminder "in five minutes" could come up to a minute late. It comes to the second.
- Fixed: a new request that came while Sakura waited for a spoken yes was lost. She leaves the first thing undone and does what was asked.
- Sakura understands you while a television or a radio talks: the voice that is near is told from the quieter one by its loudness. In a conversation, a voice that is much quieter than yours is no request and no yes.
- New: `sakura jobs on` switches on what makes reminders and alarms come, in one step. When it is missing, Sakura says so whenever a reminder is set, and by voice she offers to switch it on. Before, she promised an alarm that would never ring.
- New: questions of every day are answered without a model, also by voice: "What do I have tomorrow?", "Am I free on Friday?", "What's Asha's number?", "When is the internet bill due?", "What do I need to buy?".
- Fixed: "What is coming up?" left out reminders, and what is late. Both are there now.
- Fixed: read aloud, a telephone number came as "nine billion ..." and 08:00 as "eight hundred". Numbers come digit by digit now, and times as "8 AM".
- Fixed: "I lent Ram five thousand" could be written down as your debt. The question now says who owes whom, and a title that says the opposite is refused.
- By voice: "No wait, it was 3200" and "Actually it got moved to four" instead of a yes are taken as the correction. Another question instead of a yes is answered. "What's on my to do list?" names tasks and what is open on lists.
- Fixed: a task or any other record takes a note, so "renew my licence before the tenth" is saved. A medicine takes "500 mg, three times a day for a week". A mail to somebody without a known address is drafted, and you fill the address in.
- By voice: a week is told to its end, and free days in a row are named together.
- Fixed: said in December, a trip "from the tenth of January" could be kept for last January, and the question left the year out. The coming one is taken, and a day more than half a year away is said with its year.
- Fewer refusals before a record is saved: other names for its fields are understood, and remarks that only repeat it are left out.
- New: move a file into another folder, make a folder, and write a new text file (`files.move`, `files.folder`, `files.write`). All three can be asked for and approved by voice, and undone.
- New: the page you have reached in a book ("I read twenty pages of Sapiens"), and trips are named with the calendar.
- Fixed: undoing the new name of a folder worked, but was reported as failed. "Where is ..." says the folder aloud, and no longer nothing when the word stands inside a file.
- New: change a draft that waits (`drafts.change`). "Make it more friendly" no longer leaves two drafts of the same mail.
- "Take a note that ..." always makes a note, and "actually, make that fifteen" sets the timer again without a question.
- Fixed: what was answered without the model (the sound, a timer, a program, a screenshot) was not part of the conversation, so "make it ten more" was not understood.
- Fixed: a changed draft could not be undone, and when a change could not be kept for undo, "undo that" took back the one before it.
- New: print a PDF, a text or a picture on your usual printer (`files.print`).
- Talking: a correction said while she still thinks ("no, it was six thousand") is heard, a new request waits its turn, a yes that comes before the end of the question leads to a short second one, and a no closes what waits on the screen.
- Fixed: PDFs could not be merged where qpdf is installed, because a harmless warning counted as a broken file, and the refusal itself ended in an error.
- New: spreadsheets (`.xlsx`, `.ods`) and LibreOffice texts (`.odt`) are read, indexed and compared. "What was the food in my household table in November?" is answered from the file.
- When the records and notes do not know something, files with a fitting name are looked at: "How much is my rent?" finds the rental contract.
- Faster: with a question about something of yours ("how much is my rent?") the model is told at once which of your files have a fitting name. In a large home folder such files were not found at all.
- A shell command that only moves files is no longer asked for: the tools do it, which can be undone and approved by voice. In a plan, a folder is shown with its full path.
- New: something harmless later (`time.later`, `time.not_later`): "lock the screen in five minutes", "stop the music in half an hour". It is left out when the computer was asleep at that time.
- New: a shutdown in so many minutes.
- New: reminders and alarms on some weekdays only, and other days for one that is set: "not on Friday though".
- By voice, a mail is read out in full before the yes, also together with the meeting it is about. Both needed the screen before.
- A meeting that is in the calendar already is not entered a second time by the model.
- Faster: the date of "next Friday" is worked out by Sakura and not by the model, and a mail that names another day than its meeting is sent back to the model.
- Without the model: "open the calculator" or "open the browser" (by what a program is for), "turn the brightness down a bit", "what's fifteen percent of 2400?".
- Slips of the speech recognition that can only mean one thing are put right ("to morrow", "look the screen", "400 and 60 rupees").
- New: `sakura talk --try` to check the microphone and your voice: read six sentences aloud and see what arrives.
- New: "open YouTube", "search YouTube for ..." and "show me Thamel on the map" open in your browser (`programs.site`). Only on your own words and for well-known sites: no model can do it.
- `files.pack` puts several files or folders into one zip.
- Voice: "can you, uh, set a timer for, let's say, ten minutes" is a timer at once. "Take the rice off again" or "and milk too", said to a question, changes the request; it was passed over.
- Voice: "I lent Bikash 500 rupees" and "he gave me back 200" are noted at once, and "undo that" takes them back. "Can you ...?" and "a little" work for the quick requests too.
- Voice: nothing that is said while she thinks or asks is lost, also not the second and third remark. "And one to buy stamps", said over her question, keeps the first part. "How much does Bikash owe me?" is answered at once, and a name that was heard a little differently is still the same person.
- Voice: what you say while she speaks her last word is not lost, and her name counts when her own voice cuts it short. "Where is the spare key?" does not quote her own guide any more.
- Printing says so when the printer is paused or does not answer; it said "the printer has it". New: stop what is not on paper yet (`files.stop_printing`). Two screenshots in one second are two pictures; the second replaced the first.
- Fixed: "cancel that", "no, don't" or "stop" after "restart the computer" was only taken for "be quiet", and the restart came. It keeps the computer on now, without her name and on a locked screen too. After a reminder or an expense "cancel that" takes it back.
- New: "play some music", "play Yellow by Coldplay", "play something by Coldplay" (`player.play`). Songs are found in the music folder by title, singer or album, also when a name was not heard quite right. "Next song" says which one it is.
- Voice: Sakura understands over music. All that the loudspeaker plays is taken out of the microphone, not only her own voice, and music and films get quieter while you speak with her and while she answers. In a call nothing gets quieter. "Stop the music" while a question is open stops the music and leaves the question open.
- Fixed: after a "yes" that came before the end of her question, Sakura was silent for up to 35 seconds. She asks again at once now.
- Voice: hands-free works over loud music. While something else plays, a filter of Sakura's own takes it out of the microphone and leaves your voice as it is, "Hey Sakura" is understood in more forms, and the first words after a while make the music quieter.
- Voice: hands-free, "Hey Sakura" is heard over her own voice while music plays. In a conversation scraps of a song are not taken for a request.
- Fixed: after music was lowered, another player that started meanwhile could stay quiet. Music that begins while Sakura speaks is lowered too.
- New: delete a draft (`drafts.delete`).
- New: events that repeat (every day, week, month or year, or on weekdays such as Monday and Thursday), of which one time can be moved or cancelled. Reminders for every year. Notes can be changed (`memory.change`), and folders opened.
- New: a spoken answer is checked against the log: when it sounds as if something was done and nothing ran, Sakura says "Nothing was changed just now" first.
- New: reminders for every month, and for every weekday, Monday to Friday. Dates in another year are said with the year. One of several events with the same title can be named by its day or time.
- New: headlines from Nepal and the world as feeds (`nepal.news`, `nepal.world_news`), off until you switch them on; feeds can be switched by voice (`nepal.feed`).
- New: open a draft in your mail program, where you press Send (`drafts.open`).
- New: unpack and make archives (`files.unpack`, `files.pack`), and find or clear files that are there twice (`files.duplicates`, `tidy.duplicates`).
- New: shut down or restart in one minute (`power.off`, `power.stay`), sleep (`power.sleep`), do not disturb (`focus.quiet`, `focus.loud`).
- New: a real alarm that rings until it is answered: "Wake me up at six", "Stop the alarm".
- Faster: by voice, one thing that was approved is answered at once, and the usual tools no longer have to be looked up first.
- New: plain requests by voice (a reminder, an expense, a list) are done at once, without the model.
- Fixed: "on Friday" could be put on another day of the week. Weekdays are now worked out by Sakura, and a date that does not fit the day that was said is sent back to the model.
- New: see and arrange windows (`windows.list`, `windows.arrange`, `windows.close`), take a screenshot (`screen.shot`), Wi-Fi and Bluetooth (`radio.status`, `radio.switch`, `radio.device`).
- New: see and control what plays (`player.now`, `player.control`), a little louder or quieter (`sound.step`), lock the screen (`screen.lock`), and "set a timer for ten minutes" by voice.
- A spoken yes approves only what can be undone, after Sakura read out every value. Everything else is decided on the screen.
- Fixed: `sakura goals` and `sakura audit` alone no longer crash. A command alone shows its list, and an empty list says how to begin.
- `sakura --help` fits on one screen; `sakura --help --all` lists every command by subject.
- A mistyped command or contact name gets "Did you mean".
- `sakura remind "..."` asks for the time when you leave it out, and says so when the timer is off. `--drop` takes the words of a reminder or a short code.
- `sakura dash` shows today's reminders, and `sakura brief` leaves out what is empty.
- Where an answer came from and that its check passed is shown with `--details`. A failed check and a cloud model are always named.

## 2.0.0-rc.1 (27 December 2026)

A new program with the same name. The Rust engine that came from Open Interpreter was removed, and Sakura was written again in Python
and shell, using only the standard library.

### New

- Everyday questions are answered without a model.
- Tasks, calendar, reminders, focus timer, briefs, goals and wellbeing.
- Records for bills, habits, medicine, warranties, budgets, invoices, trips and more than 30 other kinds.
- Contacts, a local mail index, drafts with a check before sending, and follow-ups.
- Notes, a capture inbox, search in documents you name, voice memos, and saved pages.
- Tidying, PDF tools, filing of papers, receipts and photos, with trash and undo.
- Check-ups of this computer, its backups and its network.
- Declared commands on other computers, with one approval for a whole plan.
- Jobs, rules, routines and durable tasks.
- Web search, feeds, a shared browser window, screen reading, MCP servers and a sandboxed coding agent. All are off or empty at first.
- Bikram Sambat dates, festivals and tax dates of Nepal.

### Changed

- Every change by a model needs an approval of the exact action, and is checked afterwards.
- The license is Apache-2.0.
- The default branch on GitHub is `sakura-next`. The old code stays on `main`.

### Not carried over

- Data, settings and commands of 1.x.
- The prebuilt binary. Sakura runs from its folder.

## 1.0.0 and before

See the [releases on GitHub](https://github.com/coderkoala/sakura/releases).
