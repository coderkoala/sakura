"""What the owner sets with `!approve` and the other commands, and the help. A part of the bot."""

import logging
import re
import time
from datetime import datetime

import discord

import daily
import play
from brain import BROKEN, clock, pieces, user_id

log = logging.getLogger("bot")
COMMANDS = ("approve", "revoke", "allowed", "clear", "persona", "quiet", "listen", "assistant", "web", "reminders", "morning", "status", "teach", "gestures", "question", "help")
HELP = """**Talk.** In direct messages just write, in a server say my name. Anywhere else: `/sakura`, or `/private` with your calendar. "Quiz me" asks your own cards, and with "vm" I use my voice
**Remember.** "remind me in 10 minutes to stretch", "move it to seven", "focus for 25 minutes", or `/remind`, `/reminders`, `/note`, `/today`, `/focus`, `/birthday`, `/countdown`
**Play.** `/duel`, `/tree`, `/story`, `/title`, `/capsule`, `/quiz`, `/poll`, `/scores`, "the island", "open the jar", "where is the gnome?". Quick: `/decide`, `/roll`, `/ask8`
**For somebody.** `/kiss`, `/gesture`, `/tease`, `/friend` (what I know about them), `/draw`
**Read for you.** `/catchup`, or right-click a message, Apps: translate, draft a reply, save, remind
**Only mine.** `/diary`. No.
**Set me up.** `/settings`, `/mood`, `!approve @friend`. The rest: `!help setup`, `!help friends`"""
HELP_SETUP = """**People:** `!approve @friend` lets somebody in, `!revoke` ends it, `!allowed` shows who is in
**This channel:** `!listen`: I answer all you write. `!quiet`: only when you call me. `!question 18:00`: a question every day. `!assistant on`: your calendar and notes here too, and everybody can read it
**Me:** `!persona` how I speak, `!teach hug https://...` a gesture, `!gestures` all of them, `!clear` forgets this conversation
**The rest:** `!web on` the internet, `!reminders on` those of your computer, `!morning 07:30` your day, `!status` how things are
With `off` instead of a time or `on`, it stops."""


