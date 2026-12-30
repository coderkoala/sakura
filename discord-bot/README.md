# Discord bot

A bot that answers you and the friends you approve, with a language model on your own computer. Everybody else is ignored, in servers and in direct messages.

It stands apart from the rest of Sakura: it talks to the model server only. It has none of Sakura's tools, so nobody on Discord can reach your notes, calendar or files through it.
The model runs on your computer, but what is written on Discord passes through Discord.

## 1. Make the bot at Discord

1. Open the [Discord Developer Portal](https://discord.com/developers/applications) and choose **New Application**.
2. Under **Bot**, choose **Reset Token** and copy the token. Whoever has it controls the bot.
3. On the same page, under **Privileged Gateway Intents**, switch on **Message Content Intent**. Without it the bot does not start.
4. To use it in a server: under **OAuth2**, **URL Generator**, tick `bot`, then **View Channels**, **Send Messages**, **Send Messages in Threads** and **Read Message History**. Open the address it shows and pick the server.
   For direct messages, you and your friends must share a server with the bot.
5. Your own user ID: in Discord's settings, **Advanced**, switch on **Developer Mode**. Then right-click your name and choose **Copy User ID**.

## 2. Set it up

It needs Python 3.11 or newer.

```bash
cd discord-bot
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
chmod 600 .env
```

Fill in `.env`:

| Name | What it is |
| --- | --- |
| `DISCORD_TOKEN` | the token from step 2 |
| `OWNER_ID` | your user ID |
| `ALLOWED_USER_IDS` | friends who get an answer, separated by commas; may stay empty |
| `LLM_BASE_URL` | the model server, with `/v1` at the end: Sakura's own `http://127.0.0.1:8080/v1`, Ollama `http://localhost:11434/v1`, LM Studio `http://localhost:1234/v1` |
| `LLM_MODEL` | the model's name; `curl http://127.0.0.1:8080/v1/models` shows it |

The rest has standard values: `HISTORY_MESSAGES` (10), `LLM_MAX_TOKENS` (1500), `LLM_TIMEOUT_SECONDS` (300), `LLM_API_KEY` (none).

## 3. Start it

```bash
.venv/bin/python bot.py
```

It runs until you press Ctrl+C.

## Talking to it

In a direct message, just write. In a server, mention it or reply to one of its messages. It shows that it is typing while the model works, and sends a long answer in several messages.

It remembers the last 10 messages (`HISTORY_MESSAGES`) of each direct message and each channel, until it is restarted. In a channel only what approved people say to it is remembered.

Only you can use these:

| Command | What it does |
| --- | --- |
| `!approve <user_id>` | answer this person from now on; a mention works too |
| `!revoke <user_id>` | no longer answer them, also when they are in `.env` |
| `!allowed` | who gets an answer |
| `!clear` | forget the conversation here; `!clear all` forgets every one |
| `!persona <system_prompt>` | how the assistant speaks for you; alone it shows the present text, `!persona reset` takes the standard one |
| `!help` | this list |

`!approve` and `!revoke` are kept in `allowlist.json`, the persona in `persona.json`. Git ignores both, and `.env`.

## When something is wrong

- **"The language model does not answer right now"**: the reason is in the terminal. Is the model server running, and is `LLM_MODEL` spelled as the server shows it?
- **The answer was empty**: a model that thinks before it answers used up all its room. Raise `LLM_MAX_TOKENS`.
- **No answer at all**: the person is not approved, or in a server the bot was neither mentioned nor replied to. The bot says nothing to people who are not approved.
- **Slow**: the model answers one after the other. When Sakura uses the same server, they wait for each other.
