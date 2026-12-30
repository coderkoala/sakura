import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import make_app

from sakura import containers, meant

ONE, TWO, THREE = ("1" * 64, "2" * 64, "3" * 64)
DOCKER = r'''#!/bin/sh
here=$(dirname "$0")
echo "$*" >> "$here/asked"
case "$1" in
ps) cat "$here/list" ;;
inspect) for last; do :; done; cat "$here/$last" ;;
logs) for last; do :; done; cat "$here/$last.log" >&2 ;;
restart) for last; do :; done; cp "$here/after" "$here/$last" ;;
esac
'''


def row(which, name, state, code=0, memory="false", restarts=0, policy="no", health=""):
    return "\t".join((which, f"/{name}", state, str(code), memory, str(restarts), "2026-12-30T08:00:00.123456789Z", "2026-12-30T09:30:00.5Z", policy, "postgres:17", health, "/srv/shop as /var/lib/postgresql/data|")) + "\n"


class ContainersCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bin = Path(tmp.name).resolve() / "bin"
        self.bin.mkdir()
        (self.bin / "docker").write_text(DOCKER)
        (self.bin / "docker").chmod(0o755)
        (self.bin / "list").write_text(f"{ONE}\tshop-db\n{TWO}\tshop-web\n{THREE}\tphotos\n")
        (self.bin / ONE).write_text(row(ONE, "shop-db", "exited", 137))
        (self.bin / f"{ONE}.log").write_text("".join(f"2026-12-30 09:2{n} ERROR: cannot write to disk {n}\n" for n in range(4)) + "FATAL: postgres://me:hunter2@db/shop refused, password=hunter2\n\x1b[31mbye\x1b[0m\n")
        env = mock.patch.dict(os.environ, {"PATH": f"{self.bin}:{os.environ['PATH']}"})
        env.start()
        self.addCleanup(env.stop)
        self.app = make_app(self.bin.parent)
        self.addCleanup(self.app.close)

    def look(self, name):
        result = self.app.executor.execute("programs.container", {"name": name})
        self.assertEqual(result.status, "succeeded", result.error)
        return result.output

    def test_why_it_stopped_and_what_its_log_says(self):
        found = self.look("the shop db container")
        said = "\n".join(containers.lines(found))
        self.assertIn("Exit code 137: it was killed", said)
        self.assertIn("ERROR: cannot write to disk 3 (4 times)", said)
        self.assertIn("does not start by itself", said)
        self.assertIn("/srv/shop as /var/lib/postgresql/data", said)
        self.assertIn("--since 2026-12-30T08", (self.bin / "asked").read_text())
        self.assertNotIn("hunter2", str(found))
        self.assertNotIn("\x1b", str(found))

    def test_settings_are_never_read(self):
        self.look("shop-db")
        asked = (self.bin / "asked").read_text()
        self.assertNotIn(".Env", asked)
        self.assertIn("--format", next(line for line in asked.splitlines() if line.startswith("inspect")))

    def test_other_states(self):
        for text, expected in (
            (row(ONE, "shop-db", "running", health="unhealthy"), "its own health check fails"), (row(ONE, "shop-db", "restarting", 1, restarts=7), "again and again"),
            (row(ONE, "shop-db", "exited", 137, memory="true"), "more memory"), (row(ONE, "shop-db", "exited", 42), "an error of its own"), (row(ONE, "shop-db", "paused"), "is paused"),
        ):
            with self.subTest(expected):
                (self.bin / ONE).write_text(text)
                self.assertIn(expected, "\n".join(containers.lines(self.look("shop-db"))))

    def test_a_name_has_to_be_clear(self):
        for name, says in (("shop", "several containers fit"), ("mail", "There are: shop-db"), ("the container", "no container")):
            with self.subTest(name):
                result = self.app.executor.execute("programs.container", {"name": name})
                self.assertNotEqual(result.status, "succeeded")
                self.assertIn(says, str(result.error))

    def test_a_restart_asks_and_is_looked_at_afterwards(self):
        (self.bin / "after").write_text(row(ONE, "shop-db", "running"))
        waiting = self.app.executor.execute("programs.container_restart", {"name": "shop-db"}, actor="model", source="model")
        self.assertEqual(waiting.status, "approval_required")
        self.assertNotIn("restart", (self.bin / "asked").read_text())
        with mock.patch.object(containers, "wait"):
            done = self.app.executor.execute("programs.container_restart", {"name": "shop-db"}, interactive_approver=lambda payload: True)
            self.assertEqual((done.status, done.output["before"]), ("succeeded", "exited"), done.error)
            self.assertIn(f"restart {ONE}", (self.bin / "asked").read_text())
            (self.bin / "after").write_text(row(ONE, "shop-db", "exited", 1))
            again = self.app.executor.execute("programs.container_restart", {"name": "shop-db"}, interactive_approver=lambda payload: True)
        self.assertNotEqual(again.status, "succeeded")

    def test_docker_that_does_not_answer(self):
        (self.bin / "docker").write_text("#!/bin/sh\necho 'Cannot connect to the Docker daemon' >&2\nexit 1\n")
        self.assertIn("Cannot connect", str(self.app.executor.execute("programs.container", {"name": "shop-db"}).error))

    def test_sentences(self):
        for text in ("What is wrong with my shop-db container?", "Why did the container photos stop?", "Show me the docker logs of photos"):
            self.assertIn("programs.container", meant.tools(text) if hasattr(meant, "tools") else meant.meant(text), text)


if __name__ == "__main__":
    unittest.main()
