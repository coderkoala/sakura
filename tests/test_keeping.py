import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from support import make_app

from sakura import keeping

NOW = datetime(2026, 12, 27, 7, 0, tzinfo=timezone.utc)


class KeepingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = make_app(Path(tmp.name).resolve())
        self.addCleanup(self.app.close)
        db = self.app.db.conn
        for age in (1, 40, 100):
            at = (NOW - timedelta(days=age)).isoformat(timespec="seconds")
            for job, state in ((f"done{age}", "succeeded"), (f"waits{age}", "queued")):
                db.execute("INSERT INTO jobs(id, kind, payload_json, state, created_at, updated_at) VALUES(?, 'command', '{}', ?, ?, ?)", (job, state, at, at))
                db.executemany("INSERT INTO job_logs(job_id, ts, stream, line) VALUES(?, ?, ?, 'x')", [(job, at, "stdout"), (job, at, "reminder")])
            db.execute("INSERT INTO model_calls(ts, provider_id, model, locality, status) VALUES(?, 'p', 'm', 'local', 'succeeded')", (at,))
            db.execute("INSERT INTO notifications(ts, title, body) VALUES(?, 't', 'b')", (at,))
        db.commit()
        self.app.memory.add("user", "keep me")
        self.app.executor.execute("time.now", {})

    def rows(self, table):
        return self.app.db.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def test_nothing_goes_until_the_owner_sets_a_time(self):
        self.assertIsNone(keeping.when_due(self.app, NOW))
        self.assertEqual((self.rows("model_calls"), self.rows("job_logs")), (3, 12))
        for wrong in (1, 6, 5000):
            with self.assertRaises(keeping.KeepingError):
                keeping.keep(self.app.db, wrong)

    def test_old_technical_logs_only(self):
        untouched = {table: self.rows(table) for table in ("execution_records", "memories", "approvals", "jobs")}
        keeping.keep(self.app.db, 30)
        self.assertEqual(keeping.when_due(self.app, NOW), {"model_calls": 2, "job_logs": 2, "notifications": 2})
        self.assertEqual({table: self.rows(table) for table in untouched}, untouched)
        self.assertGreater(untouched["execution_records"], 0)
        self.assertEqual(self.app.db.conn.execute("SELECT COUNT(*) FROM job_logs WHERE stream = 'reminder'").fetchone()[0], 6)
        self.assertIsNone(keeping.when_due(self.app, NOW + timedelta(hours=5)))
        self.assertIsNotNone(keeping.when_due(self.app, NOW + timedelta(days=1)))
        keeping.keep(self.app.db, 0)
        self.assertIsNone(keeping.when_due(self.app, NOW + timedelta(days=9)))
