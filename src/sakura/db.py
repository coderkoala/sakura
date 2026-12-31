"""SQLite + FTS5 storage for Sakura.

Separate tables own conversations, explicit memories, jobs/logs, execution audit
records, approvals, and model call metadata. There is no implicit ingestion path for
shell history or arbitrary files.
"""

import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .privacy import create_private_folders, tighten_database_files, tighten_private_file

SCHEMA_VERSION = 18

MIGRATION_1 = """
CREATE TABLE IF NOT EXISTS schema_migrations (
  version INTEGER PRIMARY KEY,
  applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS conversations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  conversation_id TEXT NOT NULL,
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  created_at TEXT NOT NULL,
  metadata_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_conversations_cid ON conversations(conversation_id, id);
CREATE VIRTUAL TABLE IF NOT EXISTS conversations_fts USING fts5(content);
CREATE TRIGGER IF NOT EXISTS conversations_ai AFTER INSERT ON conversations BEGIN
  INSERT INTO conversations_fts(rowid, content) VALUES (new.id, new.content);
END;
CREATE TRIGGER IF NOT EXISTS conversations_ad AFTER DELETE ON conversations BEGIN
  DELETE FROM conversations_fts WHERE rowid = old.id;
END;

CREATE TABLE IF NOT EXISTS memories (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  scope TEXT NOT NULL CHECK(scope IN ('user','project')),
  project_path TEXT,
  content TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT 'cli'
);
CREATE INDEX IF NOT EXISTS idx_memories_scope ON memories(scope, project_path);
CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(content);
CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
  INSERT INTO memories_fts(rowid, content) VALUES (new.id, new.content);
END;
CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
  DELETE FROM memories_fts WHERE rowid = old.id;
END;
CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE ON memories BEGIN
  DELETE FROM memories_fts WHERE rowid = old.id;
  INSERT INTO memories_fts(rowid, content) VALUES (new.id, new.content);
END;

CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK(kind IN ('capability','command','reminder')),
  payload_json TEXT NOT NULL,
  state TEXT NOT NULL,
  due_at TEXT,
  interval_seconds INTEGER,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT,
  attempts INTEGER NOT NULL DEFAULT 0,
  pid INTEGER,
  cancel_requested INTEGER NOT NULL DEFAULT 0,
  exit_code INTEGER,
  result_json TEXT,
  error TEXT,
  verification_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_jobs_due ON jobs(state, due_at);
CREATE TABLE IF NOT EXISTS job_logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  ts TEXT NOT NULL,
  stream TEXT NOT NULL,
  line TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_job_logs_job ON job_logs(job_id, id);

CREATE TABLE IF NOT EXISTS execution_records (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  request_id TEXT,
  capability_id TEXT NOT NULL,
  args_digest TEXT,
  args_json TEXT,
  actor TEXT NOT NULL,
  source TEXT NOT NULL,
  policy_decision TEXT NOT NULL,
  approval_id TEXT,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  status TEXT NOT NULL,
  exit_code INTEGER,
  verification_json TEXT,
  output_summary TEXT,
  details_json TEXT,
  prev_hash TEXT NOT NULL,
  record_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approvals (
  id TEXT PRIMARY KEY,
  capability_id TEXT NOT NULL,
  args_json TEXT NOT NULL,
  args_digest TEXT NOT NULL,
  actor TEXT NOT NULL,
  source TEXT NOT NULL,
  preview_json TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('pending','approved','denied','used','expired')),
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  decided_at TEXT,
  used_at TEXT,
  reason TEXT
);
CREATE INDEX IF NOT EXISTS idx_approvals_digest ON approvals(args_digest, status);

CREATE TABLE IF NOT EXISTS model_calls (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  conversation_id TEXT,
  provider_id TEXT NOT NULL,
  model TEXT NOT NULL,
  locality TEXT NOT NULL,
  status TEXT NOT NULL,
  duration_ms INTEGER,
  usage_json TEXT,
  error TEXT
);
"""