class Orders:
    async def command(self, message: discord.Message) -> bool:
        """Whether the message was a command. Only called for the owner."""
        match = re.match(r"!(\w+)(?:\s+(.*))?$", self.without_me(message.content), re.S)
        if match is None or match[1].lower() not in COMMANDS:
            return False
        for piece in pieces(self.run_command(match[1].lower(), (match[2] or "").strip(), message.channel.id)):
            await message.channel.send(piece)
        return True

    def run_command(self, name: str, rest: str, conversation: int) -> str:
        try:
            then = {"approve": lambda: self.let_in(name, rest), "revoke": lambda: self.let_in(name, rest), "allowed": self.allowed, "clear": lambda: self.forget(rest, conversation), "quiet": lambda: self.listens(False, conversation), "listen": lambda: self.listens(True, conversation),
                    "assistant": lambda: self.whole_assistant(rest.lower(), conversation), "web": lambda: self.switch(name, rest.lower()), "reminders": lambda: self.switch(name, rest.lower()), "morning": lambda: self.mornings(rest.lower()),
                    "question": lambda: self.daily_question(rest.lower(), conversation), "teach": lambda: self.teach(rest), "gestures": self.taught, "status": self.status, "persona": lambda: self.speak_like(rest)}
            if name in then:
                return then[name]()
        except ValueError as exc:
            return f"Nothing has changed: {exc}."
        except OSError as exc:
            return f"Nothing has changed: it could not be written down ({exc.strerror})."
        return play.HELP_FRIENDS.format(owner=self.settings.owner_name) if rest.lower().startswith("friend") else HELP_SETUP if rest.lower().startswith("set") else HELP

    def allowed(self) -> str:
        people = self.allowlist.everybody()
        called = [each for each in self.knocks.lately(time.time()) if not self.allowlist.allows(each) and each not in self.allowlist.revoked]
        return "\n".join([*(["Besides you:", *(f"- <@{each}> `{each}`" for each in people)] if people else ["Only you. To everybody else I am silent."]),
                          *(["Called me in vain since yesterday:", *(f"- <@{each}> `{each}`" for each in called)] if called else []),
                          "To let somebody in: `!approve @friend` in a server where I am, or `!approve` with their user ID. `!revoke` takes them off again."])

    def listens(self, on: bool, conversation: int) -> str:
        self.places.set("listen", conversation, on)
        return "I answer everything you say here." if on else "In this channel I only answer when you say my name, tag me or reply to me."

    def taught(self) -> str:
        return "\n".join(f"- {each}: <{url}>" for each, url in sorted(self.gestures.all().items())) or "None. Teach me one: `!teach hug https://...`"

    def help_for(self, who: int) -> str:
        return HELP if who == self.settings.owner else play.HELP_FRIENDS.format(owner=self.settings.owner_name)

    def let_in(self, name: str, rest: str) -> str:
        if (who := user_id(rest)) is None:
            return f"Say it with a user ID: `!{name} 123456789012345678`"
        if who == self.settings.owner:
            return "That is you. You always get an answer."
        if name == "approve":
            if self.allowlist.allows(who):
                return f"`{who}` got answers already."
            self.knocks.let_in(who)
            self.allowlist.approve(who)
            return f"`{who}` gets answers now."
        self.leave_games(who)
        self.knocks.let_in(who)  # whoever comes back is welcomed again
        return f"`{who}` gets no more answers." if self.allowlist.revoke(who) else f"`{who}` got no answers anyway."

    def forget(self, rest: str, conversation: int) -> str:
        if rest and rest.lower() != "all":
            return "`!clear` forgets the conversation here, `!clear all` every one."
        which = None if rest else conversation
        self.memory.clear(which)
        self.lately.clear(which)
        self.last = {} if rest else {each: said for each, said in self.last.items() if each != conversation}
        if rest:
            self.day.clear()
        if self.assistant is not None:
            self.assistant.thread.submit(self.assistant.forget, which)
        self.learning.drop(which)
        return "Every conversation is forgotten." if rest else "This conversation is forgotten."

    def whole_assistant(self, rest: str, conversation: int) -> str:
        if rest not in ("on", "off"):
            return f"`!assistant on` or `!assistant off`. In this channel it is {'on' if self.places.has('assistant', conversation) else 'off'}. In direct messages you always have all of me."
        self.places.set("assistant", conversation, rest == "on")
        return "You have all of me here now. Everybody in this channel can read what I tell you about your day." if rest == "on" else "Here I only talk and look things up. The rest is for our direct messages."

    def teach(self, rest: str) -> str:
        what, _space, url = rest.rpartition(" ")
        if not what:
            return "`!teach hug https://...`, or `!teach hug off`"
        self.gestures.teach(what, "" if url.lower() == "off" else url.strip("<>"))
        return f"I no longer know “{what.lower()}”." if url.lower() == "off" else f"Learned. Now say: {what.lower()} @somebody"

    def switch(self, name: str, rest: str) -> str:
        if rest not in ("on", "off"):
            return f"`!{name} on` or `!{name} off`. It is {'on' if self.places.kept[name] else 'off'}."
        self.places.change(name, rest == "on")
        if self.assistant is not None and name == "web":
            self.assistant.web = rest == "on"
        return {"web": ("I may look things up on the internet now. I only read there.", "I stay offline and use what is on this computer."),
                "reminders": ("Your reminders come here too now.", "Your reminders stay on your computer."),
                "nag": ("When you ignore a reminder, I ask once more.", "I remind you once, and not again."),
                "knock": ("I tell you when somebody calls me who is not on my list.", "I keep it to myself when strangers call me.")}[name][rest == "off"]

    def mornings(self, rest: str) -> str:
        at = clock(rest)
        if at is None and rest != "off":
            now = self.places.kept["morning"]
            return f"`!morning 07:30` or `!morning off`. It is {'at ' + now if now else 'off'}."
        self.places.change("morning", at[0] if at else "")
        return f"Every morning at {at[0]} I tell you what your day holds." if at else "No more good mornings from me."

    def daily_question(self, rest: str, channel: int) -> str:
        at, one = clock(rest), self.questions.kept.get(str(channel))
        if rest == "off":
            self.questions.keep(channel, None)
            return "No more questions of the day here."
        if at is None:
            now = "off" if one is None else f"at {one['at']}" + (", but I am quiet, because nobody answered the last two. An answer or a new time wakes me" if one["ignored"] >= daily.IGNORED else "")
            return f"`!question 18:00` or `!question off`. In this channel it is {now}."
        if self.get_channel(channel) is None:
            return "That only works in a server where I am a member."
        self.questions.switch(channel, at[0], datetime.now())
        return f"Every day at {at[0]} I ask something here, and you and your friends can answer. When nobody answers two of them, I am quiet."

    def status(self) -> str:
        kept = self.places.kept
        return "\n".join([
            f"Sakura: {'connected' if self.assistant else 'not found, plain conversation only'}", f"Model: `{self.settings.model}` at {self.settings.base_url}",
            f"Internet: {'on, reading only' if kept['web'] else 'off'}. GIFs: {'on' if self.settings.giphy_key else 'off, no key'}",
            f"Reminders of the computer: {'on' if kept['reminders'] else 'off'}. Good morning: {kept['morning'] or 'off'}. Mood: {kept['mood']}. Asking again when you ignore a reminder: {'on' if kept['nag'] else 'off'}", (f"Friends: {many}, up to {self.settings.per_hour} questions an hour each" if (many := len(self.allowlist.everybody())) else "Friends: nobody yet, so I answer only you. `!approve @friend` lets somebody in") + f". Telling you when somebody else calls me: {'on' if kept['knock'] else 'off'}",
            *([f"Damaged files that I put aside: {', '.join(BROKEN)}"] if BROKEN else [])])

    def speak_like(self, rest: str) -> str:
        if not rest:
            return f"This is how I speak for you:\n{self.persona.text}"
        self.persona.reset() if rest.lower() == "reset" else self.persona.set(rest)
        self.find_voice()
        return "Noted. It counts from the next answer on. `!clear all` makes me forget how I spoke before."
