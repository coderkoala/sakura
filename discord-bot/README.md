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

In a server, say "Sakura", tag her or reply to her. You can also write to her directly. `/help` shows what there is for you.

- **Ask.** She looks in the libraries on this computer (`sakura reference add wikipedia`), then on the web, and says where the answer is from. When she finds nothing, she says so.
- **Talk.** Tell her about your day, and she listens, asks back now and then, and for three hours knows what you told her: "what is my cat called?" In a talk she does not push games, and whoever is tired or sad gets a kind word and no joke. An odd question like "bear or shark?" gets an opinion. When it sounds like real danger, she names people who can help, also in German, French, Spanish and Nepali. Then she stays with it for half an hour: no joke, no game, no book. You are not told, no file holds it, and in a server she offers a private chat. If it was a joke, she believes it. Questions about her person she does not answer.
- **Speak.** Send her a voice message in a private chat, or as a reply to her: up to a minute, in English. She writes down what she heard, and the sound is deleted at once. With "vm" anywhere in a message she answers with her voice.
- **Your data.** She remembers one thing that you like. "What do you know about me?" and "who can see what I write?" get a true answer, and "Sakura, forget me" deletes [what is yours](#what-she-keeps-and-for-how-long).
- **Limits.** 30 questions an hour. When many write at once, each has one question in turn. A 👂 under your message means that she has heard it and is still busy with somebody else. After more than five messages in ten seconds she needs a moment. If she is stopped while you wait, she tells you to ask again.

Her answers to friends are checked first: no insults, no unknown links, none of her instructions, no claims about her person. The check goes by words, so it does not catch everything. What knows the calendar and the notes is never asked for friends.

## Games

"Sakura, what now?" picks one for you.

| Say or type | What happens |
| --- | --- |
| "Sakura, water the tree", `/tree` | A server grows a cherry tree together, one watering a day from each of you, and after 24 it blooms. Now and then a locked box appears: each of you sees two of its four signs, so talk to each other |
| "Sakura, where is the gnome?" | One of you hides Bertil. The others look once a day and learn how many steps away he is. Whoever finds him hides him next |
| "Sakura, our picture", "Sakura, for our picture: a fox at night" | A picture made of stamps, one wish a day from each of you. After three wishes her person can have it painted for real |
| "Sakura, the island" | Each of you discovers one field a day and names it. No two places have the same name. "Where is Soup Bay?" finds one, "rename Soup Bay to Tea Bay" puts your own right, "forget the name Soup Bay" takes one off |
| "Sakura, my excuse: the bus was a swan", "Sakura, the excuse museum" | She hangs your excuses in a museum, but no real reason such as an illness |
| "Sakura, for the jar: we laughed all evening", "Sakura, open the jar" | A jar of good moments. She reads one out when you ask, or on "a grey day". "Take that out of the jar" removes your last one |
| "Sakura, year bingo", "Sakura, my guess: it snows in April" | After four guesses each of you gets a card. "It happened: the snow" ticks it off for all, and three in a row are a bingo. A guess about somebody needs their tag and their yes, and only they can say that it came true. "Take back my guess" takes it out. In the first week of January last year's game still counts beside the new one, and nothing can be ticked before its year has begun |
| "Sakura, a letter from the future" | A short letter from 31 December, made up from what you gave to the games here, but never from a promise or a time capsule |
| "Sakura, the firsts of the year" | In January she notes ten firsts: the first laugh, the first complaint, the first good night |
| "Sakura, happy new year" | On 31 December you burn what shall stay behind. In the first week of January come wishes, a word for the year, and a small promise, which she asks about once. "Forget my wish" takes yours down |
| "Sakura, good morning" | On the morning of 1 January there is a breakfast under the tree: each of you gets a plate, and sees who sits there already. "Good morning, is there coffee?" puts coffee on yours |
| "Sakura, lost and found" | Three odd things a day that nobody has asked for. Say how you lost one, and it is yours. When all three are gone, there is still something at the bottom of the box |
| "Sakura, it's so quiet here", "anybody here?" | She tells you what she hears in the quiet, and which game waits for somebody |
| "Sakura, my slip" | On New Year's Day everybody draws a slip from the tree, with a kind of luck on it. In a server each new slip uncovers one more piece of what the year holds for all of you |
| "Sakura, a poem for two", "Sakura, read our poem" | A line each in turn, over days if you like, and now and then one of hers. She rings only for whoever pressed **Ring me when it is my turn** |
| "Sakura, the hat of fibs" | A true and very odd sentence without its end. Each of you writes an end that sounds true, all go into the hat with the real one and a fib of hers, and then you guess: a point for the truth, and one for each who falls for your fib. The whole evening is one message, which changes |
| "Sakura, noughts and crosses" | For two, and a move may take days. With your fourth sign your oldest falls off, so there is no draw |
| `/duel @friend` | One silly task, one line each, and a judge who is not neutral |
| `/story` | A story line by line, with her twists. Only her person can end it (`end:True`) |
| "Sakura, a story with holes" | Each of you gives a word: an animal, a noise, an excuse. Nobody knows what for, until she reads the story out |
| "Sakura, read it to us", "Sakura, a story by the fire" | Sit down and bring something, and she reads with her voice: the last story with holes, "our story" from `/story`, or one of her own |
| "Sakura, twenty questions" | She thinks of a thing and answers yes or no. "We give up" ends it |
| `/quiz` | Her person asks for a question from her library. For everybody: `game:petals`, guess her word before seven petals are gone |
| `/title` | "Cardiologist of the Deep", for what somebody did in the last day. Friends get one a week |
| `/capsule opens:in 30 days` | Her person buries it, everybody puts a line in, and she opens it there on the day |
| "Sakura, the newspaper" | The Petal Post, weekly: headlines from the games, and lines that you hand in |
| "Sakura, what are we celebrating today?" | A holiday that she has made up, another one each day |
| "Sakura, draw a fox at night" | A small picture out of emoji. Real ones only her person can ask for |
| `/scores`, "what did I miss?", "what is still open?" | Who won what, her notes of the last day or week, and which games wait for the next move |
| `/countdown`, `/roll`, `/ask8` | how long until then, dice, and an eight ball |

With "vm" she reads the jar, the poem and the letter aloud. At most once a day in a server she mentions a game that fits, never when somebody is sad or serious, and whoever comes back after a week finds a postcard from the gnome. "No more tips" ends both, "tips please" brings them back.

## For you

- **Just write.** In direct messages you have all of her: "What do I have on Friday?" In servers she answers when called, and brings what is private to your direct messages.
- **She asks before she changes something,** and shows exactly what will happen. Answer `yes` or `no`; in a server as a reply to her. What cannot be taken back needs a yes at your computer.
- **Reminders.** "Remind me in 10 minutes to stretch", "every other Tuesday at 7", "set a timer for 10 minutes". Afterwards "snooze for an hour", "move it to seven" or "cancel it". She pings you where you asked, and once more after ten minutes. A doctor, a medicine or a funeral she only tells you alone, and without a joke. `/reminders` shows them all.
- **Reminders for others.** "Remind @friend at 8 to join". They hear that it comes from you. **No more of these** stops one for good, "Sakura, stop reminding me" stops all, and you are told. Others are pinged once a day at most, silently between 23:00 and 7:00, with no more than five reminders each. Whom you have not let in she reminds only once.
- **Close the day.** Say "close the day with me" in a direct message, with "vm" if you want to hear it. She asks for one line about today, keeps it, and gives you an old one back. "Our evenings" shows the last seven, "take that evening out" removes the last. She never starts it herself.
- **Learn with her.** "Quiz me on biology" asks your own cards that are due. "I knew it" and "that was a guess" correct her, "stop" ends it, and after your yes she writes down how it went.
- **Pictures.** `/draw`, or "Sakura, draw a cat with a hat". It takes about a minute. Nothing sexual or cruel, and nobody real, unless you have trained a portrait of them, and then only in direct messages.
- **Voice.** Send her a voice message, or write "vm". Speaking takes her a few seconds, listening ten to twenty.
- **Kisses and GIFs.** `flying kiss @friend`, `hug @friend` once you have [taught](#change-a-setting) her how, and "send me a GIF of a happy cat".
- **Her diary.** `/diary`: what she thinks of the last day. "Who are these people?" lists who called her here.
- **A closed door.** `/focus`, or "Sakura, focus for 25 minutes": friends hear that you are busy. "Open the door" ends it.
- **Strangers.** When somebody calls her whom you have not let in, she stays silent and tells you who and where, with **Let them in** and **Not now**. What they wrote is neither kept nor passed on.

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

All of it lies in this folder as small files, which Git ignores. Conversations are only in memory: a restart ends them, and of a hundred she forgets the oldest. So is, for half an hour, that somebody is in distress, and until a restart who sat at the breakfast of 1 January, and who took what out of the box of lost things. "Sakura, forget me" takes your name out of both. So is the last story with holes of a channel, which she can read by the fire for a day.

| File | What is in it | How long | "Sakura, forget me" |
| --- | --- | --- | --- |
| `.env` | the token and your settings | until you change it | stays, also their ID under `ALLOWED_USER_IDS` |
| `allowlist.json` | who gets an answer, and whom you took off again | until you change it | stays, until `!revoke` |
| `persona.json`, `places.json`, `gestures.json` | what you set with commands, and the day of the last good morning | until you change it | stays: only what you wrote is in them |
| `reminders.json` | what is set and for whom, what rang in the last week, her last lines, your last twenty with a name, who wants no pings from you, and what your calendar rings within the hour | until done or taken away. Who wants no pings: until they say "you may remind me" | they are taken out of every reminder. That they want no pings stays |
| `friends.json` | scores, titles, what you taught her about somebody, one thing that each friend likes, and when each was last here | until deleted. Scores stay | what they like and when they were here go. Facts and title go with `/friend @friend forget:True` |
| `bingo.json` | the guesses, who made them, whom they are about, the cards, and what has come true | until 7 January after its year, also when the next game has begun. A guess that waits for somebody's yes: a week | their guesses, those about them and their card go. On other cards a petal takes the place |
| `hints.json` | which games a server played on which day, when she last mentioned one, and whether tips are off | a week; that they are off: until "tips please" | no names are in it |
| `day.json` | what she saw in servers when she was called, with names; prophecies, a game of twenty questions, your closed door, where she has shown the page of the new year, and when she wished you a happy one | 24 hours; the last two: until the next New Year | every note with them in it goes, and their petals. Their questions in a running game lose the name |
| `garden.json`, `boxes.json` | the trees and who watered them, what was found under them, and who knows which sign | the trees stay. Who watered: until the tree has bloomed. The signs: until the box is open | who watered goes, the water stays |
| `stories.json` | the open stories, and the last five that ended | until pushed out by newer ones | the lines stay, without their name |
| `capsules.json` | the time capsules and their lines | until opened or thrown away | their lines go |
| `questions.json` | the question of the day and its answers | until the next question | their answer goes |
| `post.json` | lines for the newspaper, and who wants to be left out | lines: until the edition after theirs. Who is left out: until they want back in | their lines go. That they want to be left out stays |
| `january.json` | promises, and the word for the year | a promise: until it is answered, four weeks at most. Votes: until they are counted, 1 February at the latest. The word: until 7 January of the next year | their promise, word and vote go |
| `crosses.json` | the open boards: who plays, and the last moves | until somebody wins, or two weeks after the last move | boards with them go |
| `fibs.json` | which odd sentences had their turn in the hat of fibs. What you wrote and your points are only in memory | until all had their turn | nothing of anybody stands in it |
| `poems.json` | the last poem of each channel: its lines, who wrote them, and who wants a bell | two weeks after the last line, or until the next poem begins there | the lines stay, without their name |
| `canvas.json` | the stamps in our picture, and who wished for them. Not what they wrote | 30 days after the last wish | their wishes go |
| `jar.json` | the good moments, who put them in, and when each was read | a year, at most 80 in a server | their moments go |
| `island.json` | the map, the names, who gave them, and who went today | stays, until the next island begins | their names go, the land stays |
| `firsts.json` | the firsts of the year: which one, whose, and on which day. Not what was said | until the year ends | their name goes |
| `evenings.json` | your lines about the day, from "close the day with me" | a year, at most 400 | they go |
| `museum.json` | the excuses, who said them, and the plates | 90 days, at most 24 in a server | their excuses go |
| `gnome.json` | where the gnome is, the note, who hid, looked and found last, and his name | the note: until he is hidden again, or for two weeks. His name stays | they are taken out. When they had hidden him, he comes home |
| `year.json` | wishes for the new year, how many things were burned, and who has drawn a slip on New Year's Day (not what was on it) | shown again a year later, then deleted with the next wish or fire | their wishes go. That somebody drew a slip stays, without who |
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
