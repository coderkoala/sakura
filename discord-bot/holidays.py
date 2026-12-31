"""The holiday of today, for days that have none. It is made from the date, so everybody hears of the same one, and nothing is kept."""

import re
from datetime import date

ASKED = re.compile(r"\W*(?:so |and )?(?:(?:what|which) (?:holiday|feast|occasion) is (?:it|today|this)|what(?: are we|'?s there to| do we| can we) celebrat(?:e|ing)|what is (?:today'?s holiday|the holiday)(?: of the day)?|(?:the )?holiday of (?:the day|today)|is (?:today|it) a holiday|(?:is there )?any(?:thing)?(?: reason)? to celebrate)(?: today| here| now)?\W*", re.I)
_KINDS = ("Feast of the", "Day of the", "Festival of the", "Silent Jubilee of the", "Eve of the", "Official Morning of the", "Second Birthday of the")
_WHAT = ("Lost Sock", "Unread Message", "Last Biscuit", "Wobbly Table", "Very Good Pillow", "Borrowed Pen", "Umbrella Left Behind", "Third Cup of Tea", "Slightly Open Window", "Heroic Spoon", "Forgotten Password", "Unfinished Sentence", "Patient Houseplant",
         "Polite Goose", "Drawer Full of Cables", "Left Slipper", "Song Nobody Can Name")
_CUSTOMS = ("Everybody bows to it once, without explaining why.", "It is the custom to speak well of it until lunch.", "Children of all ages get something warm to drink.", "One chair stays free for it.", "A candle is lit, or a lamp is looked at with intent.",
            "You wear something soft, and refuse to discuss it.", "Whoever forgets it must hum for a minute.", "It is celebrated by doing one thing slowly.", "Speeches are allowed, up to seven words.", "Everybody gives somebody a compliment, and leaves the room quickly.", "Work is done sitting down, as far as possible.")
_GREETINGS = ("May it never squeak.", "Many crumbs to you!", "And a soft landing!", "Until it returns!", "Stay warm, stay odd.", "May yours be found first.", "To the good chair!", "Quietly, but with feeling!")


def today(day: date) -> str:
    """Numbers without a common factor with one another: it takes 10472 days until the same one comes again."""
    number = day.toordinal()
    name = f"{_KINDS[number % len(_KINDS)]} {_WHAT[number % len(_WHAT)]}"
    return f"🎏 Today is the **{name}**.\n{_CUSTOMS[number % len(_CUSTOMS)]} You greet each other with “{_GREETINGS[number % len(_GREETINGS)]}”\n-# Not in any calendar. I looked, and then I wrote it in."
