# Nepal layer: Bikram Sambat dates, festival calendar and lead-up reminders

Implemented 26 December 2026 from the owner's personal-assistant list (`15.1 Bikram Sambat
date conversion/formatting`, `15.2 Nepal festival/holiday calendar with lead-up reminders`).
Everything runs locally with no network and no model. The conversion table and curated
calendar are built-in static data; reminders use the existing local jobs queue.

## Bikram Sambat conversion and formatting (`src/sakura/nepal.py`)

- Supported range: **BS 2000–2090** (AD 1943-04-14 to 2034-04-13). `BS_MONTH_DAYS` is the
  anchored month-length table for every year. Baisakh 1 follows the Nepal rule from BS 2057:
  **13 April in a Gregorian leap year, 14 April otherwise**; earlier years are anchored
  backwards from BS 2057 through the table. Every row sums exactly to its anchored year
  length (366 days for BS 2081 and 2085, 365 otherwise in this range). The table matches
  the published BS calendar through **BS 2083**; **BS 2084+ are the widely used projections
  and are marked `bs_provisional: true`** in output until the annual Panchanga/calendar is
  published.
- Functions: `ad_to_bs(value)` → `{year, month, day}`; `bs_to_ad(year, month, day)` →
  `date`; `parse_ad` / `parse_bs` (validates real dates and month lengths, accepts
  `YYYY-MM-DD` or `YYYY/MM/DD` for BS); `format_bs(value, locale="en"|"ne")`;
  `weekday_name`; `to_devanagari`; `date_payload(ad, input_kind=...)`.
- Formatting: English months `Baisakh, Jestha, Asar, Shrawan, Bhadra, Ashwin, Kartik,
  Mangsir, Poush, Magh, Falgun, Chaitra`; Devanagari months `बैशाख, जेठ, असार, साउन, भदौ,
  असोज, कात्तिक, मंसिर, पुष, माघ, फागुन, चैत`. Examples: 2026-12-26 → `2083-09-11` BS,
  `11 Poush 2083`, `११ पुष २०८३`, `Saturday` / `शनिबार`.
- `date_payload` returns `input`, `ad`, `ad_long`, `weekday`, `weekday_np`, `bs`,
  `bs_year/month/day`, month names in both scripts, `bs_formatted`, `bs_nepali`,
  `bs_provisional`.
- Note on BS 2084 month boundaries: the official 2084 calendar/holiday list is not
  published yet (as of 26 December 2026) and published projections differ by one day on
  some month starts (for example Shrawan/Bhadra). This module uses the widely published
  `nepali_datetime`-style table and marks BS 2084+ conversions provisional. Festival AD
  dates for 2084 are stored as expected dates from published calendar projections and are
  also flagged provisional; their BS labels derive from the current provisional table.

## Local festival/holiday calendar

`FESTIVALS` is a curated tuple of **62** entries, sorted by date:

- **BS 2083 (35 entries, confirmed):** Ministry of Home Affairs public holiday list 2083 BS
  (as summarised by Pradhan Law, cross-checked with NepalDoc and NCHL; retrieved
  26 December 2026), including Nepali New Year, Buddha Jayanti/Ubhauli/Labour Day,
  Republic Day, Janai Purnima/Raksha Bandhan, Gai Jatra, Krishna Janmashtami, Haritalika
  Teej, Constitution Day, Indra Jatra, Jitiya Parwa, Ghatasthapana, Fulpati, Maha Ashtami,
  Maha Navami, Vijaya Dashami (Dashain), Kojagrat Purnima, Laxmi Puja (Tihar), Govardhan
  Puja, Bhai Tika, Chhath Parwa, Yomari Punhi, Christmas, Tamu Lhosar, Prithvi Jayanti,
  Maghe Sankranti, Martyrs' Day, Sonam Lhosar, Basant Panchami, National Democracy Day,
  Maha Shivaratri, International Women's Day, Gyalpo Lhosar, Fagu Purnima (Hills)/Holi,
  Terai Holi and Ghode Jatra.
- **BS 2084 (27 entries, expected/provisional except New Year):** AajaPatro projected
  dates retrieved 26 December 2026 (official 2084 holiday list not yet published):
  Nepali New Year (fixed anchor, not provisional), Ram Navami, Buddha Jayanti/Ubhauli,
  Naag Panchami, Janai Purnima, Gai Jatra, Krishna Janmashtami, Kushe Aunsi, Dar Khane Din,
  Haritalika Teej, Ganesh Chaturthi, Ghatasthapana, Fulpati, Maha Navami, Vijaya Dashami,
  Kojagrat Purnima, Kag Tihar/Dhanteras, Kukur Tihar, Laxmi Puja (Tihar), Govardhan Puja,
  Bhai Tika, Chhath Parwa, Bala Chaturdashi, Yomari Punhi, Maghe Sankranti, Maha
  Shivaratri and Fagu Purnima/Holi.

Each entry has `id`, English `name`, `name_np`, AD `date`, `kind` (`festival`/`holiday`),
`scope` (`all`, `Kathmandu Valley`, `Terai`, `women`, `students`), `group` (`dashain` /
`tihar` or none), `aliases`, `lead_days`, `provisional` and derived `bs`, `bs_formatted`,
`bs_nepali`, `weekday`, `weekday_np`, `alert_on` (`date - lead_days`), `days_until`,
`in_lead_window` (`0 <= days_until <= lead_days`) and `is_today`.

Lead-time defaults: Vijaya Dashami and Laxmi Puja 14 days; major festivals (New Year,
Buddha Jayanti, Janai Purnima, Chhath, Maghe Sankranti, Maha Shivaratri, Holi, Bhai Tika,
Ghatasthapana) 7 days; other entries 3 days. `calendar_coverage()` reports BS years
`[2083, 2084]`, AD from/to (`2026-04-14` to `2028-03-10`), official-through BS 2083 and
per-year source notes.

Query rules in `upcoming_events(today, query?, within_days?, kind?)` and
`build_calendar_payload(today, ...)`:

- Events are future-or-today; default window 90 days when no query is given; a query
  searches all remaining coverage unless `within_days` is given; `within_days` is
  `0..1000`.
- Exact id/alias/name matches win: `dashain` → Vijaya Dashami (Dashain), `tihar` → Laxmi
  Puja (Tihar), `holi` → Fagu Purnima/Holi (Hills), `chhath`, `maha shivaratri`, etc.
  If no exact match, all words must appear in names/aliases/Nepali name/group (`losar`
  matches Tamu, Sonam and Gyalpo Lhosar).
- `today_only` payloads expose `today` and no upcoming list; `today` is always included
  in calendar output so "is today a holiday" works.
- Errors (invalid date/BS year/month/day, empty query, bad window, unknown kind) are
  explicit `NepalError`s.

## Capabilities, CLI, gateway and reminders

Read-only local-only shelf capabilities:

- `nepal.date {date?, bs_date?}` — convert/format one date (default today; cannot pass
  both); verified by re-deriving from the recorded AD date and comparing all fields
  against requested date/BS input. Instant examples: `what is today's nepali date`,
  `what is the nepali date`, `what is today in bikram sambat`, `what is the bikram
  sambat date`, `what is the bs date today`, `what is 2026-12-26 in bikram sambat`,
  `what is 2083-09-11 in english date`.
