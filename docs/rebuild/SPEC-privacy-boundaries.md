# Privacy boundaries and age-encrypted data exports

Implemented 26 December 2026 as a local privacy slice: explicit **age-encrypted data
exports** (ciphertext at rest, explicit recipient public keys, explicit identity files to
verify/restore) and a **read-only privacy and encryption boundary status** with a verified
capability. No schema change (stays migration 18 / data bundle v10); the default plaintext
export is unchanged.

## Encrypted exports (`src/sakura/encryption.py`, `data.py`)

- `encrypt_text(text, target, recipients)`: validates `age1...` recipient(s)
  (`^age1[0-9a-z]{20,}$`, deduplicated, at least one) and requires non-empty text. Creates
  `0700` parent folders, runs `age -r RECIPIENT ... -o TEMP` with the plaintext bundle
  piped on stdin (never written to disk), fails closed on missing `age`, non-zero/timed
  out/error, or tiny/empty output, atomically replaces the target and leaves it owner-only
  `0600`; temp file removed on every path.
- `decrypt_text(path, identity)`: requires an existing encrypted file and an explicit age
  identity file (`--identity PATH`); runs `age -d -i KEY FILE` (60 s timeout, bounded
  output) and returns plaintext in memory only; failures are redacted. `is_age_file(path)`
  detects the `age-encryption.org/v1` header (missing/unreadable files are not age files).
  `age_available()`/`age_keygen_available()` report tool presence (`age` 1.2.1 and
  `age-keygen` are installed at `/usr/bin` in this environment).
- `DataManager.export_to(path, include_sensitive=False, recipients=None)`: plain exports
  stay unchanged (`sakura.data-export/v10` JSON via atomic owner-only writer). With
  `recipients` the same bundle JSON (integrity digest, omissions, PA stores, sensitive
  memories only when `include_sensitive=True`) is age-encrypted to the target.
- `restore_from(..., identity=None)`: detects the age header; encrypted without identity
  raises `DataError(code="backup_encrypted")`; decrypt failure raises
  `DataError(code="backup_decrypt")`; invalid decrypted JSON raises `backup_invalid_json`;
  otherwise the same atomic validation/preview/merge/replace pipeline as plaintext bundles
  runs, and the result includes `encrypted: bool`.
- `verify_file(path, identity=None)`: reports the existing permissions/schema/integrity/
  entries/summary checks plus `encrypted: bool`; an encrypted file without `--identity`
  fails with `backup_encrypted`, a wrong/missing identity fails with `backup_decrypt`, and
  the right identity decrypts in memory and validates schema/checksum/entries (including
  v1–v10 bundles). Plain `verify_file` still passes and now reports `encrypted: false`.

## CLI (`src/sakura/cli.py`, `cli_data.py`)

```text
sakura data export --out FILE --encrypt --recipient age1... [--recipient ...] [--include-sensitive] [--json]
sakura data verify FILE --identity PATH [--json]
sakura data restore FILE --identity PATH [--apply] [--dry-run] [--replace --confirm-replace] [--json]
sakura privacy [--json]
```

- `--encrypt` requires `--out` and at least one `--recipient`; `--recipient` requires
  `--encrypt`; invalid recipients are refused before any target file is created. JSON
  export output adds `encrypted: true` and `recipients: N`; human output is
  `Exported encrypted data bundle to PATH (age; N recipient(s))`.
- `data verify FILE --identity PATH` adds `encrypted: age` in human output and
  `encrypted: true` in JSON; missing/wrong identity exits 1 with a clear error/report and
  changes nothing.
- `data restore FILE --identity PATH` stays a dry-run preview by default; human output
  adds `  encrypted: age`; missing/wrong identity exits 1 and changes nothing.
- `sakura privacy [--json]` executes the read-only `privacy.status` capability through the
  executor with provenance and verification (exit 0 succeeded/preview, 1 on error).

## Read-only privacy boundary status (`src/sakura/privacy_status.py`, `privacy_cli.py`)

`collect_privacy_status(app)` returns a deterministic payload without secret values or
provider URLs:

- `storage`: `owner_only_ok`, `secure_delete`, and items for `config_dir`/`data_dir`
  (expected `0700`) and `config_file`/`database` (expected `0600`) with path, existence,
  observed mode, expected mode and `ok`. Missing files are `ok: true` with `mode: null`;
  loose modes report `ok: false` and are **shown, not auto-repaired** by this view.
- `data`: total and sensitive memory counts, saved conversation/message counts and
  configured memory/conversation retention days.
- `secrets`: `age`/`age-keygen` availability, dotfiles secret-store presence
  (`recipients.txt`) and the count of listed `.age` items (no names, contents or
  decryption).
- `egress`: web/browser/screen modes, provider id/type/locality/local booleans, local vs
  cloud provider IDs, count of model-local-only capabilities and the list of any not
  local-only. Cloud provider base URLs and API key names are not shown.
- `guardrails`: exact-argument approvals, single-use approvals, approval TTL, audit
  hash-chain ok and record count, `shell.run` always-approval status, sensitive path
  parts/names/config dirs, and encrypted-export availability/format/requirements.