MIGRATION_2 = """
ALTER TABLE memories ADD COLUMN sensitivity TEXT NOT NULL DEFAULT 'normal';
ALTER TABLE memories ADD COLUMN expires_at TEXT;
CREATE INDEX IF NOT EXISTS idx_memories_expires ON memories(expires_at);
"""

MIGRATION_3 = """
CREATE TABLE IF NOT EXISTS tasks (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  cwd TEXT NOT NULL,
  state TEXT NOT NULL,
  pause_requested INTEGER NOT NULL DEFAULT 0,
  cancel_requested INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT,
  error TEXT,
  result_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_tasks_state ON tasks(state);

CREATE TABLE IF NOT EXISTS task_steps (
  task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  step_index INTEGER NOT NULL,
  step_id TEXT NOT NULL,
  capability_id TEXT NOT NULL,
  args_json TEXT NOT NULL,
  args_digest TEXT,
  status TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  approval_id TEXT,
  audit_id INTEGER,
  result_json TEXT,
  verification_json TEXT,
  error TEXT,
  started_at TEXT,
  updated_at TEXT NOT NULL,
  finished_at TEXT,
  PRIMARY KEY (task_id, step_index),
  UNIQUE (task_id, step_id)
);
CREATE INDEX IF NOT EXISTS idx_task_steps_task ON task_steps(task_id, step_index);
"""

MIGRATION_4 = """
CREATE TABLE IF NOT EXISTS doc_roots (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  root_path TEXT NOT NULL UNIQUE,
  embeddings_enabled INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  last_indexed_at TEXT
);

CREATE TABLE IF NOT EXISTS doc_documents (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  root_id INTEGER NOT NULL REFERENCES doc_roots(id) ON DELETE CASCADE,
  path TEXT NOT NULL UNIQUE,
  source_kind TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  size_bytes INTEGER NOT NULL,
  mtime_ns INTEGER,
  extracted_chars INTEGER NOT NULL DEFAULT 0,
  chunk_count INTEGER NOT NULL DEFAULT 0,
  indexed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_doc_documents_root ON doc_documents(root_id);

CREATE TABLE IF NOT EXISTS doc_chunks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  document_id INTEGER NOT NULL REFERENCES doc_documents(id) ON DELETE CASCADE,
  chunk_index INTEGER NOT NULL,
  start_line INTEGER NOT NULL,
  end_line INTEGER NOT NULL,
  content TEXT NOT NULL,
  char_count INTEGER NOT NULL,
  UNIQUE(document_id, chunk_index)
);
CREATE INDEX IF NOT EXISTS idx_doc_chunks_document ON doc_chunks(document_id);

CREATE VIRTUAL TABLE IF NOT EXISTS doc_chunks_fts USING fts5(content);
CREATE TRIGGER IF NOT EXISTS doc_chunks_ai AFTER INSERT ON doc_chunks BEGIN
  INSERT INTO doc_chunks_fts(rowid, content) VALUES (new.id, new.content);
END;
CREATE TRIGGER IF NOT EXISTS doc_chunks_ad AFTER DELETE ON doc_chunks BEGIN
  DELETE FROM doc_chunks_fts WHERE rowid = old.id;
END;
CREATE TRIGGER IF NOT EXISTS doc_chunks_au AFTER UPDATE ON doc_chunks BEGIN
  DELETE FROM doc_chunks_fts WHERE rowid = old.id;
  INSERT INTO doc_chunks_fts(rowid, content) VALUES (new.id, new.content);
END;

CREATE TABLE IF NOT EXISTS doc_chunk_vectors (
  chunk_id INTEGER PRIMARY KEY REFERENCES doc_chunks(id) ON DELETE CASCADE,
  model TEXT NOT NULL,
  dim INTEGER NOT NULL,
  vector_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_doc_chunk_vectors_model ON doc_chunk_vectors(model);
"""

