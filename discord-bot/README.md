# Sakura on Discord

A bot on your own computer. For you she is Sakura herself, with your calendar, notes and tools. Friends you let in can ask her library and play with her, and she is playfully possessive about you. Everybody else gets no answer.

## Set it up

You need a Discord account, a server of your own to try her in (the **+** on the left, **Create My Own**), [Sakura on this computer](../docs/getting-started.md) and a [language model](../docs/models.md) that is running. `sakura health` and `sakura models status` show whether both are well.

1. In the [Discord Developer Portal](https://discord.com/developers/applications) choose **New Application** and give it a name. Under **Bot**, choose **Reset Token** and copy the token. It is the key to the bot: show it to nobody.
2. In a terminal: `sakura discord setup`. Paste the token when it asks; it stays invisible. The setup does the rest and starts her. You can run it again at any time, also after an update: what is there stays.
3. It prints two addresses. The first adds her **to your account**, so that her commands work wherever you are. The second adds her to a server, where she reads along and answers to her name.
4. In the portal, under **Bot**, switch **Public Bot** off and save. Now only you can add her anywhere.
5. Write her a direct message, or "Sakura, water the tree" in your server.
6. Let a friend in: `!approve @friend` in a server where she is, or `!approve` with their user ID.

She runs while you are logged in; `loginctl enable-linger` keeps her running after that. `sakura discord` tells how she is, and `sakura discord stop`, `start`, `restart` and `log` do what they say.

<details>
<summary>By hand, without the setup</summary>

In the portal, under **Bot**, switch on **Message Content Intent**. Then, with Python 3.11 or newer:

```bash
cd discord-bot
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env && chmod 600 .env     # and fill it in
.venv/bin/python bot.py
```

For your account: under **Installation**, tick **User Install** and open the link that stands there. For a server: under **OAuth2**, **URL Generator**, tick `bot` and the [permissions](#permissions). This way there is no service, so `sakura discord` cannot start or stop her.

</details>

## For friends

In a server, begin with "Sakura", tag her or reply to her. You can also write to her directly. `/help` is the short version of this page. "Her person" is whoever runs her and let you in.

- **Ask.** "Why do cats purr?" She looks in her library, then on the web, and says where the answer is from. When she finds nothing, she says so.
- **Talk.** Tell her about your day, or ask "bear or shark?". For three hours she knows what you told her. Whoever is tired or sad gets a kind word and no joke. When it sounds like real danger, she names people who can help, and for half an hour there are no jokes and no games. She tells nobody.
- **Speak.** Send a voice message in a private chat, or as a reply to her: up to a minute, in English. The sound is deleted at once. With "vm" anywhere in a message she answers with her voice.
- **Your data.** "What do you know about me?" and "who can see what I write?" get a true answer. "Sakura, forget me" deletes [what is yours](#what-she-keeps-and-for-how-long).
- **Limits.** 30 questions an hour. A 👂 under your message means: heard, but somebody else is first.

She tells friends nothing about her person, and never opens the calendar or the notes for them. Her answers are checked for insults and unknown links. The check goes by words, so it does not catch everything.

## Games

Start with "Sakura, what now?": she picks one. Or say one of these, with her name first. Whatever has a `/` is typed without her name.

**Now, together**

| Say or type | What happens |
| --- | --- |
| "one thought", "mind meld" | Three minutes for two or more: each writes a word in secret, and she shows them all at once. Then everybody looks for the word that lies between them, until you write the same. Nothing of it is kept |
| "the hat of fibs" | A true, odd sentence without its end. Everybody writes one that sounds true, and then you guess. A point for the truth, and one for each who falls for yours |
| "a story with holes" | Each of you gives a word, and nobody knows what for until she reads the story out |
| "read it to us" | You sit down by the fire, and she reads your last story, or one of her own, with her voice |
| "twenty questions" | She thinks of a thing and answers yes or no. "We give up" ends it |
| `/duel @friend` | One silly task, one line each, and a judge who is not neutral |
| `/story` | A story line by line, with her twists. Her person ends it with `end:True` |
| `/quiz` | `game:petals`: guess her word before seven petals are gone. Her person can also ask for a question from the library |

**A minute a day**

| Say or type | What happens |
| --- | --- |
| "water the tree", `/tree` | A cherry tree for the whole server. It blooms after 24 waterings, one a day from each of you. Now and then there is a locked box under it: each of you sees two of its four signs, so talk to each other |
| "the parcel", "shake the parcel" | It has no sender and five layers of paper. One layer a day comes off for all of you, and under each lies a clue. Everybody puts one guess into the hat, which is read out when the last layer is off. "Shake the parcel, vm" lets you hear it |
| "where is the gnome?" | One of you hides Bertil. The others look once a day and learn how many steps away he is |
| "our picture", "for our picture: a fox at night" | A picture made of stamps, one wish a day from each of you |
| "the island" | Discover one field a day and name it. "Rename Soup Bay to Tea Bay" and "forget the name Soup Bay" change your own |
| "lost and found" | Three odd things that nobody has asked for. Say how you lost one, and it is yours. Look at the bottom of the empty box |
| "a poem for two", "read our poem" | A line each in turn. She rings only for whoever asked for it |
| "noughts and crosses" | For two. With your fourth sign your oldest falls off, so there is no draw |

**Whenever you like**

| Say or type | What happens |
| --- | --- |
| "my excuse: the bus was a swan", "the excuse museum" | She hangs your best excuses on a wall |
| "for the jar: we laughed all evening", "open the jar" | A jar of good moments, for "a grey day". "Take that out of the jar" removes your last one |
| "year bingo", "my guess: it snows in April" | After four guesses each of you gets a card. "It happened: the snow" ticks it off for all, and three in a row win. A guess about somebody needs their tag and their yes. "Take back my guess" removes it |
| "keep watch tonight", "how was the night?" | Say it before you go to bed, and with your first word in the morning you hear who came by. All of it is made up, and everybody who asked has the same night. With "vm" she says a few soft lines for falling asleep. In a private chat, too. She guards dreams and is no alarm clock |
| "a letter from the future" | A letter from 31 December, made up from what you gave to the games. Promises and time capsules stay secret |
| "the newspaper" | The Petal Post, weekly: headlines from the games, and lines that you hand in |
| `/title` | "Cardiologist of the Deep", for what somebody did in the last day. One a week from each friend |
| `/capsule opens:in 30 days` | Her person buries it, everybody puts a line in, and she opens it on the day |
| "draw a fox at night" | A small picture out of emoji. Real ones only her person can ask for |
| "what are we celebrating today?", "it's so quiet here" | A holiday that she has made up, and what she hears in the quiet |
| `/scores`, "what did I miss?", "what is still open?" | Who won what, what happened, and which games wait for you |
| `/countdown`, `/roll`, `/ask8` | How long until then, dice, and an eight ball |

**Around New Year**

| Say | What happens |
| --- | --- |
| "happy new year" | On 31 December you burn what shall stay behind. In the first week of January there are wishes, a word for the year, and a small promise that she asks about once |
| "good morning", "my slip" | On 1 January there is breakfast under the tree, and a slip with a kind of luck on it for each of you |
| "the firsts of the year" | In January: the first laugh, the first complaint, the first good night |

At most once a day in a server she mentions a game that fits, first those that are hard to find, none twice in a week, and never to somebody who is sad or busy. And whoever comes back after a week finds a postcard. "No more tips" ends both, "tips please" brings them back.

## For you

- **Just write.** In direct messages you have all of her: "What do I have on Friday?" In servers she answers when called, and brings what is private to your direct messages.
- **She asks before she changes something,** and shows exactly what will happen. Answer `yes` or `no`; in a server as a reply to her. What cannot be taken back needs a yes at your computer.
- **Reminders.** "Remind me in 10 minutes to stretch", "every other Tuesday at 7". Afterwards "snooze for an hour", "move it to seven" or "cancel it". She pings you where you asked, and once more after ten minutes. A doctor or a medicine she only mentions to you alone. `/reminders` shows them all.
- **Reminders for others.** "Remind @friend at 8 to join". They hear that it comes from you, and can stop it for good with one press; then you are told. At most one ping a day for each and five reminders, silent between 23:00 and 7:00. Whom you have not let in she reminds only once.
- **She follows the talk.** In a server she knows what others have just said to her in that channel, so "oh no, Bo" is understood. Friends never get your words from there, at most a harmless thing that you named, such as a kettle. If somebody laughed about such a thing and it came up twice, she may mention it again hours later, inside an answer and at most once a day in a channel. She never does that to somebody who has it hard. "Enough of the kettle" ends it.
- **Long lists.** Of more than 25 lines she shows 20. "The rest", within a quarter of an hour, brings the others. She names files, and never uploads them by herself.
- **Close the day.** "Close the day with me", in a direct message. She asks for one line about today, keeps it, and gives you an old one back. "Our evenings" shows the last seven, "take that evening out" removes the last. When you say good night she may remind you of it, once a week at most; "no more tips" ends that.
- **Learn with her.** "Quiz me on biology" asks your own cards that are due. "I knew it" and "that was a guess" correct her, "stop" ends it, and after your yes she writes down how it went.
- **Pictures.** `/draw`, or "draw a cat with a hat". It takes about a minute. Nothing sexual or cruel, and nobody real, unless you have trained a portrait of them, and then only in direct messages. In a server, "our picture" can be painted after three wishes.
- **Voice.** Send her a voice message, or write "vm". Speaking takes her a few seconds, listening ten to twenty.
- **Kisses and GIFs.** `flying kiss @friend`, `hug @friend` once you have [taught](#change-a-setting) her how, and "send me a GIF of a happy cat".
- **Her diary.** `/diary`: what she thinks of the last day. "Who are these people?" lists who called her here.
- **A closed door.** `/focus`, or "focus for 25 minutes": friends hear that you are busy. "Open the door" ends it.
- **Strangers.** When somebody calls her whom you have not let in, she stays silent and tells you, with **Let them in** and **Not now**. What they wrote is neither kept nor passed on.

She can also come along on your account where nobody invited her. She cannot read there, so you use commands:

| Command | Who sees it |
| --- | --- |
| `/private` anything for the whole assistant, `/note`, `/today`, `/remind`, `/reminders`, `/diary`, `/catchup`, `/focus`, `/mood`, `/friend`, `/settings` | only you |
| `/sakura` a question, `/draw`, `/tease`, `/kiss`, `/gesture`, `/birthday`, `/poll`, `/decide` | everybody there, but only you can use them; friends have `/sakura` too |
| Right-click a message, **Apps**: ask about it, translate, draft a reply, save, remind | only you |

## Change a setting

Only you can. `/settings` shows how things are and has switches for the first four.

| What | How |
| --- | --- |
| look things up on the internet | `!web on`, `off` |
| bring the reminders of your computer here | `!reminders on`, `off` |
| every morning, what your day holds | `!morning 07:30`, `off` |
| ping you once more after ten minutes (**Ask again**), and tell you which strangers call (**Tell me who calls**) | only in `/settings` |
| who else gets an answer, by mention or user ID | `!approve`, `!revoke`; `!allowed` lists them |
| in this channel: answer all you write, or only when called | `!listen`, `!quiet` |
| in this channel: the whole assistant, also where others read along | `!assistant on`, `off` |
| in this channel: a question of the day. After two without an answer she is quiet | `!question 18:00`, `off` |
| how she speaks | `!persona <text>`, `!persona reset` |
| gestures for `<name> @friend` | `!teach <name> <link>`, `!teach <name> off`; `!gestures` lists them |
| forget the conversation here, or all of them and her diary | `!clear`, `!clear all` |

`!status` and `!help` show how things are, and what there is.

The rest stands in `discord-bot/.env`. After a change there: `sakura discord restart`.

| In `.env` | What it is |
| --- | --- |
| `DISCORD_TOKEN`, `OWNER_ID`, `OWNER_NAME` | the key to the bot, your user ID, and what she calls you in front of others |
| `ALLOWED_USER_IDS` | friends from the beginning; `!approve` is easier |
| `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` | address, name and key of the language model |
| `LLM_MAX_TOKENS`, `LLM_TIMEOUT_SECONDS` | how long an answer may be, and how long she waits for it |
| `HISTORY_MESSAGES`, `FRIEND_QUESTIONS_PER_HOUR` | how many messages she remembers, and how many questions each friend has |
| `GIPHY_API_KEY`, `GIPHY_RATING` | for GIFs: a free key from GIPHY, and how tame they are |

### Permissions

The second address of the setup asks for these. To answer: **View Channels**, **Send Messages**, **Send Messages in Threads**, **Read Message History**. For GIFs, pictures and long answers: **Embed Links**, **Attach Files**. For her voice: **Send Voice Messages**, or else she sends a sound file. For the 👂: **Add Reactions**, or else she only shows that she is typing.

## What leaves your computer

- What is written on Discord passes through Discord, also what Sakura tells you about your day. Whoever gets into your Discord account can ask her what you can ask her: use two-factor sign-in.
- The words of a question that the libraries do not answer go to your own search service and from there to search engines. She only reads. `!web off` ends it.
- For GIFs, a few words go to GIPHY.
- The model, the libraries and the voice run here.

## What she keeps, and for how long

All of it lies in this folder as small files, which Git ignores. Only in memory, and gone after a restart: the conversations (of a hundred she forgets the oldest), that somebody is in distress (half an hour), the last story with holes (a day), the words of "one thought", the end of a long list for you (15 minutes), who sat at the breakfast of 1 January, who took what out of the box of lost things, the last eight lines that were said to her in a channel (used for twenty minutes), and harmless things that somebody laughed about there, with the words around them (three days). "Sakura, forget me" takes their part out of the last four at once.

| File | What is in it | How long | "Sakura, forget me" |
| --- | --- | --- | --- |
| `.env` | the token and your settings | until you change it | stays, also their ID under `ALLOWED_USER_IDS` |
| `allowlist.json` | who gets an answer, and whom you took off again | until you change it | stays, until `!revoke` |
| `persona.json`, `places.json`, `gestures.json` | what you set with commands, and the day of the last good morning | until you change it | stays: only what you wrote is in them |
| `reminders.json` | what is set and for whom, what rang in the last week, her last lines, your last twenty with a name, who wants no pings from you, and what your calendar rings within the hour | until done or taken away. Who wants no pings: until they say "you may remind me" | they are taken out of every reminder. That they want no pings stays |
| `friends.json` | scores, titles, what you taught her about somebody, one thing that each friend likes, and when each was last here | until deleted. Scores stay | what they like and when they were here go. Facts and title go with `/friend @friend forget:True` |
| `bingo.json` | the guesses, who made them, whom they are about, the cards, and what has come true | until 7 January after its year, also when the next game has begun. A guess that waits for somebody's yes: a week | their guesses, those about them and their card go. On other cards a petal takes the place |
| `hints.json` | which games a server played on which day, when she last mentioned one there or the evening for two to you, and whether tips are off | a week; that they are off: until "tips please" | no names are in it |
| `day.json` | what she saw in servers when she was called, with names; prophecies, a game of twenty questions, your closed door, where she has shown the page of the new year, and when she wished you a happy one | 24 hours; the last two: until the next New Year | every note with them in it goes, and their petals. Their questions in a running game lose the name |
| `garden.json`, `boxes.json` | the trees and who watered them, what was found under them, and who knows which sign | the trees stay. Who watered: until the tree has bloomed. The signs: until the box is open | who watered goes, the water stays |
| `stories.json` | the open stories, and the last five that ended | until pushed out by newer ones | the lines stay, without their name |
| `capsules.json` | the time capsules and their lines | until opened or thrown away | their lines go |
| `questions.json` | the question of the day and its answers | until the next question, or two weeks when none comes | their answer goes |
| `post.json` | lines for the newspaper, and who wants to be left out | lines: until the edition after theirs, or 60 days when nobody asks for one. Who is left out: until they want back in | their lines go. That they want to be left out stays |
| `january.json` | promises, and the word for the year | a promise: until it is answered, four weeks at most. Votes: until they are counted, 1 February at the latest. The word: until 7 January of the next year | their promise, word and vote go |
| `crosses.json` | the open boards: who plays, and the last moves | until somebody wins, or two weeks after the last move | boards with them go |
| `fibs.json` | which odd sentences had their turn in the hat of fibs. What you wrote and your points are only in memory | until all had their turn | nothing of anybody stands in it |
| `poems.json` | the last poem of each channel: its lines, who wrote them, and who wants a bell | two weeks after the last line, or until the next poem begins there | the lines stay, without their name |
| `canvas.json` | the stamps in our picture, and who wished for them. Not what they wrote | 30 days after the last wish | their wishes go |
| `nights.json` | who has asked her to keep watch tonight, where and when | until a day after the next dawn | their night goes |
| `parcels.json` | the parcel of each server: how many layers are off, and the guesses in the hat with their names | guesses: until the last layer is off. A parcel that nobody touches: three weeks | their guess goes |
| `jar.json` | the good moments, who put them in, and when each was read | a year, at most 80 in a server | their moments go |
| `island.json` | the map, the names, who gave them, and who went today | stays, until the next island begins | their names go, the land stays |
| `firsts.json` | the firsts of the year: which one, whose, and on which day. Not what was said | until the year ends | their name goes |
| `evenings.json` | your lines about the day, from "close the day with me" | a year, at most 400 | they go |
| `museum.json` | the excuses, who said them, and the plates | 90 days, at most 24 in a server | their excuses go |
| `gnome.json` | where the gnome is, the note, who hid, looked and found last, and his name | the note: until he is hidden again, or for two weeks. His name stays | they are taken out. When they had hidden him, he comes home |
| `year.json` | wishes for the new year, how many things were burned, and who has drawn a slip on New Year's Day (not what was on it) | shown again a year later, then deleted when the next year turns | their wishes go. That somebody drew a slip stays, without who |
| `knocks.json` | the user IDs of strangers who called her, and of friends she has welcomed | strangers: a day, or a week after **Not now**, and until the next one calls. Friends: until `!revoke` | that they were welcomed stays, until `!revoke` |
| `*.json.broken` | the old copy of a file that was damaged, one for each file | until you delete it, or the same file is damaged again. The one of `day.json` goes at the next start | does not reach it: delete it yourself, `/settings` names it |

Whoever says **"Sakura, forget me"** gets what the last column says, and is left out of the newspaper and of a story that is still in memory. `/friend @friend forget:True` does the same for them, and deletes title and facts as well. `!revoke` deletes what they gave to the games.

For less: `/title forget:True` and "forget my promise" delete only that. "Leave me out of the newspaper" does the same as "forget me", but the reminders for them stay.

Outside this folder there is only `~/.config/systemd/user/sakura-discord.service`, which starts her when you log in, and what Sakura herself keeps on your computer.

If a file is damaged:

- **A file of the games, or `reminders.json`:** she keeps what she can read and goes on. The old file stays beside it as `*.json.broken`, and `/settings` names it.
- **`allowlist.json`, `persona.json`, `places.json`, `gestures.json`:** she does not start, so that nobody is let in by mistake. `sakura discord log` names the file. Repair it or delete it.

## When something is wrong

`sakura discord log` shows what the bot says.

- **She is offline**: `sakura discord start`.
- **The setup says "nothing answers"**: no model is running at the address in `.env`. Start one and run the setup again.
- **"The language model does not answer right now"**: she waited 90 seconds for it. Is it running, and is `LLM_MODEL` in `.env` spelled as the server shows it?
- **She does not react in a server**: say her name first. If that does not help, open the second address of the setup again and add her there.
- **No answer to a friend**: `!allowed` shows who is on the list.
- **No answer in one channel**: Discord does not let her write there. She tells you which permissions are missing.
- **No voice**: `bash scripts/install-voice.sh`.
- **Only you see an answer that was for all**: that server forbids such apps to speak in public.
