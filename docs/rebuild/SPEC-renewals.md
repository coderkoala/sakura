# Renewals and document-expiry radar

Implemented 26 December 2026 from the owner's personal-assistant list (`2.8 Renewals radar`,
`7.1 Document vault index`, `7.2 Renewal radar`). Everything is explicit local metadata:
what the item is, its kind, expiry date, lead time in days, optional reference, optional
document file pointer and notes. Sakura never reads, indexes or prints the contents of the
pointed-to document, and never scans files or calendars automatically.

## Data model

SQLite migration 13 adds `renewals`:

- `item` (required title, e.g. `Passport`, `Home insurance`, `example.org`), `kind`,
  `expires_on` (YYYY-MM-DD required), `lead_days`, optional `reference`, optional
  `file_path` (document pointer), `notes`, `created_at`, `updated_at`.
- Kinds and default lead times (`lead_days` can override each record; `0..3650` days):
  `passport` 183 (about six months, the passport six-month validity rule), `visa` 90,
  `citizenship` 180, `licence`/`license` 60, `insurance` 30, `lease` 30, `rent` 30,
  `pollution_test` 30, `vehicle` 30, `warranty` 30, `domain` 60, `ssl` 30, `hosting` 30,
  `subscription` 7, `certificate` 30, `other` 30. Kind aliases normalize hyphens/spaces,
  `license`/`driving_licence` -> `licence`, `pollution` -> `pollution_test`, `tls` -> `ssl`,
  `cert` -> `certificate`.
- Validation rejects empty titles, unknown kinds, bad/impossible dates, invalid lead days,
  control characters, oversized fields and sensitive file pointers (`.ssh`, `.gnupg`,
  `.aws`, `.password-store`, `.config/sakura`, etc.). Delete uses SQLite secure deletion.
- Document pointer is metadata only: it is stored and shown; the file is never opened.

Derived on read (`decorate_renewal` / `renewal_summary`):

- `alert_on = expires_on - lead_days`
- `days_until_expiry = expires_on - today`
- `days_until_alert = alert_on - today`
- `status`: `expired` (`days_until_expiry < 0`), `due` (`0 <= days_until_expiry <= lead_days`),
  `later` (outside the lead window)

## CLI, gateway and capability

```text
sakura renewals add ITEM --kind KIND --expires YYYY-MM-DD [--lead-days N]
  [--reference REF] [--file PATH] [--notes TEXT]
sakura renewals list [--kind KIND] [--status all|expired|due|later]
sakura renewals radar [--within-days N] [--kind KIND]
sakura renewals show ID
sakura renewals edit ID [--item TEXT] [--kind KIND] [--expires DATE] [--lead-days N]
  [--reference TEXT] [--file PATH] [--notes TEXT]     # empty string clears optional text
sakura renewals delete ID
```

`radar` defaults to each record's own lead window (`days_until_expiry <= lead_days`);
`--within-days N` overrides that with a fixed horizon (includes expired items), filtering
by kind optionally. `radar` runs through the executor (`renewals.radar`), recording an
audit trail and independent verification. `list` prints status, expiry, alert-from date,
lead days, reference and document pointer basename/full owner path as appropriate; it never
reads document contents.

Read-only local-only shelf capability `renewals.radar {within_days?, kind?}` has instant
examples `what renewals are due`, `what is expiring soon`, `what documents are expiring`,
`renewals radar`, `what is expiring in 30 days`. Verification re-runs the radar for the
recorded `as_of` date and compares summaries. Gateway supports read-only
`renewals [list|radar|show ID]`.

## Data lifecycle

`data export` bumped to `sakura.data-export/v5` adding `renewals`; v1–v4 bundles remain
accepted (missing `renewals` is empty). Merge skips identical renewal records; replace
requires `--confirm-replace` and removes records not in the bundle; invalid rows fail
atomically before writes. `data delete --scope renewals|all` previews by default and
secure-deletes with vacuum. Live `data verify` validates renewal rows via the normalizer
(`renewals_invalid`) and reports renewal count.

## Tests and live check

`tests/test_renewals.py` adds 5 tests: metadata/kind aliases/default and explicit lead
times/status/alert calculations/list and radar filters/document-pointer never-reads
contents/edit/delete/validation; instant radar/capability verification/model-local
flag/empty answer; CLI add/list/radar/show/edit/delete and errors; v5 bundle
export/verify/delete/restore/replace/invalid-row refusal and v4 legacy restore.

Live throwaway-home smoke (temp `SAKURA_HOME`, `TZ=Asia/Kathmandu`, removed afterwards) on
26 December 2026:

```text
renewals add Passport --kind passport --expires 2027-05-25 --file passport-scan.pdf
  -> lead 183, status due, alert_on 2026-11-23, days_until_expiry 150
renewals add Home insurance --kind insurance --expires 2027-01-07 -> lead 30, due, 12 days
renewals add example.org --kind domain --expires 2027-04-25 -> lead 60, later, 120 days
renewals add Visa --kind visa --expires 2026-12-23 -> lead 90, expired, -3 days
instant "what renewals are due":
  Renewals needing attention: Visa (expired 3 day(s) ago), Home insurance (in 12 day(s)), Passport (in 150 day(s))
instant "what is expiring in 30 days": Visa, Home insurance (Passport excluded)
renewals radar --json -> status succeeded, verified true, count 3
renewals edit domain --expires 2027-01-15 -> status due; edit back -> later
renewals delete Visa -> radar now [Home insurance, Passport]
data export -> sakura.data-export/v5, renewals=3, mode 0600
verify bundle ok renewals=3; delete scope renewals 3; restore added renewals=3; live verify ok renewals=3
document file content SECRET-PASSPORT-CONTENT-8888 never appeared in commands or DB
```