MIGRATION_5 = """
CREATE TABLE IF NOT EXISTS sessions (
  name TEXT PRIMARY KEY,
  allowed_capabilities_json TEXT,
  max_model_calls_per_ask INTEGER NOT NULL DEFAULT 0,
  max_tool_calls_per_ask INTEGER NOT NULL DEFAULT 0,
  max_mutating_calls_per_ask INTEGER NOT NULL DEFAULT 0,
  max_task_calls INTEGER NOT NULL DEFAULT 0,
  rate_window_seconds INTEGER NOT NULL DEFAULT 60,
  max_model_calls_per_window INTEGER NOT NULL DEFAULT 0,
  max_tool_calls_per_window INTEGER NOT NULL DEFAULT 0,
  max_mutating_calls_per_window INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS session_usage (
  name TEXT PRIMARY KEY REFERENCES sessions(name) ON DELETE CASCADE,
  model_calls INTEGER NOT NULL DEFAULT 0,
  tool_calls INTEGER NOT NULL DEFAULT 0,
  mutating_calls INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS session_rate_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_name TEXT NOT NULL REFERENCES sessions(name) ON DELETE CASCADE,
  kind TEXT NOT NULL CHECK(kind IN ('model','tool','mutating')),
  ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_session_rate_events
  ON session_rate_events(session_name, kind, ts);

CREATE TABLE IF NOT EXISTS session_state (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

ALTER TABLE tasks ADD COLUMN session_snapshot_json TEXT;
ALTER TABLE tasks ADD COLUMN calls_used INTEGER NOT NULL DEFAULT 0;
"""

MIGRATION_6 = """
CREATE TABLE IF NOT EXISTS model_package_verifications (
  catalog_entry TEXT PRIMARY KEY,
  status TEXT NOT NULL CHECK(status IN ('verified','failed')),
  package_digest TEXT,
  license TEXT,
  expected_json TEXT NOT NULL,
  files_json TEXT NOT NULL,
  error TEXT,
  verified_at TEXT,
  checked_at TEXT NOT NULL
);

ALTER TABLE model_calls ADD COLUMN package_digest TEXT;
"""

MIGRATION_7 = """
CREATE TABLE IF NOT EXISTS undo_records (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  audit_id INTEGER,
  capability_id TEXT NOT NULL,
  created_at TEXT NOT NULL,
  summary TEXT NOT NULL,
  actions_json TEXT NOT NULL,
  state TEXT NOT NULL CHECK(state IN ('active','undone','failed')),
  undone_at TEXT,
  error TEXT
);
CREATE INDEX IF NOT EXISTS idx_undo_records_state ON undo_records(state, id);
"""

MIGRATION_8 = """
ALTER TABLE jobs ADD COLUMN max_attempts INTEGER NOT NULL DEFAULT 1;
ALTER TABLE jobs ADD COLUMN retry_base_seconds INTEGER NOT NULL DEFAULT 60;
ALTER TABLE jobs ADD COLUMN pause_requested INTEGER NOT NULL DEFAULT 0;
CREATE TABLE IF NOT EXISTS notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  job_id TEXT,
  title TEXT NOT NULL,
  body TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notifications_job ON notifications(job_id, id);
"""

MIGRATION_9 = """
ALTER TABLE approvals ADD COLUMN used_by_job TEXT;
"""

