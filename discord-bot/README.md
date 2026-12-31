# Sakura on Discord

A bot on your own computer. For you it is Sakura herself, with your calendar, notes and tools. Friends you approve can ask her library and play with her, and she is playfully possessive about you. Everybody else gets no answer.

## Set it up

You need:

- a Discord account, and a server of your own to try her in (the **+** on the left, **Create My Own**);
- Sakura on this computer: [Getting started](../docs/getting-started.md). `sakura health` shows whether all is well;
- a language model that is running: [Models](../docs/models.md). `sakura models status` shows whether it answers. The setup asks it for its name.

Then:

1. In the [Discord Developer Portal](https://discord.com/developers/applications) choose **New Application** and give it a name. Under **Bot**, choose **Reset Token** and copy the token. It is the key to the bot: show it to nobody.
2. In a terminal: `sakura discord setup`. Paste the token when it asks; it stays invisible. The setup does the rest and starts her.
3. It prints two addresses. The first adds her **to your account**, so that her commands work wherever you are. The second adds her to a server, where she reads along and answers to her name.
4. In the portal, under **Bot**, switch **Public Bot** off and save. Now only you can add her anywhere.
5. Write her a direct message, or "Sakura, water the tree" in your server.
6. Let a friend in: `!approve @friend` in a server where she is, or `!approve` with their user ID.

You can run the setup again at any time, also after an update: what is there stays. If something does not work, see [When something is wrong](#when-something-is-wrong).

Later, `/settings` in Discord has the switches, and `sakura discord` on the computer tells how she is (`stop`, `start`, `restart` and `log` do what they say). Every setting is explained in `discord-bot/.env`; after a change, `sakura discord restart`. She runs while you are logged in. `loginctl enable-linger` keeps her running after that.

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

For your account: under **Installation**, tick **User Install** and open the link that stands there. For a server, under **OAuth2**, **URL Generator**: `bot`, with **View Channels**, **Send Messages**, **Send Messages in Threads**, **Embed Links**, **Attach Files**, **Read Message History**, **Add Reactions** and **Send Voice Messages**. This way there is no service, so `sakura discord` cannot start or stop her.

</details>

## For you

- **Just write.** In direct messages you have all of her: "What do I have on Friday?", "Draw a lighthouse in a storm". In servers she answers when you say "Sakura", tag her or reply to her. What is private she answers in your direct messages, unless you allow it in a channel with `!assistant on`.
- **She asks before she changes something,** and shows exactly what will happen. Answer `yes` or `no`; in a server as a reply to her. What cannot be taken back needs a yes at your computer.
- **Reminders.** "Remind me in 10 minutes to stretch", "every other Tuesday at 7", "set a timer for 10 minutes". Afterwards "snooze for an hour", "move it to seven" or "cancel it". She pings you where you asked, and once more after ten minutes. A doctor, a medicine or a funeral she only tells you alone, and without a joke. `/reminders` shows them all. For one on the computer, say "remind me on my computer".
- **Reminders for others.** "Remind @friend at 8 to join". They hear that it comes from you, and one press on **No more of these** stops it for good; you are told. "Sakura, stop reminding me" stops all of them. She pings others once a day at most, silently between 23:00 and 7:00, and never keeps more than five for one person. Whom you have not let in she reminds only once.
- **Learn with her.** "Quiz me on biology" asks your own cards that are due. "I knew it" and "that was a guess" correct her, "stop" ends it, and after your yes she writes down how it went.
- **Pictures.** `/draw`, or "Sakura, draw a cat with a hat". It takes about a minute. Nothing sexual or cruel, and no real people, except somebody you have trained a portrait of, and that only in direct messages.
- **Voice.** Write "vm" anywhere in a message, and she answers with her voice. Send her a voice message, and she listens. She also understands friends: up to a minute, in English, in a private chat or as a reply to her. She writes what she heard under it, and the sound is deleted at once. Ten seconds of speech take her about three seconds, listening takes ten to twenty, and others get their answers meanwhile.
- **Kisses.** `flying kiss @friend`, and more after `!teach hug https://...`. "Send me a GIF of a happy cat" needs a free key from GIPHY in `.env`.
- **Her diary.** `/diary`: what she thinks of the last day. Only you can read it. "Who are these people?" lists who called her here.
- **A closed door.** `/focus`, or "Sakura, focus for 25 minutes": friends hear that you are busy. "Open the door" ends it.

| Write this (only you can) | What it does |
| --- | --- |
| `!approve`, `!revoke`, `!allowed` | who else gets an answer, by mention or user ID |
| `!listen`, `!quiet` | in this channel: answer all you write, or only when called |
| `!assistant on`, `off` | the whole assistant in this channel too |
| `!question 18:00`, `off` | a question of the day in this channel; after two without an answer she is quiet |
| `!persona <text>`, `!persona reset` | how she speaks |
| `!teach <name> <link>`, `!gestures` | gestures for `<name> @friend` |
| `!clear`, `!clear all` | forget the conversation here, or every one and her diary |
| `!web`, `!reminders` with `on` or `off` | look things up on the internet; bring the reminders of your computer here |
| `!morning 07:30`, `off` | every morning, what your day holds |
| `!status`, `!help` | how things are, and what there is |

On your account she also comes along where nobody invited her. She cannot read there, so you use commands:

| Command | Who sees it |
| --- | --- |
| `/private` anything for the whole assistant, `/note`, `/today`, `/remind`, `/reminders`, `/diary`, `/catchup`, `/focus`, `/mood`, `/friend`, `/settings` | only you |
| `/sakura` a question, `/draw`, `/tease`, `/kiss`, `/gesture`, `/birthday`, `/poll`, `/decide` | everybody there, but only you can use them; friends have `/sakura` too |
| Right-click a message, **Apps**: ask about it, translate, draft a reply, save, remind | only you |

## For friends

They say her name, tag her, reply to her or write to her directly. `/help` shows them what is for them.

- **Questions.** She looks in the libraries on this computer (`sakura reference add wikipedia`), then on the web, and says where the answer is from. When she finds nothing, she says so.
- **Talk.** An odd question like "bear or shark?" gets an opinion. When it sounds like real danger, she sends them to people who can help. Questions about you she does not answer.
- **What she knows of them.** She remembers one thing that each of them likes. "What do you know about me?" and "who can see what I write?" get a true answer.
- **Limits.** 30 questions an hour for each friend (`FRIEND_QUESTIONS_PER_HOUR`). When many write at once they take turns, one question each, and yours go first. While somebody else is answered, a 👂 stands under a message until its own answer is there (she needs the permission **Add Reactions** for that; without it she only shows that she is typing). When she is stopped meanwhile, whoever still waits hears that they should ask again. Whoever sends more than five messages in ten seconds hears that she needs a moment. The program that knows your calendar and notes is never called for them.
- **Checks.** What the model says to a friend is checked first: no insults, no unknown links, none of her instructions, no claims about you. The check goes by words, so it does not catch everything.

**When a stranger calls her,** she stays silent and writes to you who it was and where, with **Let them in** and **Not now**. What they wrote is neither kept nor passed on. **Tell me who calls** in `/settings` switches that off.

## Games for all of you

"Sakura, what now?" picks one for you.

| Say or type | What happens |
| --- | --- |
| "Sakura, water the tree", `/tree` | A cherry tree that a server grows together, one watering a day from each of you. It blooms after 24. Whoever waters it gets a small prophecy. Now and then a locked box appears: each of you sees two of its four signs, so talk to each other |
| "Sakura, where is the gnome?" | One of you hides Bertil in one of nine places, with a note. The others look once a day, on Tuesdays twice, and learn how many steps away he is. Whoever finds him hides him next |
| "Sakura, our picture", "Sakura, for our picture: a fox at night" | A picture made of stamps that grows by one wish a day from each of you, up to seven. After three wishes you can have it painted for real: you see the words first, and the picture before the others do. Only words that have a stamp get in, and nobody real |
| "Sakura, the island" | Each of you discovers one field a day and names it. "Forget the name Soup Bay" takes one off the map. When the map is whole, another island appears |
| "Sakura, my excuse: the bus was a swan", "Sakura, the excuse museum" | She hangs your excuse in a museum, up to three a day. A real reason, such as an illness, she does not hang |
| "Sakura, for the jar: we laughed all evening", "Sakura, open the jar" | A jar of good moments, up to three a day from each of you. She reads one out when you ask, or on "a grey day". "Take that out of the jar" removes the last one |
| "Sakura, year bingo", "Sakura, my guess: it snows in April" | After four guesses from friends she deals each of you a card. "It happened: the snow" ticks it off for all, and three in a row are a bingo. A guess about somebody needs their tag and their press, and only they can say that it came true. Nothing about health, bodies, love or bad luck goes in. "Take back my guess" takes it out |
| "Sakura, a letter from the future" | A short letter from 31 December, made up from what you gave to the games in this server. Never from a promise, a time capsule or your calendar |
| "Sakura, the firsts of the year" | In January she notes ten firsts: the first laugh, the first complaint, the first good night |
| "Sakura, happy new year" | On 31 December you burn what shall stay behind. In the first week of January you make wishes, choose a word for the year, and may make a small promise, which she asks about once |
| "Sakura, a poem for two", "Sakura, read our poem" | A line each in turn, over days if you like, and now and then one of hers. After eight lines, or **The end**, she shows the whole. She rings only for whoever pressed **Ring me when it is my turn** |
| "Sakura, noughts and crosses" | For two, and a move may take days. With your fourth sign your oldest falls off, so there is no draw |
| `/duel @friend` | One silly task, one line each, and she judges. She is not neutral |
| `/story` | A story line by line, with her twists. Only you can end it (`end:True`), and then have a cover drawn |
| "Sakura, a story with holes" | Each of you presses and gives a word: an animal, a noise, an excuse. Nobody knows what for, until she reads the story out. Over in five minutes, and written down nowhere |
| "Sakura, read it to us", "Sakura, a story by the fire" | Whoever wants sits down and brings something, and after a minute, or **Begin**, she greets everybody and reads with her voice: the last story with holes of this channel, "our story" from `/story`, or one of her own |
| "Sakura, twenty questions" | She thinks of a thing and answers yes or no. "We give up" ends it |
| `/quiz` | You ask for a question from her library. For everybody: `game:petals`, guess her word before seven petals are gone |
| `/title` | "Cardiologist of the Deep", for what somebody did in the last day. Friends get one a week |
| `/capsule opens:in 30 days` | You bury it, everybody puts a line in, and she opens it there on the day |
| "Sakura, the newspaper" | The Petal Post, weekly: headlines from the games, and lines that friends hand in. You can strike a line before it is printed |
| "Sakura, what are we celebrating today?" | A holiday that she has made up, another one each day |
| "Sakura, draw a fox at night" | For friends: a small picture out of emoji. Real pictures only you can ask for |
| `/scores`, "what did we do today?", "what did I miss?", "what is still open?" | Who won what, and her notes of the last day. After a quiet day: what happened in the week, and which games wait for the next move |
| `/countdown`, `/roll`, `/ask8` | how long until then, dice, and an eight ball |

With "vm" she reads the jar, the poem and the letter aloud. At most once a day in a server she mentions a game that fits what was just said, never when somebody is sad or serious, and a friend who comes back after a week finds a postcard from the gnome. "Sakura, no more tips" ends both, and "tips please" brings them back.

## What leaves your computer

- What is written on Discord passes through Discord, also what Sakura tells you about your day. Whoever gets into your Discord account can ask her what you can ask her: use two-factor sign-in.
- The words of a question that the libraries do not answer go to your own search service and from there to search engines. She only reads. `!web off` ends it.
- For GIFs, a few words go to GIPHY.
- The model, the libraries and the voice run here.

## What she keeps, and for how long

All of it lies in this folder as small files, and Git ignores it. Conversations are only in memory and end with a restart, and so does the last story with holes of a channel, which she can read by the fire for a day ("forget me" takes the words of a friend out), and of a hundred she forgets the oldest.

| File | What is in it | How long | "Sakura, forget me" |
| --- | --- | --- | --- |
| `.env` | the token and your settings | until you change it | nothing of friends in it, but their IDs under `ALLOWED_USER_IDS`: that is yours to change |
| `allowlist.json` | who gets an answer, and whom you took off again | until you change it | stays: who may talk to her is your decision, `!revoke` |
| `persona.json`, `places.json`, `gestures.json` | what you set with commands, and the day of the last good morning | until you change it | nobody is named in them, unless you wrote a name |
| `reminders.json` | what is set, for whom, what rang in the last week, her last lines, the last twenty of yours that had a name, and who wants no pings that you set; reminders of your calendar that ring within the hour | until done or taken away. That somebody wants no pings: until they say "you may remind me" | they are taken out of every reminder. That they want no pings stays |
| `friends.json` | scores, titles, what you taught her about somebody, one thing that each friend likes, and the last day on which each was here | titles and facts: until `/friend @friend forget:True`. What they like and when they were here: until they say "forget me". Scores stay | what they like and when they were here go. Facts and title go with `/friend @friend forget:True`, scores stay |
| `bingo.json` | the year bingo: the guesses, who made them, whom they are about, the cards, and what has come true | until 7 January after its year. A guess that waits for somebody's yes: a week | their guesses, those about them and their card go. On other cards a petal takes the place |
| `hints.json` | for each server: which games were played on which day, and when she last mentioned one, and whether tips are switched off. No names | a week; that they are off: until "tips please" | nobody is named in it |
| `day.json` | what she saw in servers when she was called, with names, prophecies, a game of twenty questions, your closed door | 24 hours. In which servers she has shown the page of the new year: until the next New Year at the latest | every note with them in it goes, and their petals. Their questions in a running game lose the name |
| `garden.json`, `boxes.json` | the trees and who watered them, and what was found under them, and by whom which sign is known | the trees stay. Who watered: until the tree has bloomed. The signs: until the box is open | who watered goes, the water stays |
| `stories.json` | the open stories, and the last five that ended | until pushed out by newer ones | the lines stay, without their name |
| `capsules.json` | the time capsules and their lines | until opened or thrown away | their lines go |
| `questions.json` | the question of the day and its answers | until the next question | their answer goes |
| `post.json` | lines for the newspaper, and who wants to be left out | lines: until the edition after theirs. Who is left out: until they want back in | their lines go. That they want to be left out stays |
| `january.json` | promises, and the word for the year | a promise: until it is answered, four weeks at most. Votes: until they are counted, 1 February at the latest. The word: until 7 January of the next year | their promise, word and vote go |
| `crosses.json` | the open boards: who plays, and the last moves | until somebody wins, or two weeks after the last move | boards with them go |
| `poems.json` | for each channel the last poem: its lines, who wrote them, and who wants a bell | two weeks after the last line, or until the next poem begins there | the lines stay, without their name |
| `canvas.json` | our picture: which stamps are in it, and who wished for them. Not what they wrote | 30 days after the last wish | their wishes go |
| `jar.json` | the good moments, who put them in, and when each was read | a year, at most 80 in a server | their moments go |
| `island.json` | the map, the names, who gave them, and who went today | stays, until the next island begins | their names go, the land stays |
| `firsts.json` | for each server the firsts of the year: which one, whose, and on which day. Not what was said | until the year ends | their name goes |
| `museum.json` | the excuses, who said them, and the plates | 90 days, at most 24 in a server | their excuses go |
| `gnome.json` | where the gnome is, the note, who hid, looked and found last, and his name | the note: until he is hidden again, or for two weeks. His name stays | they are taken out. When they had hidden him, he comes home |
| `year.json` | wishes for the new year, and how many things were burned | shown again a year later, then deleted with the next wish or fire | their wishes go |
| `knocks.json` | the user IDs of strangers who called her, and of friends she has welcomed | strangers: a day, or a week after **Not now**, until the next one calls. Friends: until `!revoke` | that they were welcomed stays, until `!revoke` |
| `*.json.broken` | the old copy of a file that was damaged, one for each file | until you delete it, or the same file is damaged again. The one of `day.json` goes at the next start | does not reach it: delete it yourself, `/settings` names it |

**"Sakura, forget me"** does for a friend what the last column says, and the newspaper leaves them out. The title goes with `/title forget:True`, the promise alone with "forget my promise". `/friend @friend forget:True` does the same for them, and deletes title and facts as well. So does `!revoke` with what they gave to the games. "Leave me out of the newspaper" does it, too, but the reminders for them stay.

Besides this folder there is only `~/.config/systemd/user/sakura-discord.service`, which starts her when you log in, and what Sakura herself keeps on your computer.

If a file is damaged:

- **A file of the games:** she keeps what she can read and goes on. The old file stays beside it as `*.json.broken`, and `/settings` names it.
- **`allowlist.json`, `persona.json`, `places.json`, `gestures.json`:** she does not start, so that nobody is let in by mistake. `sakura discord log` names the file. Repair it or delete it.

## When something is wrong

`sakura discord log` shows what the bot says.

- **She is offline**: `sakura discord` shows whether she runs, and `sakura discord start` starts her.
- **The setup says "nothing answers"**: no model is running at the address in `.env`. Start one and run the setup again. She does not start before that.
- **"The language model does not answer right now"**: she waited 90 seconds for it. Is it running, and is `LLM_MODEL` in `.env` spelled as the server shows it?
- **She does not react in a server**: say her name first. If that does not help, open the second address of the setup again and add her there.
- **No answer to a friend**: `!allowed` shows who is on the list. In a server they must call her.
- **No answer in one channel**: Discord does not let her write there. She tells you which permissions are missing.
- **No voice**: `bash scripts/install-voice.sh`. A sound file instead of a voice message: the server does not allow **Send Voice Messages**.
- **Only you see an answer that was for all**: that server forbids such apps to speak in public.
