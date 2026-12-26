import tempfile
import unittest
from pathlib import Path

from support import make_app

SCOPES = {"memories": "memories", "contacts": "contacts", "drafts": "drafts", "waiting": "waiting_items", "commitments": "commitments", "expenses": "expenses", "goals": "goals",
          "wellbeing": "wellbeing_checkins", "captures": "captures", "records": "records"}


class DeleteScopeTests(unittest.TestCase):
    """`sakura data delete --scope X` deletes X. Everything else stays."""

    def fill(self, tmp):
        (Path(tmp) / "home").mkdir()
        app = make_app(Path(tmp))
        app.memory.add("user", "the bins go out on Tuesday")
        app.contacts.add("Priya")
        app.drafts.add(to=["a@x.org"], subject="Hi", body="Hello there")
        app.waiting.add("Priya", "When?", sent_at="2026-12-20")
        app.commitments.add("send the quote")
        app.captures.add("todo: x")
        app.goals.add("Read more")
        app.wellbeing.add(mood=3)
        app.records.add("task", "Tax form")
        app.records.add("habit", "walk")
        app.records.log("walk")
        app.db.conn.execute("INSERT INTO session_state(key, value) VALUES('focus.quiet', '{}')")
        app.db.conn.commit()
        return app

    def count(self, app):
        return {table: app.db.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in (*SCOPES.values(), "record_log")}

    def test_one_scope_leaves_the_others_alone(self):
        for scope, table in (*SCOPES.items(), ("mail", None), ("voice", None), ("watchers", None), ("conversations", None)):
            with self.subTest(scope), tempfile.TemporaryDirectory() as tmp:
                app = self.fill(tmp)
                before = self.count(app)
                self.assertGreater(before["records"], 0)
                app.data.delete(scope, apply=True)
                gone = {table} | ({"record_log"} if scope == "records" else set())
                self.assertEqual(self.count(app), {name: 0 if name in gone else number for name, number in before.items()})
                app.close()

    def test_all_deletes_all_of_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = self.fill(tmp)
            app.data.delete("all", apply=True)
            self.assertEqual(set(self.count(app).values()), {0})
            self.assertIsNone(app.db.conn.execute("SELECT 1 FROM session_state WHERE key LIKE 'focus.%'").fetchone())
            app.close()


if __name__ == "__main__":
    unittest.main()
