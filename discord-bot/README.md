# Sakura on Discord

A bot on your own computer. For you it is Sakura herself, with your calendar, notes and tools. Friends you approve can ask her library and play with her, and she is playfully possessive about you. Everybody else gets no answer.

## Set it up

You need a Discord account, Sakura from this repository, a model that is running, and about three minutes.

1. Open the [Discord Developer Portal](https://discord.com/developers/applications), choose **New Application** and give it a name. Under **Bot**, choose **Reset Token** and copy the token. Whoever has it controls the bot, so never write it into a chat.
2. In your own terminal: `sakura discord setup`. It asks for the token without showing it, installs what the bot needs, finds your user ID and the running model, switches on the **Message Content Intent**, writes `.env`, and starts the bot as a service.
3. Open the first address that it prints and add her **to your account**: her commands then work wherever you are. With the second she joins a server of yours and reads along there.
4. In the portal under **Bot**, switch **Public Bot** off and save. Now only you can add her anywhere. Setup cannot do this one for you, but it tells you whether it is done.
5. Write her a direct message. To let a friend in: `!approve @friend` in a server where she is, or `!approve` with their user ID.

You can run the setup again at any time; what is there stays. `/settings` in Discord has the switches. On the computer there are `sakura discord` for the state, and `sakura discord stop`, `start`, `restart` and `log`.

<details>
<summary>By hand, without the setup</summary>

In the portal, under **Bot**, **Privileged Gateway Intents**, switch on **Message Content Intent**. Then, with Python 3.11 or newer:

```bash
cd discord-bot
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env && chmod 600 .env     # and fill it in: every setting is explained there
.venv/bin/python bot.py
```

Invite her under **OAuth2**, **URL Generator**: `bot`, with **View Channels**, **Send Messages**, **Send Messages in Threads**, **Embed Links**, **Attach Files**, **Read Message History** and **Send Voice Messages**. Your user ID: Discord settings, **Advanced**, **Developer Mode**, then right-click your name.

</details>

## For you

- **Just write.** In direct messages you have all of her: "What do I have on Friday?", "Draw a lighthouse in a storm". In servers she answers when you say "Sakura", tag her or reply to her. Your calendar and notes stay out of servers, because everybody there could read them: ask there for something private, and she answers in your direct messages, also when she needs a yes. `!assistant on` changes that for one channel.
- **She asks before she changes something.** The card says first what will happen, and then every value. Answer `yes` or `no`; in a server as a reply to her. What cannot be taken back she only does after a yes at your computer.
- **Reminders.** "Remind me in 10 minutes to stretch", "every other Tuesday at 7", "remind @friend at 8 to join", or `/remind`. A doctor, a medicine or a funeral she only tells you alone, and without a joke. "Set a timer for 10 minutes", "snooze for an hour", "put the medicine one off by an hour" and "cancel the plumber reminder" work too. She pings you where you asked, with buttons to put it off, and asks once more after ten minutes. `/reminders` shows them and takes them away. What you put off for the third time gets a name, and a farewell when it is done. The reminders of your computer are separate: say "remind me on my computer".
- **Learn with her.** "Quiz me on biology" asks your own cards that are due, one at a time. Just write the answer. "I knew it" and "that was a guess" correct her, "stop" ends it, and after your yes she writes down how it went.
- **Pictures.** `/draw`, or tell her in direct messages. It takes about a minute. She draws no real people, except somebody you have trained a portrait of, and that only in direct messages. Nothing sexual or cruel either. She offers something else.
- **Voice.** Write "vm" anywhere in a message, and she answers with her voice. Send her a voice message, and she listens.
- **Kisses.** `flying kiss @friend`, and more after `!teach hug https://...`. "Send me a GIF of a happy cat" needs a free key from GIPHY in `.env`.
- **Her diary.** `/diary`: what she thinks of the last day. Only you can read it.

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

Added to your account, she also comes along where nobody invited her. She cannot read along there, so you use commands:

| Command | Who sees it |
| --- | --- |
| `/private` anything for the whole assistant, `/note`, `/today`, `/remind`, `/reminders`, `/diary`, `/catchup`, `/focus`, `/mood`, `/friend`, `/settings` | only you |
| `/sakura` a question, `/draw`, `/tease`, `/kiss`, `/gesture`, `/birthday`, `/poll`, `/decide` | everybody there, but only you can use them; friends have `/sakura` too |
| Right-click a message, **Apps**: ask about it, translate, draft a reply, save, remind | only you |

`/focus` guards your door: friends hear that you are busy until it is over.

## For friends

They say her name, tag her, reply to her or write to her directly. `/help` shows them what is for them.

- **Questions.** She looks in the libraries on this computer (`sakura reference add wikipedia`), then on the web, answers only from what stands there, and says where it is from. When she finds nothing, she says so. Sums, shared bills and the time in Berlin need no model.
- **The first hello.** She welcomes a new friend with two things to try and asks what they like. "Sakura, I like painting": she remembers one thing of each friend, and says so. "What do you know about me?" and "who can see what I write?" get a true answer that is not from the model.
- **Talk.** An odd question like "bear or shark?" gets an opinion. When it sounds like real danger, she sends them to people who can help. Questions about you she does not answer.
- **Limits.** 30 questions an hour for each friend (`FRIEND_QUESTIONS_PER_HOUR`). For them the program that knows your calendar and notes is never called.

**When a stranger calls her,** she stays silent and writes to you: who it was and where, with **Let them in** and **Not now**. What they wrote is neither kept nor passed on. The switch is **Tell me who calls** in `/settings`.

## Games for all of you

| Say or type | What happens |
| --- | --- |
| "Sakura, water the tree", `/tree` | A cherry tree that a server grows together. Each of you waters it once a day, and it blooms after 24 times. Whoever waters it gets a small prophecy. When two of you water it, a locked box may appear. Each of you sees only two of its four signs, so talk to each other |
| "Sakura, where is the gnome?" | Bertil, a garden gnome. One of you hides him in one of nine places, with a note. The others may look once a day, on Tuesdays twice, and learn how many steps away he is. Whoever finds him hides him next. You need not be here at the same time: she tells each of you what the other did |
| "Sakura, my excuse: the bus was a swan", "Sakura, the excuse museum" | She hangs your excuse in a museum, up to three a day. A visit shows the newest and two others. A real reason, such as an illness, she does not hang |
| "Sakura, the island" | An island that a server discovers together. Each of you goes one field a day, sees what is odd there, and gives it a name. "Forget the name Soup Bay" takes one off the map. When the map is whole, another island appears |
| "Sakura, for the jar: we laughed all evening", "Sakura, open the jar" | A jar of good moments, up to three a day from each of you. She reads one out when you ask, or when you say "what a grey day" (with "vm" aloud). "Take that out of the jar" removes the one she read last |
| "Sakura, the firsts of the year" | In January she notices who brings a server its first laugh, first complaint, first good night and seven more firsts of the year, when you say it to her. She adds one small line each time ("no more tips" keeps her quiet), and nothing when somebody is sad. The list can be seen all year |
| "Sakura, draw a fox at night" | For friends: a small picture out of emoji, at once. Real pictures only you can ask for |
| "Sakura, noughts and crosses" | For two, and you can take days for a move. Each has three signs on the board. With the fourth the oldest falls off, so there is no draw |
| "Sakura, what are we celebrating today?" | A holiday that she has made up, with its custom and its greeting. Another one each day |
| `/duel @friend` | One silly task, one line each, and she judges. She is not neutral |
| `/story` | A story line by line, with her twists. Only you can end it (`end:True`), and then have a cover drawn |
| "Sakura, twenty questions" | She thinks of a thing and answers yes or no. "We give up" ends it |
| `/quiz` | You ask for a question from her library. For everybody: `game:petals`, guess her word before seven petals are gone |
| `/title` | "Cardiologist of the Deep", for what somebody did in the last day. Friends get one a week |
| `/capsule opens:in 30 days` | You bury it, everybody puts a line in, and she opens it there on the day |
| "Sakura, the newspaper" | The Petal Post, weekly: headlines from the games, and lines that friends hand in. You can strike a line before it is printed |
| "Sakura, happy new year" | On 31 December you throw into the fire what shall stay behind. In the first week of January you make wishes, choose a word for the year, and may give her a small promise, which she asks about once |
| `/countdown`, "how long until midnight?" | Everybody sees their own clock |
| `/scores`, "what did we do today?" | Who won what, and her notes of the last day |
| `/roll`, `/ask8` | Dice, and an eight ball |

She also mentions a game when it fits what was just said: one small line under an answer, at most once a day in a server, never one that was played there in the last week, and never when somebody is sad or asks something serious. Anybody ends it with "Sakura, no more tips", and "tips please" brings it back.

**Tricks.** Whatever the model says to a friend goes through a filter before it is sent: no insults, no links that did not stand in what she read, none of her instructions, and no claims about you. A filter of words does not catch everything.

## What leaves your computer

- What is written on Discord passes through Discord, also what Sakura tells you about your day. Whoever gets into your Discord account can ask her what you can ask her: use two-factor sign-in.
- The words of a question that the libraries do not answer go to your own search service and from there to search engines. She only reads. `!web off` ends it.
- For GIFs, a few words go to GIPHY.
- The model, the libraries and the voice run here.

## What she keeps, and for how long

All of it lies in this folder as small files, and Git ignores it. Conversations and a card quiz that is not finished are only in memory, and end with a restart. When somebody is sad, she is gentle for half an hour and makes no jokes. That is not written down either.

| File | What is in it | How long |
| --- | --- | --- |
| `.env` | the token and your settings | until you change it |
| `allowlist.json`, `persona.json`, `places.json`, `gestures.json` | what you set with commands | until you change it |
| `reminders.json` | what is set, what rang in the last week, her last sixty lines, and the last twenty that had a name and are done | until done or taken away |
| `friends.json` | scores, titles, what you taught her about somebody, and one thing that each friend likes | titles and facts: until `/friend @friend forget:True`. What they like: until they say "forget me". Scores stay |
| `hints.json` | for each server: which games were played on which day, and when she last mentioned one, and whether tips are switched off. No names | a week; that they are off: until "tips please" |
| `day.json` | what she saw in servers when she was called, prophecies, a game of twenty questions, your closed door | 24 hours |
| `garden.json`, `boxes.json` | the trees, and what was found under them | stays |
| `stories.json` | the open stories, and the last five that ended | until pushed out by newer ones |
| `capsules.json` | the letters | until opened or thrown away |
| `questions.json` | the question of the day and its answers | until the next question |
| `post.json` | lines for the newspaper, and who wants to be left out | lines: until the edition after theirs |
| `january.json` | promises, and the word for the year | a promise: until it is answered, four weeks at most. Votes: until they are counted, 1 February at the latest. The word: until 7 January of the next year |
| `crosses.json` | the open boards: who plays, and the last moves | until somebody wins, or two weeks after the last move |
| `jar.json` | the good moments, who put them in, and when each was read | a year, at most 80 in a server |
| `island.json` | the map, the names, who gave them, and who went today | stays, until the next island begins |
| `firsts.json` | for each server the firsts of the year: which one, whose, and on which day. Not what was said | until the year ends |
| `museum.json` | the excuses, who said them, and the plates | 90 days, at most 24 in a server |
| `gnome.json` | where the gnome is, the note, who hid, looked and found last, and his name | the note: until he is hidden again, or for two weeks. His name stays |
| `year.json` | wishes for the new year, and how many things were burned | shown again a year later, then deleted with the next wish or fire |
| `knocks.json` | the user IDs of strangers who called her, and of friends she has welcomed | strangers: a day, or a week after **Not now**, until the next one calls |

A friend can say "Sakura, forget me" (no newspaper, no promise, no word, no gnome with a note, no excuse in the museum, no moment in the jar, no name on the island or in the list of firsts, no open board, nothing that they like) or "forget my promise". `/friend @friend forget:True` does the same for them and deletes title and facts too.

The files stay small: a year with 40 busy servers makes about two megabytes. Each is written whole or not at all, so a power cut leaves the last good one.

If a file is damaged all the same:

- **A file of the games:** she keeps what she can read and goes on. The old file stays beside it as `*.json.broken`, and `/settings` names it. Only of `day.json` there is no copy, because it holds one day.
- **`allowlist.json`, `persona.json`, `places.json`, `gestures.json`:** she does not start, so that nobody is let in by mistake. `sakura discord log` names the file. Repair it or delete it.

## When something is wrong

`sakura discord log` shows what the bot says.

- **"The language model does not answer right now"**: she waited 90 seconds for it. Is it running, and is `LLM_MODEL` in `.env` spelled as the server shows it?
- **No answer to a friend**: `!allowed` shows who is on the list. In a server they must call her.
- **No answer in one channel**: Discord does not let her write there. She tells you which permissions are missing.
- **No voice**: `bash scripts/install-voice.sh`. A sound file instead of a voice message: the server does not allow **Send Voice Messages**.
- **Only you see an answer that was for all**: that server forbids such apps to speak in public.
