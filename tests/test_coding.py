import contextlib
import io
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from support import make_app
from sakura import coding

BWRAP = shutil.which("bwrap") and subprocess.run(
    ["bwrap", "--ro-bind", "/", "/", "--unshare-all", "true"], capture_output=True, check=False).returncode == 0


def ask(path, op, args):
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(20)
        client.connect(str(path))
        client.sendall(json.dumps({"op": op, "args": args}).encode() + b"\n")
        data = b""
        while chunk := client.recv(65536):
            data += chunk
    return json.loads(data)


class Folders(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve() / "home"
        self.project = self.home / "work" / "thing"
        self.project.mkdir(parents=True)
        (self.home / ".ssh").mkdir()
        self.private = coding.private_folders(self.home, self.home / ".config/sakura", self.home / ".local/share/sakura")

    def check(self, path, **more):
        return coding.check_folder(path, self.home, self.private, **more)


class WhatMayBeOpened(Folders):
    def test_a_project_is_fine(self):
        self.assertEqual(self.check(self.project), self.project)

    def test_home_system_and_private_folders_are_refused(self):
        (self.home / "work" / "link").symlink_to(self.home / ".ssh")
        for path in (self.home, self.home.parent, Path("/"), Path("/usr/lib"), Path("/etc"), self.home / ".ssh",
                     self.home / "work" / "link"):
            with self.subTest(path=path), self.assertRaises(coding.CodingError):
                self.check(path)
            with self.subTest(grant=path), self.assertRaises(coding.CodingError):
                self.check(path, what="path")

    def test_a_folder_that_holds_a_private_one_is_refused(self):
        (self.home / ".config" / "sakura").mkdir(parents=True)
        with self.assertRaises(coding.CodingError):
            self.check(self.home / ".config")

    def test_links_in_git_are_not_followed(self):
        git = self.project / ".git"
        git.symlink_to(self.home / ".ssh")
        with self.assertRaises(coding.CodingError):
            coding.git_guards(self.project)
        git.unlink()
        git.mkdir()
        (git / "hooks").symlink_to(self.home / ".ssh")
        with self.assertRaises(coding.CodingError):
            coding.git_guards(self.project)


@unittest.skipUnless(BWRAP, "bubblewrap does not work here")
class TheWall(Folders):
    def setUp(self):
        super().setUp()
        self.other = self.home / "work" / "other"
        self.other.mkdir()
        (self.other / "secret").write_text("hidden")
        (self.home / ".ssh" / "id").write_text("hidden")
        subprocess.run(["git", "init", "-q", str(self.project)], check=True)
        shutil.rmtree(self.project / ".git" / "hooks", ignore_errors=True)
        for name in ("state", "sockets", "package"):
            (self.home / "s" / name).mkdir(parents=True)
        self.box = coding.Sandbox(project=self.project, state=self.home / "s/state", sockets=self.home / "s/sockets",
                                  package=self.home / "s/package", node=Path("/usr/bin/node"), home=self.home)

    def sh(self, command):
        argv = coding.sandbox_argv(self.box, ["/bin/bash", "-c", command], {"PATH": "/usr/bin:/bin", "HOME": str(self.home)})
        return subprocess.run(argv, capture_output=True, text=True, timeout=30, check=False, stdin=subprocess.DEVNULL,
                              env={**os.environ, "A_TOKEN": "hidden"})

    def test_the_project_is_free(self):
        done = self.sh("echo made > file && mkdir sub && git add file && git -c user.name=a -c user.email=a@b commit -qm x && cat file")
        self.assertEqual((done.returncode, done.stdout), (0, "made\n"), done.stderr)
        self.assertEqual((self.project / "file").read_text(), "made\n")

    def test_commits_carry_the_owners_name_and_nothing_else_of_their_settings(self):
        for key, value in (("user.name", "Some One"), ("user.email", "one@example.org"), ("http.extraheader", "hidden")):
            subprocess.run(["git", "-C", str(self.project), "config", key, value], check=True)
        self.assertEqual(coding.git_identity(self.project), {
            "GIT_AUTHOR_NAME": "Some One", "GIT_COMMITTER_NAME": "Some One",
            "GIT_AUTHOR_EMAIL": "one@example.org", "GIT_COMMITTER_EMAIL": "one@example.org"})

    def test_ways_out(self):
        for command in (
            f"cat {self.other}/secret", f"cat {self.home}/.ssh/id", f"ln -s {self.other}/secret l; cat l",
            "echo x > /etc/x", "echo x > /usr/x", "ls /run/user/*", "ls /var/run/docker.sock", "ls /dev/sd* /dev/nvme*",
            "echo x > .git/hooks/pre-commit", "echo x >> .git/config", "mkdir .git/hooks/x",
            "mv .git old", "rm -rf .git/hooks && mkdir .git/hooks && echo x > .git/hooks/pre-commit",
            "umount .git/hooks && echo x > .git/hooks/pre-commit", "mount -o remount,rw /usr",
            f"echo x > {self.box.package}/x", f"echo x > {self.box.sockets}/x",
            "exec 3<>/dev/tcp/1.1.1.1/53",
        ):
            with self.subTest(command=command):
                done = self.sh(command)
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertNotIn("hidden", done.stdout)
        self.assertFalse((self.project / ".git" / "hooks" / "pre-commit").exists())
        self.assertTrue((self.project / ".git" / "config").exists())

    def test_writing_outside_fails_instead_of_getting_lost(self):
        for place in (self.home / "new", self.home / "work" / "new", Path("/new"), Path("/run/new"), Path("/var/new")):
            with self.subTest(place=place):
                self.assertNotEqual(self.sh(f"echo x > {place}").returncode, 0)
        self.assertEqual(self.sh(f"echo x > {self.box.state}/new && echo x > {self.project}/new").returncode, 0)

    def test_nothing_of_the_computer_shows(self):
        self.assertNotIn("hidden", self.sh("env").stdout)
        self.assertLess(int(self.sh("ls -d /proc/[0-9]* | wc -l").stdout), 8)

    def test_a_service_on_this_computer_is_out_of_reach(self):
        with socket.create_server(("127.0.0.1", 0)) as server:
            port = server.getsockname()[1]
            self.assertNotEqual(self.sh(f"exec 3<>/dev/tcp/127.0.0.1/{port}").returncode, 0)

    def test_what_the_owner_adds(self):
        self.box.grants = [coding.Grant(self.other, False)]
        self.assertEqual(self.sh(f"cat {self.other}/secret").stdout, "hidden")
        self.assertNotEqual(self.sh(f"echo x > {self.other}/new").returncode, 0)
        self.box.grants = [coding.Grant(self.other, True)]
        self.assertEqual(self.sh(f"echo x > {self.other}/new").returncode, 0)


class TheBroker(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve()
        self.app = make_app(self.folder / "home")
        self.app.memory.add("user", "deploys go out on Tuesday", source="cli")
        self.project = self.folder / "project"
        self.project.mkdir()
        self.asked, self.say = [], False
        self.path = self.folder / "broker"

        def approve(_app, record):
            self.asked.append(record)
            return self.say

        broker = coding.Broker(self.path, lambda: type(self.app).create(paths=self.app.paths, config=self.app.config),
                               self.project, approve)
        self.addCleanup(broker.close)

    def test_memory_is_searched_without_asking(self):
        reply = ask(self.path, "recall", {"query": "deploys"})
        self.assertTrue(reply["ok"], reply)
        self.assertIn("Tuesday", reply["text"])
        self.assertEqual(self.asked, [])

    def test_a_no_runs_nothing(self):
        target = self.folder / "made"
        reply = ask(self.path, "outside", {"command": f"touch {target}"})
        self.assertFalse(reply["ok"])
        self.assertEqual([each["args"]["command"] for each in self.asked], [f"touch {target}"])
        self.assertFalse(target.exists())
        self.assertEqual(self.app.approvals.get(self.asked[0]["id"])["status"], "denied")

    def test_a_yes_runs_exactly_that_once(self):
        self.say = True
        target = self.folder / "made"
        reply = ask(self.path, "outside", {"command": f"echo one >> {target}; cat {target}", "folder": str(self.folder)})
        self.assertTrue(reply["ok"], reply)
        self.assertIn("one", reply["text"])
        self.assertEqual(target.read_text(), "one\n")
        self.assertEqual(self.app.approvals.get(self.asked[0]["id"])["status"], "used")
        ask(self.path, "outside", {"command": f"echo one >> {target}; cat {target}", "folder": str(self.folder)})
        self.assertEqual(len(self.asked), 2)

    def test_private_places_stay_refused(self):
        self.say = True
        reply = ask(self.path, "outside", {"command": "ls", "folder": str(Path.home() / ".ssh")})
        self.assertFalse(reply["ok"])
        self.assertEqual(self.asked, [])

    def test_the_log_says_it_came_from_coding(self):
        ask(self.path, "recall", {"query": "deploys"})
        row = self.app.db.conn.execute("SELECT actor, source FROM execution_records ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual(tuple(row), ("model", "code"))

    def test_a_note_is_saved_only_after_a_yes(self):
        self.assertFalse(ask(self.path, "remember", {"content": "likes tabs"})["ok"])
        self.say = True
        self.assertTrue(ask(self.path, "remember", {"content": "likes spaces"})["ok"])
        saved = [each["content"] for each in self.app.memory.list()]
        self.assertIn("likes spaces", saved)
        self.assertNotIn("likes tabs", saved)

    def test_nothing_else_can_be_asked_for(self):
        for op, args in (("shell.run", {"command": "true"}), ("approve", {"id": "x"}), ("recall", []), (None, {})):
            with self.subTest(op=op):
                self.assertFalse(ask(self.path, op, args)["ok"])
        self.assertTrue(ask(self.path, "recall", {"query": "deploys"})["ok"], "a bad request ended the broker")

    def test_without_a_window_it_waits_for_the_other_terminal(self):
        with mock.patch.dict(os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}):
            pending = self.app.executor.execute("shell.run", {"command": "true"}, actor="model", source="code")
            waiting = self.app.approvals.get(pending.approval_id)
            other = type(self.app).create(paths=self.app.paths, config=self.app.config)
            other.approvals.approve(waiting["id"], waiting["args_digest"])
            self.assertTrue(coding.ask_owner(self.app, waiting))


@unittest.skipUnless(shutil.which("node"), "needs node")
class TheNote(unittest.TestCase):
    def test_which_paths_are_called_hidden(self):
        cases = {
            "ls /home/a/work": "/home/a/work", "cat /home/a/notes.md": "/home/a/notes.md", "ls ..": "/home/a/work",
            "cp x ../other/": "/home/a/work/other", "cat '/srv/data'": "/srv/data",
            "ls": "", "cat src/a.py /home/a/work/thing/b": "", "ls /usr/lib": "", "sed -i 's/a/b/' f": "", "cat /open/file": "",
            "curl http://127.0.0.1/x": "", "echo a/b": "",
        }
        script = ("import(process.argv[1]).then((m) => console.log(JSON.stringify(JSON.parse(process.argv[2])"
                  ".map((command) => m.hiddenPath({command}, '/home/a/work/thing', ['/usr', '/open'])))))")
        extension = Path(__file__).resolve().parents[1] / "coding" / "sakura.js"
        done = subprocess.run(["node", "-e", script, extension.as_uri(), json.dumps(list(cases))], capture_output=True,
                              text=True, timeout=30, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(dict(zip(cases, json.loads(done.stdout))), cases)


class TheModel(unittest.TestCase):
    def test_only_a_model_on_this_computer(self):
        with tempfile.TemporaryDirectory() as folder:
            for url in ("https://api.example.com/v1", "http://192.168.1.4:8080/v1"):
                with self.subTest(url=url), self.assertRaises(coding.CodingError):
                    coding.model_relay(Path(folder) / "model", url)

    def test_the_relay_passes_both_ways(self):
        with tempfile.TemporaryDirectory() as folder, socket.create_server(("127.0.0.1", 0)) as server:
            def echo():
                client, _ = server.accept()
                with client:
                    client.sendall(b"got " + client.recv(100))
            thread = threading.Thread(target=echo)
            thread.start()
            relay = coding.model_relay(Path(folder) / "model", f"http://127.0.0.1:{server.getsockname()[1]}/v1")
            with socket.socket(socket.AF_UNIX) as client:
                client.connect(str(Path(folder) / "model"))
                client.sendall(b"hello")
                self.assertEqual(client.recv(100), b"got hello")
            thread.join()
            relay.shutdown()
            relay.server_close()

    def test_settings_fit_the_context(self):
        with tempfile.TemporaryDirectory() as folder:
            coding.write_settings(Path(folder), model="m", context=32768)
            models = json.loads((Path(folder) / "agent/models.json").read_text())["providers"]
            settings = json.loads((Path(folder) / "agent/settings.json").read_text())
        self.assertEqual(list(models), ["sakura"])
        self.assertTrue(models["sakura"]["baseUrl"].startswith("http://127.0.0.1:"))
        self.assertLess(settings["compaction"]["reserveTokens"] + settings["compaction"]["keepRecentTokens"], 32768)

    def test_it_says_what_is_missing(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(coding, "find_node", return_value=Path("/usr/bin/node")), \
                mock.patch.object(coding.shutil, "which", return_value="/usr/bin/bwrap"), contextlib.redirect_stdout(io.StringIO()):
            self.assertIn("sakura code setup", coding.missing(Path(folder)))


if __name__ == "__main__":
    unittest.main()