- `nepal.calendar {within_days?, query?, today_only?}` — upcoming festivals and
  holidays with lead-up flags; verified by re-running for the recorded `as_of` and
  comparing the complete payload. Instant examples: `when is dashain`, `when is tihar`,
  `when is holi`, `when is chhath`, `when is maha shivaratri`, `when is buddha jayanti`,
  `when is maghe sankranti`, `when is gai jatra`, `when is krishna janmashtami`,
  `when is new year in nepal`, `what festivals are coming up`, `upcoming festivals in
  nepal`, `nepal festivals`, `is today a holiday in nepal`, `what festival is today in
  nepal`.

```text
sakura nepal date [DATE] [--bs] [--locale en|ne] [--json]     # alias: convert
sakura nepal calendar [--within-days N] [--query Q] [--today-only] [--json]
sakura nepal remind EVENT [--days-before N] [--time HH:MM] [--json]
```

- `nepal date` defaults to today (local date); `--bs` reads the input as BS; JSON is the
  same payload as `nepal.date`; human output shows both scripts and adds
  `[BS 2084+ provisional calendar]` for provisional BS years.
- `nepal calendar` runs through the executor/capability, records audit and prints
  provenance, the calendar lines and independent verification status. Exit 0 on
  succeeded/preview, 1 otherwise.
- `nepal remind EVENT` finds the next matching festival from today, defaults
  `--days-before` to that festival's `lead_days`, defaults `--time` to `09:00` local
  time, and creates a normal local `jobs` reminder (message includes the festival name,
  countdown, weekday, AD date, BS date and provisional note when applicable). It refuses
  a due time that is already past (choose a smaller `--days-before` or later festival),
  invalid times and unknown events; the existing `sakura jobs worker` delivers it and the
  existing `jobs_failed`/self-health checks cover it. Nothing is scheduled automatically.
- Gateway read-only commands: `nepal` / `nepal date [DATE|--bs DATE]`,
  `nepal calendar [DAYS]`, `nepal festival NAME`, `nepal today`; `nepal` is registered in
  the gateway command table and help line (reminders are scheduled via CLI).

No SQLite migration or data export schema change was needed for the Nepal layer: the
calendar and BS table are static local data and reminders are stored by the existing jobs
tables. (At the time of this slice data export was v7 and migrations 15; the later folder
watchers slice bumped them to v8 / 16.)

## Tests and live smoke

`tests/test_nepal.py` adds **8 tests**:

- `test_table_anchors_integrity_and_known_dates`: 91 rows, 12 months 29–32 days, every
  row sum equals anchored year length, leap-year anchors (BS 2081 = 2024-04-13, BS 2085 =
  2028-04-13), known official dates (2083-07-04 = 2026-10-21 Dashain; 2083-07-29 =
  2026-11-15 Chhath; 2083-10-01 = 2027-01-15 Maghe Sankranti; 2026-12-26 = 2083-09-11),
  every-day round-trip over all 91 years, invalid/out-of-range errors.