MIGRATION_10 = """
CREATE TABLE IF NOT EXISTS contacts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  aliases_json TEXT NOT NULL DEFAULT '[]',
  emails_json TEXT NOT NULL DEFAULT '[]',
  phones_json TEXT NOT NULL DEFAULT '[]',
  org TEXT NOT NULL DEFAULT '',
  role TEXT NOT NULL DEFAULT '',
  how_met TEXT NOT NULL DEFAULT '',
  notes TEXT NOT NULL DEFAULT '',
  timezone TEXT NOT NULL DEFAULT '',
  language TEXT NOT NULL DEFAULT '',
  reply_latency_hours INTEGER,
  last_contacted TEXT,
  birthday TEXT,
  cadence_weeks INTEGER NOT NULL DEFAULT 0,
  tags_json TEXT NOT NULL DEFAULT '[]',
  vip INTEGER NOT NULL DEFAULT 0,
  search_text TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_contacts_name ON contacts(name);
CREATE VIRTUAL TABLE IF NOT EXISTS contacts_fts USING fts5(content);
CREATE TRIGGER IF NOT EXISTS contacts_ai AFTER INSERT ON contacts BEGIN
  INSERT INTO contacts_fts(rowid, content) VALUES (new.id, new.search_text);
END;
CREATE TRIGGER IF NOT EXISTS contacts_ad AFTER DELETE ON contacts BEGIN
  DELETE FROM contacts_fts WHERE rowid = old.id;
END;
CREATE TRIGGER IF NOT EXISTS contacts_au AFTER UPDATE ON contacts BEGIN
  DELETE FROM contacts_fts WHERE rowid = old.id;
  INSERT INTO contacts_fts(rowid, content) VALUES (new.id, new.search_text);
END;
"""

MIGRATION_11 = """
CREATE TABLE IF NOT EXISTS drafts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  to_json TEXT NOT NULL DEFAULT '[]',
  cc_json TEXT NOT NULL DEFAULT '[]',
  bcc_json TEXT NOT NULL DEFAULT '[]',
  subject TEXT NOT NULL DEFAULT '',
  body TEXT NOT NULL,
  attachments_json TEXT NOT NULL DEFAULT '[]',
  in_reply_to TEXT NOT NULL DEFAULT '',
  reply_all INTEGER NOT NULL DEFAULT 0,
  state TEXT NOT NULL CHECK(state IN ('draft','approved','sent')),
  body_sha256 TEXT NOT NULL,
  approved_at TEXT,
  approved_sha256 TEXT,
  sent_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_drafts_state ON drafts(state, id);
"""

MIGRATION_12 = """
CREATE TABLE IF NOT EXISTS waiting_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  person TEXT NOT NULL,
  question TEXT NOT NULL,
  sent_at TEXT NOT NULL,
  expected_by TEXT,
  channel TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL CHECK(state IN ('waiting','answered','closed')),
  answered_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_waiting_state ON waiting_items(state, sent_at, id);

CREATE TABLE IF NOT EXISTS commitments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  task TEXT NOT NULL,
  due_date TEXT,
  due_text TEXT NOT NULL DEFAULT '',
  text TEXT NOT NULL DEFAULT '',
  direction TEXT NOT NULL CHECK(direction IN ('sent','incoming','unknown')),
  source TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL CHECK(status IN ('open','done','dropped')),
  done_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_commitments_status ON commitments(status, due_date, id);
"""

MIGRATION_13 = """
CREATE TABLE IF NOT EXISTS renewals (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  item TEXT NOT NULL,
  kind TEXT NOT NULL,
  expires_on TEXT NOT NULL,
  lead_days INTEGER NOT NULL,
  reference TEXT NOT NULL DEFAULT '',
  file_path TEXT NOT NULL DEFAULT '',
  notes TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_renewals_expires ON renewals(expires_on, id);
"""

