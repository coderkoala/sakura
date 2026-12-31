"""Which tools a sentence is probably about, where none of its words is in their names: "What do I have tomorrow?" does not say calendar.

This only puts tools on the short list that the model sees with a request, first the surest. The model decides, and policy asks, as always.
A tool that is missing there costs a second look, which is a second or more of silence for somebody who speaks.
"""

import re

from .later import Pattern

DAY = r"(?:today|tonight|tomorrow|(?:this|next) (?:week|month|morning|afternoon|evening|weekend)|(?:the |my )?(?:weekend|week|morning|afternoon|evening)|(?:mon|tues|wednes|thurs|fri|satur|sun)day|\d{1,2}(?::\d\d)? ?[ap]m|(?:on|by) the \w+)"
ASKS = r"^(?:so |and |ok(?:ay)? |hey )*(?:what|when|how|who|which|where|do|does|did|am|is|are|have|has|was|can|could|show|tell|read|summari[sz]e)\b"
MAKES = r"\b(?:put|schedule|book|arrange|plan|set up|fit in|block|reserve|i have|i've got|i am meeting|i'm meeting|i'm seeing|there is|there's|add)\b"
MOVES = r"\b(?:move|push|postpone|reschedule|shift|delay|put off|bring forward|change|make)\b"

TABLE: tuple[tuple[str, tuple[str, ...]], ...] = tuple((pattern, tools) for pattern, tools in (
    (r"\blooking forward to\b.*\?|\bwhat(?:'s| is| do i have) (?:ahead|coming|planned|in store)\b.*\b(?:year|months?)\b", ("reminder.list", "calendar.list", "goals.list", "contacts.birthdays")),
    (r"\bremind(?:er)? (?:me|us)\b|\bset (?:a|an|the|my) (?:timer|alarm|reminder)\b|\bwake me\b|\bdon'?t let me forget\b|सम्झाऊ|सम्झाउ", ("reminder.set",)),
    (r"\b(?:lock|pause|stop|play|mute|unmute|sleep)\b.*\b(?:in (?:\w+ ){1,3}(?:minutes?|hours?)|in half an hour|at \d|at (?:noon|midnight)|later)\b", ("time.later",)),
    (r"\b(?:not|except|only)\b.*\bon \w+days?\b", ("reminder.move", "reminder.cancel")),
    (r"\bskip\b", ("reminder.cancel", "calendar.cancel")),
    (r"\b(?:cancel|delete|remove|forget|drop|clear|stop)\b.*\b(?:reminders?|alarms?|timers?)\b", ("reminder.cancel", "reminder.list")),
    (MOVES + r".*\b(?:reminders?|alarms?|timers?)\b", ("reminder.move",)),
    (r"\b(?:cancel|delete|remove|drop|clear|call off)\b.*\b(?:" + DAY + r"|appointment|meeting|event|call|everything|calendar)\b", ("calendar.cancel", "calendar.list")),
    (MOVES + r".*\b(?:" + DAY + r"|hours?|minutes|earlier|later|noon)\b|^(?:and )?(?:add|note) that (?:it'?s|it is|we meet|the meeting is) (?:at|in)\b", ("calendar.move",)),
    (ASKS + r"(?!.*\b(?:weather|rain|cold|hot|spen[dt]|due|news|remind)\b).*\b(?:i|my|we|our|me|there|busy|free|planned|look)\b.*\b" + DAY + r"\b|" + ASKS + r".*\b(?:does|is) " + DAY + r" look\b|\b(?:my|the) (?:calendar|schedule|agenda|day|week)\b"
     r"|(?:आज|भोलि|पर्सि|यो हप्ता).*(?:के|कति)", ("calendar.list",)),
    (r"^(?:so |and |ok(?:ay)? )*(?:what|when|did|does|do|has|have|is|was|read|show|open|how much)\b.*\b(?:e-?mails?|mail|write|wrote|written|want|wants|ask|asks|asked|sent me|send me)\b", ("mail.read",)),
    (r"\b(?:e-?mail|mail)\b(?!.*\b(?:address|unread|inbox)\b)(?=.*\b(?:that|about|to|him|her|them|know|saying|and)\b)|\b(?:write|draft|reply|answer) (?:to |a |an |him|her|them|back)|मेल", ("drafts.write",)),
    (r"\b(?:number|phone|e-?mail|address|birthday)\b.*\bis\b|\bhas a new\b|\bsave\b.*\b(?:number|e-?mail|address)\b", ("contacts.edit",)),
    (r"\b(?:'s|s'|his|her|their)\b.*\b(?:number|phone|e-?mail|address|birthday)\b|\bhow (?:can|do) i reach\b|\bwho is\b", ("contacts.card",)),
    (r"^(?:.*\b(?:note|log) (?:that )?)?i(?:'ve| have)?(?: just)? (?:spent|paid|bought)\b.*\d|खर्च ग", ("money.spent",)),
    (r"\b(?:what|how much|where|which|did|compare)\b.*\b(?:spen[dt]|spending|expenses|money|cost me)\b", ("spending.summary",)),
    (r"\bbudget of\b|\b(?:add|make|create|new)\b.*\b(?:task|to-?do|bill|habit)\b|^(?:(?:so|and|oh|ah),? )?i (?:still |really )?(?:need|have|must)(?: to)?\b(?!.*\?)(?!.*\b(?:know|find|see|understand|convert|look up)\b)", ("records.add",)),
    (r"\b(?:mark|tick|log)\b.*\b(?:done|finished|paid|complete)|\b(?:log|note) that i\b(?!.*\b(?:spent|paid|bought)\b)|^i(?:'ve| have)?(?: just)? (?:finished|took|taken|did|done|completed|watered|cleaned)\b", ("records.log",)),
    (r"\b(?:focus on|most important|priorit|first thing to do|start with)", ("brief.daily",)),
    (r"^i(?: still)?(?:'ve| have)(?: got)? (?:\d+|two|three|four|five|six|ten|a dozen) .*\b(?:in|on) (?:the|my|a) \w+|\bdown to (?:one|two|\d+)\b", ("records.stock_in",)),
    (r"^i(?:'ve| have)?(?: just)? (?:used|soldered in) (?:up )?(?:\d+|one|two|three|four|five|six|ten|the last|a|an)\b", ("records.stock_out",)),
    (r"\bwhat (?:should|do|must) i (?:have to |need to )?buy\b|\brunning low\b|\brun low\b", ("records.stock", "todo.board")),
    (r"\bstudy plan\b|\b(?:exam|finals?|midterms?)\b.*\b(?:on|in|next|tomorrow)\b|^i have an? (?!blood|medical|driving|eye|hearing|covid|urine)(?:\w+ ){0,3}test (?:on|in|next|tomorrow)\b|\bwhat (?:should|do) i (?:have to )?(?:study|learn|revise)\b", ("review.plan", "records.add")),
    (r"\bquiz me\b|\btest me on\b|\b(?:stop|end|finish) the quiz\b", ("review.cards", "review.answered")),
    (r"\b(?:make|create|add|write)\b.*\b(?:flash ?)?cards?\b(?=.*(?:\?|\babout\b|\bfrom\b|\bfor\b))", ("records.add", "review.cards")),
    (r"^(?!.*\?)(?!(?:what|who|can|does|is)\b).*\b(?:can(?:no|')t eat|cannot eat|(?:does not|doesn't|don't) eat|allergic to|(?:is|am|are) (?:a )?(?:vegan|vegetarian))\b", ("records.add",)),
    (r"^(?:please |ok(?:ay)?,? |yes,? |and |then |now )*(?:fix|correct|repair) (?:it|that|this|them|the (?:bug|test|tests|code|typo|line|function|error))\b", ("files.edit",)),
    (r"\b(?:make|create|start|new|switch|go|checkout|check out)\b.*\bbranch\b|\b(?:switch|go back|checkout|check out)(?: to)? (?:main|master|develop)\b", ("repos.branch",)),
    (r"\bwho (?:wrote|changed|added|made|touched|broke)\b.*\b(?:line|function|code|this|that|it)\b|\bgit blame\b", ("repos.who",)),
    (r"\b(?:keep (?:an eye|track)|watch|follow|add|register)\b.*\b(?:repo|repos|repository|repositories)\b", ("repos.follow",)),
    (r"\b(?:restart|start|reboot)\b.*\bcontainer\b", ("programs.container_restart", "programs.container")),
    (r"\bcontainer\b|\bdocker\b.*\blogs?\b", ("programs.container",)),
    (r"\b(?:gave|given|brought|got|has|have)\b.*\bback\b|\breturned (?:my|the)\b", ("records.edit",)),
    (r"\brecipes?\b|\b(?:cook|bake)\b|\bhow (?:do|can|should) i make (?:my|our|the)\b|\bcan \w+ eat\b|\bmy \w+(?: \w+)? for (?:\d+|two|three|four|five|six|seven|eight|nine|ten|twelve)\b|\bwhat\b.*\b(?:for (?:dinner|lunch|breakfast)|eat (?:today|tonight|tomorrow))\b(?!.*\b(?:cost|spen[dt]|paid)\b)", ("records.cook", "records.recipe", "records.add")),
    (r"\b(?:shopping|to buy|grocer|we're out of|we are out of|run out of)", ("todo.board_add", "todo.board")),
    (r"\b(?:what does|what is in|what's in|summari[sz]e|read(?: me)?|sum up)\b.*\b(?:file|document|pdf|contract|letter|invoice|paper|report)\b", ("files.read",)),
    (r"\b(?:photos?|pictures?)\b.*\b(?:small(?:er)?|shrink|resize|compress(?:ed)?|\d{3,4} pixels)\b|\b(?:shrink|resize|compress|small(?:er)?)\b.*\b(?:photos?|pictures?)\b", ("media.smaller", "media.photos")),
    (r"\b(?:photos?|pictures?|images?|films?|movies?|songs?|music)\b.*\b(?:from|in|out of) (?:my |the )?downloads?\b.*\b(?:belong|away|move|sort|put)\b|\b(?:put|move|sort|file)\b.*\b(?:photos?|pictures?|images?|films?|movies?|songs?|music)\b.*\bdownloads?\b", ("media.shelve",)),
    (r"\b(?:doubles?|duplicates?|twice)\b.*\b(?:photos?|pictures?|files?|images?|songs?)\b|\b(?:photos?|pictures?|files?|images?|songs?)\b.*\b(?:doubles?|duplicates?|twice)\b", ("files.duplicates",)),
    (r"\brename\b.*\b(?:photos|pictures|files|scans|images|all|them|videos|songs|documents)\b", ("files.rename_all", "media.photos")),
    (r"\b(?:cut|trim|shorten|crop)\b.*\b(?:seconds?|minutes?|clip|video|film|recording|\d:\d\d|\w+\.(?:mp[34]|mkv|mov|webm|wav|ogg|m4a))\b", ("media.cut",)),
    (r"\bplay ?lists?\b", ("player.playlist", "player.songs")),
    (r"\b(?:which|what|how many|list|show)\b.*\b(?:songs?|music|albums?|singers?|bands?)\b.*\b(?:have|by|from|of|mine|my|there)\b|\bhow long is (?:the |my )?(?:song|album|track)\b|\bwho (?:sings|sang)\b", ("player.songs",)),
    (r"\b(?:photos?|pictures?)\b.*\b(?:from|in|of|at|with|taken|last|on)\b.*\w|\b(?:photo )?album\b.*\b(?:photos?|pictures?|trip|from|of)\b|\bhow many (?:photos|pictures)\b", ("media.photos", "media.album")),
    (r"\b(?:open|show(?: me)?)\b.*\b(?:folder|file|picture|photo|document|pdf|film|video|downloads)\b", ("files.open",)),
    (r"\b(?:shut ?down|turn off|power off|switch off|restart|reboot)\b.*\b(?:computer|machine|laptop|pc)\b", ("power.off",)),
    (r"\b(?:focus session|pomodoro|working on|done working|focus for)\b", ("focus.start", "focus.stop")),
    (r"\b(?:do not disturb|don't disturb|pop-?ups?|notifications?|leave me alone|quiet for)\b", ("focus.quiet",)),
    (r"^(?:please )?copy (?:that|it|this|the)\b|\b(?:to|on|in) (?:my |the )?clipboard\b", ("screen.copy",)),
    (r"\b(?:find|where|show)\b.*\b(?:photos?|pictures?|screenshots?|downloaded|download)\b", ("files.recent",)),
    (r"\bi copied\b|\bclipboard\b", ("screen.copied",)),
))
RULES = tuple((Pattern(pattern, re.I), tools) for pattern, tools in TABLE)
ADDS = Pattern(MAKES + r".*\b" + DAY + r"\b", re.I)
QUESTION = Pattern(ASKS, re.I)
NOT_AN_EVENT = Pattern(r"^(?:please )?(?:remind me|set (?:a|an|the|my) (?:timer|alarm|reminder)|wake me|add .* list\b|add a (?:task|to-?do)\b)", re.I)
MOST = 4


def meant(text: str) -> list[str]:
    """At most `MOST` tools. A request with "and" in it is read part by part, since each may need another one."""
    plain = " ".join(text.replace("’", "'").split())
    parts = [part for part in re.split(r"\s*[;.!?]\s+|,? and (?:then |also )?|,? then ", plain) if part.strip()]
    found: list[str] = []
    for part in [plain, *(parts if len(parts) > 1 else [])]:
        if ADDS.search(part) and not QUESTION.match(part) and not NOT_AN_EVENT.search(part):
            found.append("calendar.add_event")
        for pattern, tools in RULES:
            if pattern.search(part):
                found += tools
    return list(dict.fromkeys(found))[:MOST]
