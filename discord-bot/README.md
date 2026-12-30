# Sakura on Discord

A bot on your own computer. For you it is Sakura herself: warm, always answering, with your calendar, notes and tools. For friends you approve it is a reference desk that is playfully possessive about you. Everybody else is ignored, in servers and in direct messages.

## Set it up

You need a Discord account, Sakura from this repository, and about three minutes.

1. Open the [Discord Developer Portal](https://discord.com/developers/applications), choose **New Application** and give it a name. Under **Bot**, choose **Reset Token** and copy the token. Whoever has it controls the bot, so never write it into a chat.
2. In your own terminal:

   ```bash
   sakura discord setup
   ```

   It asks for the token without showing it. Then it installs the packages, finds your user ID, switches on the **Message Content Intent**, picks the model that is running, writes `.env`, and starts the bot as a service.
3. Open the first address that it prints and add her **to your account**: her commands then work wherever you are. With the second she joins a server of yours and reads along there.
4. **Make her private.** In the portal under **Bot**, switch **Public Bot** off and save. Discord lets only you do that; setup has prepared the rest and tells you whether it is done. From then on nobody but you can add her anywhere, whoever finds the address. She is in no directory either way.

Afterwards: `/settings` in Discord shows how she is set up, with switches. On the computer there are `sakura discord` for the state, and `sakura discord stop`, `start`, `restart` and `log`.

Run the setup again at any time; what is there stays.

<details>
<summary>By hand</summary>

In the portal, under **Bot**, **Privileged Gateway Intents**, switch on **Message Content Intent**. Then, with Python 3.11 or newer:

```bash
cd discord-bot
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env && chmod 600 .env     # and fill it in
.venv/bin/python bot.py
```

Invite it under **OAuth2**, **URL Generator**: `bot`, with **View Channels**, **Send Messages**, **Send Messages in Threads**, **Embed Links**, **Attach Files**, **Read Message History** and **Send Voice Messages**. Your user ID: Discord settings, **Advanced**, **Developer Mode**, then right-click your name.

</details>

The settings in `.env`: `DISCORD_TOKEN`, `OWNER_ID`, `OWNER_NAME`, `ALLOWED_USER_IDS`, `LLM_BASE_URL` (Sakura's own server, Ollama `http://localhost:11434/v1`, LM Studio `http://localhost:1234/v1`), `LLM_MODEL`, `GIPHY_API_KEY` (free, for GIFs), and limits that are explained there. Sakura herself, in direct messages, uses the model of her own configuration.

## What you can do

- **Just write.** In direct messages you have all of Sakura: "What do I have on Friday?", "Take milk on my shopping list", "Draw a lighthouse in a storm" (the picture comes here too).
- **She asks before she changes something.** Answer `yes` or `no`; in a server as a reply to her. What cannot be taken back, such as deleting for good, she only does after a yes at your computer.
- **Her cards say first what will happen,** and below it every value, one to a line. In `/private` she asks with two buttons.
- **Learn with her.** "I have a biology exam on 14 January", "make three flashcards: ...", and then "quiz me on biology" or "quiz me". She asks the cards that are due, one at a time. Just write the answer; in a server reply to the card. Ask something else in between, and the open card comes back. "I knew it" and "that was a guess" correct her, "stop" ends it. At the end you get your result, a school report from three cards on, and after your yes she writes down how it went, so that each card comes back on its day. If you gave no yes, "write it down" asks again. Only you get this, in direct messages and where `!assistant on` is set. A restart forgets a round that is not finished, but no card.
- **In servers** she answers when you say "Sakura" (a "sakrua" counts too), tag her or reply to her, and keeps out of the rest. `!listen` makes her answer everything you write in a channel. Your calendar and notes stay out of it, because everybody there could read them; `!assistant on` changes that for one channel.
- **Reminders.** "Remind me in 10 minutes to stretch", "tomorrow at 9", "every other Tuesday at 7", or `/remind`: she pings you where you asked for it, with buttons for done, 10 minutes, an hour and tomorrow. "Remind me again in an hour" puts the last one off, and "Sakura, remind @friend at 8 to join" pings them. `/reminders` shows them and takes them away; in a server, "my reminders" only shows those of that channel. If you ignore one, she asks once more after ten minutes; write "done", or switch it off in `/settings`. When the computer was asleep, she says for when it was, and when Discord never took one, "my reminders" says so. They are apart from the reminders of your computer; for one of those say "remind me on my computer", or use `/private`.
- **The lodgers.** What you put off for the third time moves in and gets a name, like Baron Waffle. It comes back under that name, and gets a farewell when you are done. Only in private, and never for a doctor or a medicine.
- **Voice.** Write "vm" or "voice" anywhere in a message, and the answer is a voice message in her own voice. "voice please" says the last answer again. A long answer, a table or code also comes as text, and she says so when she has no voice. Send her a voice message, and she listens and answers with one.
- **Flying kiss.** `flying kiss @friend` tags them with a GIF. Teach her more: `!teach hug https://klipy.com/gifs/...`, then `hug @friend`. In a server she needs the tag or her name. Try `flying kiss @Sakura` too.
- **The tree.** "Sakura, water the tree", or `/tree`: a cherry tree that everybody in a server grows together, with one watering a day for each person. Animals move in, and after 24 waterings it blooms for three days. While it blooms, you have a button to draw it, with the animals that live there: you see the words first and the picture second, and only then everybody. If you forget the tree, nothing bad happens. `/tree name:Bholu` gives it a name.
- **Duels.** `/duel @friend` gives you both a silly task. Each writes one line in secret, and she judges them after at most five minutes. She is not neutral, and says how much. `/duel @Sakura` fights her instead.
- **A story together.** `/story` begins one, or shows where it stands. Everybody you approved can add a line with the button, and after every two lines she brings a twist. `/story end:True` lets her write the last line and hands out the whole book as a file; at 40 lines she ends it herself. `/story undo:True` tears out the last line. Both are only for you.
- **A cover for the story.** Under a finished story is a button that only you can press. You see the exact words first and the picture second, and the others see it after your second yes. She asks for no people, but now and then the picture program adds a stranger: then say no.
- **Question of the day.** `!question 18:00` in a channel: she asks something small every day, and you and your friends answer with the button or a reply. The next day she says which answer she liked best. When two questions in a row get no answer she is quiet, until somebody answers or you set the time again. `!question off` ends it. It is off everywhere until you switch it on.
- **What did we do tonight?** Ask it in a server, and she reads from her notes of the last day in that channel, at once.
- **Twenty questions.** Say "Sakura, twenty questions", or `/quiz game:twenty`. She thinks of a thing from her own list and answers yes, no, or that she is not sure, which costs nothing. Ask with the button or in the channel ("Sakura, is it alive?"), in turn; "we give up" ends it. A restart does not. The local model only compares a question with written facts about the thing; in a trial 2 of 402 answers were wrong.
- **How long until ...?** "Sakura, how long until midnight?", "what time is it?": everybody sees their own clock. When you ask for a countdown ("countdown to the new year", or `/countdown`) where she is a member, she calls it out there when it is time, without a ping.
- **The box under the tree.** When two people water the tree, a box appears one day, with four signs on its lock. Whoever presses **The box** learns one sign a day, and two at most, so nobody can open it alone: tell each other. Everybody has one try a day, and all see how many signs were right. What was in it stays under the tree, and some days later the next one comes.
- **Petals that tell the future.** Whoever waters the tree gets one with a small prophecy, once a day: "Before the day is over you will be called something new." She watches. When it comes true, in a duel, a title, a kiss, the story or an answer of hers, she says that she told you so. `/scores` counts them.
- **One petal for two.** When two of you water the tree on the same day, their petals can be two halves of one. That prophecy only comes true together: in a duel with each other, or when both write a line of the story. Then a lantern hangs in the tree until it has bloomed.
- **The turn of the year.** Say "Sakura, happy new year" on 31 December: whoever likes writes down what shall stay in the old year, and she burns it. Only the number is kept. In the first week of January everybody can hang a wish in the tree, for all to read, and on the next 31 December she shows them again. The page shows where in the world the new year is already: a friend who is ahead may wish earlier, and the fire burns until the old year is over everywhere. `/tree` has a button for it on these days. She posts nothing by herself, unless you asked for a countdown.
- **A small promise.** In the first week of January: "Sakura, a small promise", or the button under "happy new year". A friend writes one line, and only if they press **Yes, ask me once** does she keep it. When they call her there after a week, she asks once how it is going, without saying aloud what it is. She pings nobody for it. Lines about body, health or money she does not take. It is deleted with the answer, a week after her question, or four weeks after it was written when they never came.
- **A word for the year.** "Sakura, the word of the year": in the first week of January each of you gives one word and has one vote for somebody else's. Whoever asks after 7 January makes her count, and she writes a motto for it. Names, votes and the other words are deleted then, or on 1 February at the latest. The word stays until 7 January of the next year. "Sakura, forget my promise" (or "my word") deletes both at any time, and so do "forget me", `!revoke` and `/friend @friend forget:True`.
- **Guess my word.** `/quiz game:petals`: she thinks of a word, and everybody here guesses letters or all of it together. Each wrong guess costs a petal, and there are seven. Friends can begin one too.
- **Titles.** `/title @friend` makes somebody "Cardiologist of the Deep", or whatever fits what they did in that channel in the last day. Words that they wrote do not get into it. She greets them with it, and has a small running joke with them from then on. Friends can ask for their own, once a week, and give it back. `/friend @friend` shows you the title and the joke; `/title @friend forget:True` deletes them.
- **Time capsules.** `/capsule opens:in 30 days name:What we hope for`, in a server where she is a member. Everybody you approved puts one line in, nobody sees it, and on the day she opens it there and tags those who wrote. `/capsule` alone shows what is buried, and throws one away. If the channel is gone by then, you get it as a direct message.
- **The Petal Post.** Say "Sakura, the newspaper" in a server: headlines about the games, the mood as a weather report, a tiny advertisement and a correction. The program writes the headlines, from what she has noted in that server anyway: duels, guessing games, waterings and story lines of the last day, and of the week the tree, the box, titles, capsules and wishes. Questions, talk, kisses and private channels are not in it. The local model only makes up the weather and the advertisement, and sees no names. There is a new edition when you ask after a week or more. With **Hand in a line** each friend gets one line into the next edition, with their name. You get it as a direct message first, with **Strike it**, and have at least twelve hours; **Editor's desk** shows you all of them. Who says "Sakura, leave me out of the newspaper" is not in it, and `/friend @friend forget:True` does the same.
- **Her secret diary.** `/diary`: what she thinks of the last 24 hours. Only you can read it. What happened is written by the program; only the feelings are hers. It only holds what happened in servers when she was called, no direct messages, and `!clear all` empties it.
- **GIFs.** "Send me a GIF of a happy cat", or `!gif happy cat`.

| Command, only for you | What it does |
| --- | --- |
| `!approve <user_id>`, `!revoke <user_id>`, `!allowed` | who else gets an answer; a mention works too |
| `!clear`, `!clear all` | forget the conversation here, or every one |
| `!persona <system_prompt>`, `!persona reset` | how she speaks for you |
| `!listen`, `!quiet` | in this channel: answer all you write, or only when called |
| `!assistant on`, `off` | the whole assistant in this channel too |
| `!web on`, `off` | whether she may look things up on the internet |
| `!reminders on`, `off` | the reminders of your computer also come as a direct message |
| `!morning 07:30`, `off` | what your day holds and what she will ping you about, every morning, up to three hours later when the computer slept |
| `!teach <name> <link>`, `!gestures` | gestures for `<name> @friend` |
| `!question 18:00`, `off` | a question of the day in this channel |
| `!status`, `!help`, `!help setup` | how things are, what there is, and what you can set. `/help` shows everybody what is for them |

## Take her along

Added to your account, she comes with you into every server, group and direct message, also where nobody invited her. She cannot read along there; you call her:

| | Who sees it |
| --- | --- |
| `/sakura` what you want to know or say | everybody. Your calendar and notes stay out of it |
| `/private` anything for the whole assistant | only you, with **Yes** and **No** before a change |
| `/draw` a picture in your words, drawn on your computer | everybody |
| `/tease` somebody: a compliment, a roast, or a little jealousy | everybody, and it tags the person |
| `/kiss`, `/gesture` | everybody, and it tags the person |
| `/quiz` a question from her library with four buttons; `/scores` keeps count | everybody here can tap |
| The games above | everybody; you and your friends can play, and only you can bury a capsule |
| `/remind`, `/diary` | only you. The ping comes there if she is a member, or else as a direct message |
| `/poll`, `/decide`, `/roll`, `/ask8`, `/countdown` | everybody |
| `/birthday` somebody: she wishes them well every year at nine | everybody, on the day |
| `/friend` teach her something about somebody, for `/tease` | only you |
| `/focus` 25 minutes: she guards the door, tells friends that you are busy, and pings you at the end. `/focus 0` opens the door early | only you |
| `/mood` sweet, sassy, sleepy, dramatic, formal, pirate | only you |
| `/note`, `/today` your inbox and your day | only you |
| `/catchup` what was said here lately, where she is a member | only you |
| `/settings` | only you |
| Right-click a message, **Apps**: **Ask Sakura about it**, **Translate**, **Draft a reply**, **Save to my notes**, **Remind me about it** | only you |
| Right-click a person, **Apps**, **Flying kiss** | everybody |

A server can forbid such apps to answer in public; then only you see the answer. She cannot be an ordinary user account: Discord forbids programs to run those, and closes them.

## Somebody calls her and gets no answer?

They are not on your list. She does not answer them, but she writes to you, privately: who called, where, and two buttons. **Let them in** puts exactly this person on the list, **Not now** keeps her silent about them for a week. It works in a server, for a tag, a reply, or her name at the beginning or end, and when they write to her directly. You hear about each person once a day and about five people a day at most. What they wrote is neither kept nor passed on. The switch is **Tell me who calls** in `/settings`.

By hand: `!approve @friend` in a server where she is, or `!approve` with their user ID. `!allowed` shows who is on the list and who called in vain.

## What friends get

They say her name, tag her, reply to her, or write to her directly. The first time, she welcomes them and says what to try.

- **Sums and clocks.** "We are 7 people and it cost 2450, how much each?", then "and if only 6 pay?"; "what time is it in Berlin?". These need no model. When something electric smells burnt or smokes, she says first to pull the plug.
- **Questions.** She looks in the libraries on this computer (`sakura reference add wikipedia`), then on the web, answers only from what stands there, and says where it is from. For "my dishwasher is not draining" she reads the repair guide, if you have that library, and begins with its warnings. A question in another language is translated first and answered in that language. When she finds nothing, she says so.
- **Talk.** She is kind, and polite, and an odd question like "bear or shark?" gets an opinion, not a fact. When it sounds like real danger, she sends them to people who can help; that is kept nowhere. Questions about you she does not answer.
- **Games.** All of the above, and `/help`, `/roll`, `/ask8`, `/countdown` and `/scores`. She understands "watre teh tree".

Each friend has 30 questions, duels and story lines an hour (`FRIEND_QUESTIONS_PER_HOUR`). Hello, thanks, "help" and plain sums ("half of 750", "split 3400 between four people") need no model and do not count, and she says when they can ask again.

Nothing of yours is within their reach: for them the program that knows your calendar and notes is never called.

## What leaves your computer

- What is written on Discord passes through Discord, also what Sakura tells you about your day.
- With `!web on`, which is the standard, the words of a question go to your own search service (SearXNG) and from there to search engines. She only reads: no forms, no logins, no posts.
- For GIFs, a few words go to GIPHY.
- The model, the libraries, the voice and the recognition of speech run here.

Whoever gets into your Discord account can ask Sakura what you can ask her. Use two-factor sign-in there.

## Files

`allowlist.json`, `persona.json`, `places.json`, `reminders.json`, `friends.json`, `garden.json`, `stories.json`, `capsules.json`, `questions.json`, `boxes.json`, `post.json`, `january.json` and `gestures.json` keep what you said with commands and what the games need. `reminders.json` also holds what rang in the last week, her last sixty lines, and the names of the last twenty lodgers. `day.json` holds what she saw in servers in the last 24 hours, the petals, a game of twenty questions that is going on, when she last showed the page of the new year, and until when she guards your door, so a restart forgets none of it. What is older than a day is deleted from the file. `post.json` holds the lines for the newspaper until the edition after theirs, how the tree stood, and who wants to be left out; the headlines are not kept. `january.json` holds the small promises and the word for the year, as long as it says above. `year.json` holds the wishes for the new year for a year, and how many things were burned. `knocks.json` holds the numbers of people who called her in vain, and of those she has welcomed. Git ignores them all, and `.env`. Conversations are in memory only and end with a restart. After a year of daily use all of these files together stay below a quarter of a megabyte. A title is kept with the thing it was given for, and that can be a question somebody asked in that channel.

A damaged file of the games does not stop her: she keeps what can be read, puts the old file aside as `*.json.broken`, and `/settings` names it. A damaged `allowlist.json` does stop her, so that nobody gets in by mistake.

## When something is wrong

`sakura discord log` shows what the bot says.

- **"The language model does not answer right now"**: she waited 90 seconds for the model server; friends hear "One moment" after twelve. Is it running, and is `LLM_MODEL` spelled as the server shows it?
- **A sound file instead of a voice message**: the server does not allow **Send Voice Messages**.
- **No voice**: `bash scripts/install-voice.sh`.
- **No answer to a friend**: they are not approved, or in a server did not call her. `!allowed` shows who is.
- **No answer in one channel**: Discord does not let her write there. She tells you once a day, with the permissions that are missing.
