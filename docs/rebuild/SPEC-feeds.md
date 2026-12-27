# R52: feeds, and pages to read later

Requirement `R52`. Code: `src/sakura/feeds.py`, `src/sakura/pages.py`, `src/sakura/feeds_cli.py`. Tests: `tests/test_feeds.py`.

## Feeds

The owner decided on 26 December 2026: live data comes from feeds that are switched on one by one; each has one fixed address, is off at
first and sends nothing personal. Web search still asks each time.

- The addresses are in `FEEDS`. No argument of a tool, no word of a question and no setting changes them. The one part that moves is the
  date, which the bank's address needs. The place is Kathmandu for everybody, not where the owner is.
- A fetch is `external`. `Policy` lets it run without asking only for the capabilities in `FEED_OF`, and only while that feed is on. Reading
  the kept copy is a `read`.
- A feed that is off answers that it is off, which site it would ask, and how to switch it on. It fetches nothing.
- The fetch is `webpage.fetch`: checked addresses, time and size limits. An answer from another site is not used.
- One copy is kept (`feeds.*` in `session_state`, not exported). It is good for 1 hour (air) to 14 days (support). When the site does not
  answer, an old copy is shown with its age and the reason. Switching a feed off deletes its copy.
- What comes is put into numbers, dates and known words before it is kept, so a feed cannot carry text to the model.
- Amounts in another currency are worked out here, at the middle rate, and are not sent.

There are no alerts yet: they need the worker that sends reminders.

## Pages

`sakura pages save ADDRESS` is a command of the owner; the model has no tool for it. The text goes to `pages/NUMBER.txt` beside the database,
readable only by the owner, and the page into the reading queue. The model can search kept pages (`history.pages`); like every result, their
text is fenced as untrusted. Deleting the record deletes the text. The texts are not part of `sakura data export`.

## Towns of Nepal (27 December 2026)

The feed `towns` gives the weather of 22 towns for seven days (`nepal.towns`), off until it is switched on. Every request asks for all of them, so it does not say where the owner is going. After 80 mm of rain
in three days it warns that hill roads may be blocked; that is a rule of thumb and no road report. Places outside Nepal are not covered: their address would tell the destination.

## Weather abroad (27 December 2026)

`nepal.abroad` (`abroad.py`) sends the name of a city to open-meteo.com, which says where the owner may be going. So it needs an approval for that exact city, every time, and keeps nothing. A town of Nepal is refused there: `nepal.towns` tells nobody which one.