MIGRATION_14 = """
CREATE TABLE IF NOT EXISTS mail_messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  message_id TEXT NOT NULL UNIQUE,
  thread_id TEXT NOT NULL,
  mailbox TEXT NOT NULL CHECK(mailbox IN ('inbox','sent','archive','spam')),
  from_name TEXT NOT NULL DEFAULT '',
  from_email TEXT NOT NULL DEFAULT '',
  to_json TEXT NOT NULL DEFAULT '[]',
  cc_json TEXT NOT NULL DEFAULT '[]',
  subject TEXT NOT NULL DEFAULT '',
  body TEXT NOT NULL DEFAULT '',
  search_text TEXT NOT NULL DEFAULT '',
  received_at TEXT NOT NULL,
  in_reply_to TEXT NOT NULL DEFAULT '',
  unread INTEGER NOT NULL DEFAULT 1,
  manual_category TEXT,
  source TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_mail_thread ON mail_messages(thread_id, received_at, id);
CREATE INDEX IF NOT EXISTS idx_mail_triage ON mail_messages(unread, received_at, id);
CREATE VIRTUAL TABLE IF NOT EXISTS mail_fts USING fts5(content);
CREATE TRIGGER IF NOT EXISTS mail_ai AFTER INSERT ON mail_messages BEGIN
  INSERT INTO mail_fts(rowid, content) VALUES (new.id, new.search_text);
END;
CREATE TRIGGER IF NOT EXISTS mail_ad AFTER DELETE ON mail_messages BEGIN
  DELETE FROM mail_fts WHERE rowid = old.id;
END;
CREATE TRIGGER IF NOT EXISTS mail_au AFTER UPDATE ON mail_messages BEGIN
  DELETE FROM mail_fts WHERE rowid = old.id;
  INSERT INTO mail_fts(rowid, content) VALUES (new.id, new.search_text);
END;
"""

MIGRATION_15 = """
CREATE TABLE IF NOT EXISTS captures (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  text TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT 'cli',
  state TEXT NOT NULL CHECK(state IN ('inbox','triaged','dropped')),
  suggested_destination TEXT NOT NULL,
  suggested_fields_json TEXT NOT NULL DEFAULT '{}',
  destination TEXT,
  fields_json TEXT NOT NULL DEFAULT '{}',
  target_ref TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  triaged_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_captures_state ON captures(state, id);
CREATE TABLE IF NOT EXISTS expenses (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  capture_id INTEGER,
  amount TEXT NOT NULL,
  currency TEXT NOT NULL DEFAULT 'NPR',
  note TEXT NOT NULL DEFAULT '',
  spent_on TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_expenses_date ON expenses(spent_on, id);
"""

MIGRATION_16 = """
CREATE TABLE IF NOT EXISTS watched_folders (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE,
  path TEXT NOT NULL,
  patterns_json TEXT NOT NULL DEFAULT '["*"]',
  recursive INTEGER NOT NULL DEFAULT 0,
  enabled INTEGER NOT NULL DEFAULT 1,
  notes TEXT NOT NULL DEFAULT '',
  last_scan_at TEXT,
  last_scan_counts_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS watched_files (
  folder_name TEXT NOT NULL REFERENCES watched_folders(name) ON UPDATE CASCADE ON DELETE CASCADE,
  rel_path TEXT NOT NULL,
  size INTEGER NOT NULL,
  mtime_ns INTEGER NOT NULL,
  seen_at TEXT NOT NULL,
  PRIMARY KEY(folder_name, rel_path)
);
CREATE INDEX IF NOT EXISTS idx_watched_files_folder ON watched_files(folder_name);
CREATE TABLE IF NOT EXISTS watcher_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  folder_name TEXT NOT NULL REFERENCES watched_folders(name) ON UPDATE CASCADE ON DELETE CASCADE,
  kind TEXT NOT NULL CHECK(kind IN ('new','changed','missing')),
  rel_path TEXT NOT NULL,
  path TEXT NOT NULL,
  size INTEGER,
  mtime_ns INTEGER,
  detected_at TEXT NOT NULL,
  state TEXT NOT NULL CHECK(state IN ('new','acknowledged','dismissed')),
  note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_watcher_events_state ON watcher_events(state, detected_at, id);
CREATE INDEX IF NOT EXISTS idx_watcher_events_folder ON watcher_events(folder_name, rel_path, state);
"""