- `boundaries`: seven plain-language statements (local-only default, web/browser/screen
  modes off by default, model tools local-only, secrets in the age store never
  `sakura.db`, plaintext export only when asked with `--encrypt` for ciphertext, sensitive
  memories hidden/excluded by default and sensitive paths refused, exact single-use
  expiring approvals and a hash-chain audit log).

Capability **`privacy.status {}`**: read-only, local-only, on the shelf; preview
`{"mutates": false, "effect": "..."}`; verification re-collects the payload and fails if
it changed, reporting owner-only status, sensitive memory count and age availability;
`privacy_lines` renders `Privacy and encryption boundaries (read-only)` with `Storage:`,
`Data:`, `Secrets:`, `Egress:`, `Encrypted export:`, `Guardrails:` and `Boundaries:`
lines. Instant examples: `privacy status`, `privacy boundaries`,
`what are my privacy boundaries`, `what can leave my computer`, `is my data private`,
`show privacy settings`. Gateway read-only `privacy` is registered in the command table
and help and appends `verification: passed/failed`.

## Not in this slice

No full-database encryption at rest (SQLCipher or OS/disk encryption), no OS keyring
integration, no key rotation/escrow/revocation (age recipients are fixed at encryption
time; re-encrypt to change recipients), no scheduled/automatic encrypted backups, no
per-store encryption of individual PA records, no change to default plaintext exports or
the existing `remember secret` age dotfiles store, no new network egress or approval
policy changes, and no phone/voice capture.

## Tests and live smoke

`tests/test_privacy_boundaries.py` adds **3 tests**:

- `EncryptionHelperTests.test_age_helpers_roundtrip_validation_modes_and_errors`:
  age-keygen identity, recipient validation, empty text/recipients errors, nested target
  atomic `0600` age file, plaintext marker absent from ciphertext, header detection on
  age/plain/missing files, decrypt roundtrip, and wrong/missing identity/file errors.
- `EncryptedDataExportTests.test_encrypted_export_verify_restore_api_and_cli`: v10
  encrypted export containing sensitive memories, goal and wellbeing check-in (markers
  absent), verify without/wrong/right identity, restore errors/preview/apply after
  deleting stores, plain export unchanged, CLI encrypted export/verify human+JSON/restore,
  human output lines and error paths leaving no partial files.
- `PrivacyStatusTests.test_privacy_status_payload_loose_modes_instant_cli_gateway`: payload
  shape/counts/secret store/egress/guardrails/boundaries, human lines, read-only preview,
  verified execution, local-only shelf capability, loose database mode visible without
  auto-repair and restored, six instant questions verified, CLI JSON/human, gateway
  `privacy`, and a configured cloud provider reported as an egress boundary by id only.

Live throwaway-home smoke (`/tmp/opencode/run_privacy_smoke.py`; temp HOME/`SAKURA_HOME`/
`SAKURA_DOTFILES_SECRETS_DIR`, `TZ=Asia/Kathmandu`, no model; removed afterward) on
26 December 2026:

```text
privacy.status succeeded verified: owner_only_ok True, secure_delete True
  config_dir 0700, data_dir 0700, config_file 0600 (loose 0644 tightened on startup),
  database 0600
  data memories_total 2 (sensitive 1), conversations 0, retention 0d/0d
  secrets store present, 1 encrypted item, age + age-keygen available
  egress web=off browser=off screen=off, providers local=2 cloud=0, local-only 84/84
  guardrails exact approvals True, single-use True, TTL 600, audit chain ok,
  shell.run always approval, encrypted export age available
human privacy: "Privacy and encryption boundaries (read-only)" with Storage/Data/Secrets/
  Egress/Encrypted export/Guardrails/Boundaries lines and "verification: passed"
instant: privacy status / what are my privacy boundaries / what can leave my computer
  all answered with the privacy boundaries view
encrypted export: v10, encrypted True, recipients 1, memories 2, goals 1, wellbeing 1,
  mode 0600, age header present, plaintext markers absent
verify without identity -> ok False, encrypted True, backup_encrypted
verify with identity -> ok True, memories 2 (sensitive 1), goals 1, wellbeing 1,
  human output includes "encrypted: age" and "ok: True"
verify wrong identity -> ok False, backup_decrypt
restore without identity -> error mentions age-encrypted and --identity
restore wrong identity -> error: could not decrypt data export ...
restore preview with identity -> applied False, encrypted True, records skipped existing
  human preview includes "encrypted: age"
delete memories 2 + wellbeing 1; restore --identity --apply -> applied True, encrypted True,
  added memories 2 + wellbeing 1; sensitive memory shown with --reveal, wellbeing note
  preserved; live verify ok memories_total 2 (sensitive 1), wellbeing 1
plain export -> no encrypted metadata, verify ok, encrypted False, mode 0600, sensitive
  memory omitted by default
error paths: --encrypt without --out; --encrypt without --recipient; invalid recipient;
  --recipient without --encrypt; verify with missing identity (all exit 1, no partial files)
temp home removed; smoke_cleanup=ok
```