- `test_formatting_nepali_digits_and_payload_provisional`: English/Nepali month names,
  Devanagari digits and weekdays, payload fields, BS 2084 provisional flag.
- `test_dataset_sorted_valid_and_known_dates`: sorted/valid 62 entries, unique
  date+id, confirmed 2083 vs provisional 2084 flags, coverage/source metadata.
- `test_upcoming_queries_today_and_lead_windows`: today/today_only, 30-day list, default
  90-day window count 12, exact queries (dashain/tihar/holi), alias query losar, unknown
  query, kind filter, lead-window/alert dates, errors.
- `test_plan_lead_up_reminder_messages_and_errors`: default Dashain 14-day plan, explicit
  Holi 7-day time, same-day plan, past due time, invalid days/time/event errors.
- `test_instant_answers_verified_capabilities_and_previews`: instant date/BS-to-AD/
  festival/holiday questions, read-only previews, verified `nepal.date` and
  `nepal.calendar` runs, invalid arguments.
- `test_gateway_read_only_nepal_commands`: gateway `nepal date`, `--bs`, `festival`,
  `today`, `calendar 30` with provenance and verification.
- `test_cli_date_calendar_and_remind`: CLI JSON/human en+ne, errors, verified calendar,
  scheduling a real local jobs reminder with exact UTC/local due time, stored job check,
  reminder error paths.

Live throwaway-home smoke (`/tmp/opencode/run_nepal_smoke.py`; temp `HOME`/`SAKURA_HOME`,
`TZ=Asia/Kathmandu`, no model server; removed afterward) on 26 December 2026:

```text
nepal date 2026-12-26 -> 2026-12-26 (Saturday) = 2083-09-11 BS = 11 Poush 2083 = ११ पुष २०८३
nepal date 2026-12-26 --locale ne -> ११ पुष २०८३ (शनिबार) = 2083-09-11 BS = 2026-12-26
nepal date --bs 2083-07-04 -> 2026-10-21 Wednesday = 2083-07-04 BS = 4 Kartik 2083 (input bs)
nepal date 2027-04-14 -> 2084-01-01 BS, bs_provisional true, human adds provisional marker
nepal date -> matched Kathmandu local date 2026-12-26
nepal calendar --query dashain --json -> succeeded verified, coverage [2083, 2084],
  event Vijaya Dashami (Dashain) 2027-10-10 provisional
nepal calendar --within-days 30 -> 3 upcoming events (Tamu Lhosar Dec 30, Prithvi Jayanti
  Jan 11, Maghe Sankranti Jan 15), verification passed
instant "what is today's nepali date" -> Today is Saturday, 26 December 2026 — 2083-09-11 BS
  = 11 Poush 2083 (११ पुष २०८३).
instant "when is dashain" -> Vijaya Dashami (Dashain) is on Sunday, 10 October 2027 — 24
  Ashwin 2084 BS (in 288 day(s)). The date is provisional.
instant "is today a holiday in nepal" -> No — today ... not a listed Nepal public holiday...
nepal remind dashain --days-before 30 --time 09:00 -> job scheduled reminder
  due 2027-09-10T09:00:00+05:45 / 2027-09-10T03:15:00+00:00; message contains
  "Vijaya Dashami (Dashain) is in 30 day(s) — Sunday, 10 October 2027 (24 Ashwin 2084 BS —
  provisional date)."; jobs status for the id showed scheduled with the same message
error paths: invalid AD date, invalid BS day, unknown festival all exit 1 with clear errors
temp home removed; smoke_cleanup=ok
```

## Sources and limits

- BS month-length table: anchored table for BS 2000–2090 as used by the widely published
  Nepali calendar data (cross-checked with the `nepali_datetime` package's calendar table
  and the owner's local BS implementation); month checks are covered by the anchored
  row-sum test.
- BS 2083 holidays: Ministry of Home Affairs list 2083 BS as summarised by Pradhan Law
  (`pradhanlaw.com/publications/list-of-public-holidays-2083-202627`), cross-checked with
  NepalDoc (`nepaldoc.com/holidays`) and NCHL holiday list 2083. Regional/community
  entries keep their `scope`; official holiday notices can differ by employer/region.
- BS 2084 expected dates: AajaPatro festival pages (`aajapatro.com/en/festivals`, retrieved
  26 December 2026), cross-checked against other published 2027 festival calendars for
  major dates (Dashain/Tihar/Chhath/Holi/Shivaratri/Buddha Jayanti/Maghe Sankranti). The
  official 2084 list is not published yet; dates can move by a day and are flagged
  provisional.
- Not in this slice: full daily tithi/panchang, all regional jatras and Islamic/Sikh
  holidays requiring moon-sighting announcements, BS years beyond 2090, automatic
  scheduling of reminders (explicit `nepal remind` only), and live network updates.