MIGRATION_17 = """
CREATE TABLE IF NOT EXISTS goals (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  area TEXT NOT NULL DEFAULT 'personal',
  horizon TEXT NOT NULL DEFAULT 'month',
  target_date TEXT,
  progress INTEGER NOT NULL DEFAULT 0,
  notes TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','paused','done','dropped')),
  updates_json TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  done_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_goals_status ON goals(status, target_date, id);
"""

MIGRATION_18 = """
CREATE TABLE IF NOT EXISTS wellbeing_checkins (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT NOT NULL UNIQUE,
  mood INTEGER NOT NULL CHECK(mood BETWEEN 1 AND 5),
  energy INTEGER CHECK(energy IS NULL OR (energy BETWEEN 1 AND 5)),
  sleep_hours REAL CHECK(sleep_hours IS NULL OR (sleep_hours >= 0 AND sleep_hours <= 24)),
  stress INTEGER CHECK(stress IS NULL OR (stress BETWEEN 1 AND 5)),
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_wellbeing_date ON wellbeing_checkins(date, id);
"""

MIGRATION_19 = """
CREATE TABLE IF NOT EXISTS voice_memos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT 'voice',
  recorded_at TEXT NOT NULL,
  language TEXT NOT NULL DEFAULT '',
  duration_s INTEGER CHECK(duration_s IS NULL OR duration_s > 0),
  origin TEXT NOT NULL DEFAULT '',
  transcript TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_voice_recorded ON voice_memos(recorded_at, id);
"""

MIGRATION_21 = """
CREATE TABLE IF NOT EXISTS records (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,
  title TEXT NOT NULL,
  fields_json TEXT NOT NULL DEFAULT '{}',
  due_on TEXT,
  every TEXT NOT NULL DEFAULT '',
  closed_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_records_kind ON records(kind, closed_at);
CREATE TABLE IF NOT EXISTS record_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  record_id INTEGER NOT NULL,
  on_date TEXT NOT NULL,
  value REAL,
  note TEXT NOT NULL DEFAULT '',
  counted INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_record_log ON record_log(record_id, on_date, id);
"""

# How long somebody slept is worth keeping without a number for the mood. SQLite cannot take a NOT NULL off a column, so the table is copied, all or nothing.
MIGRATION_22 = """
BEGIN IMMEDIATE;
DROP TABLE IF EXISTS wellbeing_checkins_new;
CREATE TABLE wellbeing_checkins_new (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT NOT NULL UNIQUE,
  mood INTEGER CHECK(mood IS NULL OR (mood BETWEEN 1 AND 5)),
  energy INTEGER CHECK(energy IS NULL OR (energy BETWEEN 1 AND 5)),
  sleep_hours REAL CHECK(sleep_hours IS NULL OR (sleep_hours >= 0 AND sleep_hours <= 24)),
  stress INTEGER CHECK(stress IS NULL OR (stress BETWEEN 1 AND 5)),
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  CHECK(mood IS NOT NULL OR sleep_hours IS NOT NULL)
);
INSERT INTO wellbeing_checkins_new(id, date, mood, energy, sleep_hours, stress, note, created_at, updated_at)
  SELECT id, date, mood, energy, sleep_hours, stress, note, created_at, updated_at FROM wellbeing_checkins;
DROP TABLE wellbeing_checkins;
ALTER TABLE wellbeing_checkins_new RENAME TO wellbeing_checkins;
CREATE INDEX IF NOT EXISTS idx_wellbeing_date ON wellbeing_checkins(date, id);
COMMIT;
"""

MIGRATIONS = [
    (1, MIGRATION_1),
    (2, MIGRATION_2),
    (3, MIGRATION_3),
    (4, MIGRATION_4),
    (5, MIGRATION_5),
    (6, MIGRATION_6),
    (7, MIGRATION_7),
    (8, MIGRATION_8),
    (9, MIGRATION_9),
    (10, MIGRATION_10),
    (11, MIGRATION_11),
    (12, MIGRATION_12),
    (13, MIGRATION_13),
    (14, MIGRATION_14),
    (15, MIGRATION_15),
    (16, MIGRATION_16),
    (17, MIGRATION_17),
    (18, MIGRATION_18),
    (19, MIGRATION_19),
    # 20 is retired: existing databases have it recorded, so the next one was 21.
    (21, MIGRATION_21),
    (22, MIGRATION_22),
]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def local_day(value: Any) -> str | None:
    """The owner's date of a date or a stored time. Times are stored in UTC: cut off after ten characters, they give the day before until 05:45 in Nepal."""
    text = str(value or "").replace("Z", "+00:00")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return text
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).astimezone().date().isoformat()


class DatabaseUnavailable(RuntimeError):
    """The database file cannot be opened. Sakura never repairs or replaces it by itself."""


class Database:
    def __init__(self, path: Path | str | None = None, connection: sqlite3.Connection | None = None):
        try:
            self._open(path, connection)
        except (sqlite3.DatabaseError, OSError) as exc:
            if self.__dict__.get("_owned"):
                self.conn.close()
            raise DatabaseUnavailable(
                f"could not open database {path}: {exc}. The file was left as it is. If it is damaged, move it aside "
                "and run `sakura data restore FILE` with an earlier export."
            ) from exc

    def _open(self, path: Path | str | None, connection: sqlite3.Connection | None) -> None:
        if connection is not None:
            self.conn = connection
            self._owned = False
        else:
            if path is None:
                raise ValueError("Database requires a path or connection")
            self.path = Path(path).expanduser()
            create_private_folders(self.path.parent)
            # Pre-create the DB with owner-only mode so it is never briefly world-readable.
            if not self.path.exists():
                fd = os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600)
                os.close(fd)
            tighten_private_file(self.path)
            self.conn = sqlite3.connect(str(self.path), timeout=10.0)
            self._owned = True
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA foreign_keys = ON")
            self.conn.execute("PRAGMA secure_delete = ON")
            try:
                self.conn.execute("PRAGMA journal_mode = WAL")
            except sqlite3.DatabaseError:
                pass
            self.conn.execute("PRAGMA busy_timeout = 5000")
        if self.conn.row_factory is None:
            self.conn.row_factory = sqlite3.Row
        try:
            self.conn.execute("PRAGMA secure_delete = ON")
        except sqlite3.DatabaseError:
            pass
        self.migrate()
        if self._owned and hasattr(self, "path"):
            tighten_database_files(self.path)

    def migrate(self) -> None:
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        applied = {
            row[0]
            for row in self.conn.execute("SELECT version FROM schema_migrations").fetchall()
        }
        for version, sql in MIGRATIONS:
            if version in applied:
                continue
            self.conn.executescript(sql)
            self.conn.execute(
                "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(?, ?)",
                (version, utc_now()),
            )
            self.conn.commit()

    def new_connection(self) -> sqlite3.Connection:
        """Open a second connection to the same database for background threads/workers."""
        if self._owned and hasattr(self, "path"):
            conn = sqlite3.connect(str(self.path), timeout=10.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA secure_delete = ON")
            conn.execute("PRAGMA busy_timeout = 5000")
            tighten_database_files(self.path)
            return conn
        return self.conn

    def secure_vacuum(self) -> None:
        """Overwrite free pages and truncate WAL after explicit deletes/prunes."""
        if self.conn.in_transaction:
            self.conn.commit()
        try:
            self.conn.execute("PRAGMA secure_delete = ON")
            from .undo import forget_gone

            forget_gone(self.conn)
            self.conn.execute("VACUUM")
            try:
                self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.DatabaseError:
                pass
        except sqlite3.DatabaseError:
            pass
        if self._owned and hasattr(self, "path"):
            tighten_database_files(self.path)

    def close(self) -> None:
        if self._owned:
            self.conn.close()

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
