import getpass
import json
import os
import re
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from support import make_app

from sakura import opening, sites
from sakura.capabilities import CapabilityError
from sakura.feeds import feed_for, switch
from sakura.instant import answer_now
from sakura.opening import programs


class OpeningTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.menu = self.tmp / "data" / "applications"
        self.menu.mkdir(parents=True)
        patch = mock.patch.dict("os.environ", {"HOME": str(self.tmp), "XDG_DATA_HOME": str(self.tmp / "data"), "XDG_DATA_DIRS": str(self.tmp / "none"), "DISPLAY": ":99", "WAYLAND_DISPLAY": ""})
        patch.start()
        self.addCleanup(patch.stop)
        self.entry("a_fox", "Test Fox")
        self.entry("b", "Test Notes")
        self.entry("c", "Hidden Fox", "NoDisplay=true\n")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.tmp)
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)

    def entry(self, key, name, more="", run="true"):
        (self.menu / f"{key}.desktop").write_text(f"[Desktop Entry]\nType=Application\nName={name}\nExec={run}\n{more}\n[Desktop Action x]\nName=Other\nExec=false\n")

    def ask(self, tool, **args):
        return self.app.executor.execute(tool, args, actor="model", source="cli")

    def do(self, tool, **args):
        first = self.ask(tool, **args)
        self.assertEqual(first.status, "approval_required", first.error)
        self.app.approvals.approve(first.approval_id, first.args_digest)
        return self.app.executor.execute(tool, args, actor="model", source="cli", approval_id=first.approval_id)

    def test_only_programs_of_the_menu(self):
        mine = {Path(key).stem: name for key, name in programs({"HOME": str(self.tmp), "XDG_DATA_HOME": str(self.tmp / "data"), "XDG_DATA_DIRS": "/none"}).items() if name.startswith(("Test", "Hidden"))}
        self.assertEqual(mine, {"a_fox": "Test Fox", "b": "Test Notes"})
        for name in ("nothing like it", "test", "Hidden Fox", "true", "/bin/sh"):
            self.assertNotIn(self.ask("programs.open", program=name).status, ("approval_required", "succeeded"), name)

    def test_a_site_opens_only_on_the_owners_words(self):
        for text, wanted in (
            ("Open YouTube.", ("YouTube", None)), ("Please open the YouTube website", ("YouTube", None)), ("go to www.youtube.com", ("YouTube", None)), ("Open Google Maps, please.", ("Google Maps", None)),
            ("Search YouTube for lo-fi & chill #1", ("YouTube", "lo-fi & chill #1")), ("Play some lo-fi on YouTube.", ("YouTube", "some lo-fi")), ("search for cats and dogs on Google", ("Google", "cats and dogs")),
            ("Show me Thamel on the map.", ("Google Maps", "Thamel")), ("Google the bus to Pokhara", ("Google", "the bus to Pokhara")),
            # not these
            ("Open the letter from the bank", None), ("Open example.org", None), ("open youtube.com/watch?v=1", None), ("Open youtube.com.evil.example", None), ("google calendar", None), ("Search YouTube for it", None),
            ("Search YouTube for cats and mute the sound", None), ("Search for cats on YouTube and mute the sound", None), ("Find the invoice on Google Drive", None), ("Search my notes for cats", None), ("Search volume to 30%", None),
        ):
            with self.subTest(text):
                args = sites.asked(text)
                self.assertEqual(args and (args["site"], args.get("search")), wanted)
        with mock.patch("sakura.opening._start") as start:
            self.assertEqual(answer_now(self.app, "Search YouTube for R&B?q=1#x").answer, "YouTube, with a search for R&B?q=1#x, is opening in the browser.")
            self.assertEqual(start.call_args.args[1], ["open", "https://www.youtube.com/results?search_query=R%26B%3Fq%3D1%23x"])
            start.reset_mock()
            # No model gets near it: not listed, not found, not by its name, not in a plan.
            self.assertNotIn("programs__site", json.dumps(self.app.registry.model_tools()))
            self.assertIsNone(self.app.registry.capability_for_tool_name("cap_programs__site"))
            for source in ("model", "cli", "job", "task"):
                self.assertEqual(self.app.executor.execute("programs.site", {"site": "YouTube"}, actor="model", source=source).status, "denied")
            plan = self.app.executor.execute("plan.run", {"steps": [json.dumps({"tool": "programs.site", "args": {"site": "YouTube"}}), json.dumps({"tool": "sound.mute", "args": {"muted": True}})]}, actor="model", source="model")
            self.assertNotIn(plan.status, ("approval_required", "succeeded"))
            start.assert_not_called()

    def test_the_web_is_searched_in_the_browser(self):
        for text, wanted in (("Search the web for cheap flights to Delhi.", "cheap flights to Delhi"), ("look online for a red bicycle", "a red bicycle"), ("Search for momo recipes online", "momo recipes"),
                             ("Search the web for it", None), ("Search the web for cats and mute the sound", None), ("Search my notes for cats", None), ("Search the web", None)):
            with self.subTest(text):
                self.assertEqual((sites.on_the_web(text) or {}).get("search"), wanted)
        with mock.patch("sakura.opening._start") as start:
            self.assertIn("DuckDuckGo, with a search for momo recipes", answer_now(self.app, "Search the web for momo recipes.").answer)
            start.reset_mock()
            with mock.patch.object(type(self.app.web), "enabled", new_callable=mock.PropertyMock, return_value=True):
                answer_now(self.app, "Search the web for momo recipes.")  # then she reads the pages herself
            start.assert_not_called()

    @unittest.skipUnless(shutil.which("gio"), "gio is not installed")
    def test_it_stays_open(self):
        script, mark = self.tmp / "run.sh", self.tmp / "mark"
        script.write_text(f"#!/bin/sh\nsleep 1\necho $$ > {mark}\n")
        script.chmod(0o755)
        self.entry("d", "Test Late", run=str(script))
        done = self.do("programs.open", program="test late")
        self.assertEqual(done.status, "succeeded", done.error)
        until = time.time() + 10
        while not mark.exists() and time.time() < until:
            time.sleep(0.1)
        self.assertTrue(mark.exists(), "it went on after it was started")

    def test_rename_and_back(self):
        old, taken = self.tmp / "photo1.jpg", self.tmp / "taken.jpg"
        old.write_text("a")
        taken.write_text("b")
        for name in ("taken.jpg", "../x.jpg", "..", "", "id_rsa"):
            self.assertNotIn(self.ask("files.rename", path=str(old), name=name).status, ("approval_required", "succeeded"), name)
        self.assertEqual(self.do("files.rename", path=str(old), name="cat.jpg").status, "succeeded")
        self.assertEqual((old.exists(), (self.tmp / "cat.jpg").read_text(), taken.read_text()), (False, "a", "b"))
        self.assertEqual(self.do("undo.last").status, "succeeded")
        self.assertEqual((old.read_text(), (self.tmp / "cat.jpg").exists()), ("a", False))

    def test_move_into_a_folder_and_back(self):
        papers, old = self.tmp / "Documents", self.tmp / "ticket.txt"
        papers.mkdir()
        old.write_text("a")
        (papers / "taken.txt").write_text("b")
        (self.tmp / "taken.txt").write_text("c")
        (self.tmp / ".config").mkdir()
        for path, folder in ((old, self.tmp / ".config"), (old, self.tmp / ".config" / "autostart"), (old, "/tmp"), (old, "/etc"), (old, self.tmp), (self.tmp / "taken.txt", papers), (papers, papers / "in"), (self.tmp / "none.txt", papers), (old, papers / "no" / "such"), (self.tmp / ".config", papers)):
            self.assertNotIn(self.ask("files.move", path=str(path), folder=str(folder)).status, ("approval_required", "succeeded"), (path, folder))
        self.assertEqual((opening._spot(Path.home()), opening._spot(Path.home() / "roof"), opening._spot(Path("/srv/a"))), ("your home folder", "roof in your home folder", "the folder /srv/a"))
        done = self.do("files.move", path=str(old), folder=str(papers / "trips"))
        self.assertEqual((done.status, (papers / "trips" / "ticket.txt").read_text(), old.exists()), ("succeeded", "a", False), done.error)
        self.assertEqual(self.do("undo.last").status, "succeeded")
        self.assertEqual(old.read_text(), "a")

    def test_one_passage_of_a_file(self):
        compose = self.tmp / "docker-compose.yml"
        before = 'services:\r\n  photos:\r\n    ports: ["8080:80"]\r\n  papers:\r\n    ports: ["8080:8000"]\r\n    environment:\r\n      DB_PASSWORD: tr0ub4dor-and-3\r\n'
        compose.write_bytes(before.encode())
        compose.chmod(0o750)
        change = {"path": str(compose), "old": "8080:8000", "new": "8081:8000"}
        waiting = self.ask("files.edit", **change)
        card = self.app.approvals.get(waiting.approval_id)
        shown = json.dumps(card, default=str)
        self.assertIn('ports: [\\"8081:8000\\"]'.replace("\\\\", "\\"), shown.replace("\\\\", "\\"))
        self.assertNotIn("tr0ub4dor", shown)
        done = self.do("files.edit", **change)
        self.assertEqual(done.status, "succeeded", done.error)
        self.assertEqual(compose.read_bytes().decode(), before.replace("8080:8000", "8081:8000"))
        self.assertEqual(compose.stat().st_mode & 0o777, 0o750)
        kept = " ".join(str(value) for table in ("undo_records", "execution_records", "approvals") for row in self.app.db.conn.execute(f"SELECT * FROM {table}") for value in tuple(row))
        self.assertNotIn("tr0ub4dor", kept, "the rest of the file is not copied anywhere")
        self.assertEqual(self.do("undo.last").status, "succeeded")
        self.assertEqual(compose.read_bytes().decode(), before)
        self.assertEqual(compose.stat().st_mode & 0o777, 0o750)

    def test_what_is_not_changed(self):
        notes, data, link = self.tmp / "notes.txt", self.tmp / "data.json", self.tmp / "link.txt"
        notes.write_text("milk\neggs\nmilk\npassword: hunter2hunter2\n")
        data.write_text('{"a": 1}')
        link.symlink_to(notes)
        (self.tmp / ".bashrc").write_text("a=1\n")
        for path, old, new, why in ((notes, "milk", "tea", "2 times"), (notes, "bread", "tea", "exactly so"), (notes, "eggs", "eggs", "the same"), (notes, "password: hunter2hunter2", "x", "password"), (notes, "eggs", "<redacted-secret>", "password"),
                                    (data, "1}", "1", "could no longer be read"), (self.tmp / ".bashrc", "a=1", "a=2", "hidden"), (self.tmp / "gone.txt", "a", "b", "files.write"), (Path("/etc/hosts"), "localhost", "b", "outside")):
            asked = self.ask("files.edit", path=str(path), old=old, new=new)
            self.assertNotIn(asked.status, ("approval_required", "succeeded"), (path, old))
            self.assertIn(why, asked.error, (path, old))
        self.assertIn(str(notes), json.dumps(self.app.approvals.get(self.ask("files.edit", path=str(link), old="eggs", new="tea").approval_id), default=str), "the card names the file that the link leads to")
        self.assertEqual(self.do("files.edit", path=str(notes), old="eggs\n", new="").status, "succeeded")
        notes.write_text(notes.read_text() + "more\n")
        self.assertNotEqual(self.do("undo.last").status, "succeeded", "somebody has changed it since")
        self.assertTrue(notes.read_text().endswith("more\n"))

    def test_a_yes_counts_for_the_file_that_was_shown(self):
        notes = self.tmp / "notes.txt"
        notes.write_text("milk\neggs\n")
        waiting = self.ask("files.edit", path=str(notes), old="eggs", new="tea")
        notes.write_text("no milk\neggs\n")
        self.app.approvals.approve(waiting.approval_id, waiting.args_digest)
        self.app.executor.execute("files.edit", {"path": str(notes), "old": "eggs", "new": "tea"}, actor="model", source="model", approval_id=waiting.approval_id)
        self.assertEqual(notes.read_text(), "no milk\neggs\n")

    def test_a_new_text_file(self):
        (self.tmp / "there.txt").write_text("a")
        for name in ("there.txt", "run.sh", "x.desktop", ".hidden.txt", "no/such.txt"):
            self.assertNotIn(self.ask("files.write", path=str(self.tmp / name), text="b").status, ("approval_required", "succeeded"), name)
        done = self.do("files.write", path=str(self.tmp / "list.txt"), text="milk\neggs")
        self.assertEqual((done.status, (self.tmp / "list.txt").read_text(), (self.tmp / "there.txt").read_text()), ("succeeded", "milk\neggs\n", "a"), done.error)

    def test_only_what_was_written_here_can_be_written_anew(self):
        letter, theirs = self.tmp / "letter.txt", self.tmp / "theirs.txt"
        theirs.write_text("a")
        self.assertIn("nothing is overwritten", self.ask("files.write", path=str(theirs), text="b", again=True).error)
        self.assertEqual(self.do("files.write", path=str(letter), text="long").status, "succeeded")
        self.assertIn("again=true", self.ask("files.write", path=str(letter), text="short").error)
        done = self.do("files.write", path=str(letter), text="short", again=True)
        self.assertEqual((done.status, letter.read_text()), ("succeeded", "short\n"), done.error)
        self.assertEqual(self.do("undo.last").status, "succeeded")
        self.assertEqual(letter.read_text(), "long\n")
        self.do("files.write", path=str(self.tmp / "b.txt"), text="one")
        (self.tmp / "b.txt").write_text("changed by the owner")
        self.assertNotIn("again=true", self.ask("files.write", path=str(self.tmp / "b.txt"), text="two", again=True).error)
        self.assertEqual((self.tmp / "b.txt").read_text(), "changed by the owner")
        (self.tmp / "c.txt").symlink_to(letter)
        self.assertIn("nothing is overwritten", self.ask("files.write", path=str(self.tmp / "c.txt"), text="two", again=True).error)

    def tools(self, **scripts):
        """Programs that only pretend, first in the PATH."""
        place = self.tmp / "fakes"
        place.mkdir(exist_ok=True)
        for name, body in scripts.items():
            (place / name).write_text(f"#!/bin/sh\n{body}\n")
            (place / name).chmod(0o755)
        path = f"{place}:{os.environ['PATH']}"
        patch = mock.patch.dict("os.environ", {"PATH": path})
        patch.start()
        self.addCleanup(patch.stop)

    def test_print(self):
        (self.tmp / "bill.pdf").write_text("%PDF-1.4")
        (self.tmp / "a.odt").write_text("x")
        self.tools(lpstat='case "$*" in *-d*) echo "no system default destination";; esac', lp="exit 1")
        self.assertIn("no printer is set up", self.ask("files.print", path=str(self.tmp / "bill.pdf")).error)
        self.tools(lpstat=f'case "$*" in *-d*) echo "system default destination: Home";; *) cat {self.tmp}/jobs;; esac', lp=f'echo "$@" > {self.tmp}/args; echo "Home-7 me 1024 Mon" > {self.tmp}/jobs; echo "request id is Home-7 (1 file(s))"')
        self.assertNotIn(self.ask("files.print", path=str(self.tmp / "a.odt")).status, ("approval_required", "succeeded"))
        done = self.do("files.print", path=str(self.tmp / "bill.pdf"), copies=2)
        self.assertEqual((done.status, done.output["job"], (self.tmp / "args").read_text().strip()), ("succeeded", "Home-7", f"-d Home -n 2 -- {self.tmp}/bill.pdf"), done.error)

    def test_a_printer_that_does_not_print(self):
        (self.tmp / "bill.pdf").write_text("x")
        me = getpass.getuser()
        for state, wanted in (("printer Home disabled since Mon\\n\\tOut of paper", "waits: the printer is paused: Out of paper."), ("printer Home disabled since Mon -\\n\\tPaused", "waits: the printer is paused."),
                              ("printer Home now printing Home-7.\\n\\tThe printer may not exist or is unavailable at this time.", "Is it switched on?")):
            with self.subTest(wanted):
                (self.tmp / "jobs").write_text(f"Home-7 {me} 1024 Mon\nHome-8 somebody 1024 Mon\n")
                self.tools(lpstat=f"""case "$*" in *-d*) echo "system default destination: Home";; *-p*) printf '{state}\\n';; *) cat {self.tmp}/jobs;; esac""", lp='echo "request id is Home-7 (1 file(s))"',
                           cancel=f'echo "$@" > {self.tmp}/gone; echo "Home-8 somebody 1024 Mon" > {self.tmp}/jobs')
                done = self.do("files.print", path=str(self.tmp / "bill.pdf"))
                self.assertIn(wanted, self.app.registry.get("files.print").answer_fn(None, {}, done.output))
                self.assertEqual(self.do("files.stop_printing").status, "succeeded")
                self.assertEqual((self.tmp / "gone").read_text().split(), ["Home-7"], "only the owner's own")
                self.assertIn("nothing of yours waits", self.ask("files.stop_printing").error)

    def test_a_pdf_with_a_warning_is_a_good_one(self):
        from sakura.tidy import _pdf_probe

        paper = self.tmp / "both.pdf"
        paper.write_text("%PDF-1.7")
        for code, good in ((0, True), (3, True), (2, False)):
            self.tools(pdfinfo='echo "Pages: 2"', qpdf=f"echo WARNING >&2; exit {code}")
            ctx = self.app.executor.context()
            ctx.env["PATH"] = os.environ["PATH"]
            self.assertEqual(_pdf_probe(paper, ctx)["valid"], good, code)

    @unittest.skipUnless(all(map(shutil.which, ("pdfunite", "qpdf"))), "poppler or qpdf is not installed")
    def test_a_failed_check_is_told_and_nothing_breaks(self):
        for name in ("a.pdf", "b.pdf"):
            (self.tmp / name).write_text("%PDF-1.4 and nothing else")
        first = self.ask("pdf.merge", inputs=[str(self.tmp / "a.pdf"), str(self.tmp / "b.pdf")], output=str(self.tmp / "c.pdf"))
        self.app.approvals.approve(first.approval_id, first.args_digest)
        with mock.patch("sakura.tidy._run_tool", side_effect=lambda argv, ctx: Path(argv[-1]).write_text("%PDF-1.4 broken")):
            done = self.app.executor.execute("pdf.merge", {"inputs": [str(self.tmp / "a.pdf"), str(self.tmp / "b.pdf")], "output": str(self.tmp / "c.pdf")}, actor="model", source="cli", approval_id=first.approval_id)
        self.assertEqual((done.status, (self.tmp / "c.pdf").exists()), ("verification_failed", False), done.error)

    def test_a_search_that_finds_nothing_names_files(self):
        (self.tmp / "Rental contract.pdf").write_text("%PDF-1.4")
        (self.tmp / "id_rsa").write_text("rent")
        for tool, args in (("memory.search", {"query": "rent"}), ("records.list", {"words": "monthly rent"})):
            done = self.app.executor.execute(tool, args, actor="model", source="cli")
            self.assertEqual((done.status, done.output.get("files_that_may_say_it")), ("succeeded", [str(self.tmp / "Rental contract.pdf")]), done.error)
        self.assertNotIn("next", self.app.executor.execute("memory.search", {"query": "zebra"}, actor="model", source="cli").output)

    def test_a_program_by_what_it_is_for(self):
        menu = self.tmp / "menu" / "applications"
        menu.mkdir(parents=True)
        for file, name, kind in (("org.x.kcalc", "KCalc", "Scientific Calculator"), ("fox", "Firefox", "Web Browser"), ("konq", "Konqueror", "Web Browser"), ("one", "Scan One", "Scanner"), ("two", "Scan Two", "Scanner"), ("w", "Writer", "")):
            (menu / f"{file}.desktop").write_text(f"[Desktop Entry]\nType=Application\nName={name}\nGenericName={kind}\nExec=true\n")
        tools = self.tmp / "tools"
        tools.mkdir()
        (tools / "xdg-mime").write_text("#!/bin/sh\n[ \"$3\" = x-scheme-handler/https ] && echo konq.desktop\n")
        (tools / "xdg-mime").chmod(0o755)
        ctx = SimpleNamespace(env={"HOME": str(self.tmp), "XDG_DATA_HOME": str(self.tmp / "menu"), "XDG_DATA_DIRS": str(self.tmp / "none"), "PATH": f"{tools}:/usr/bin:/bin"})
        only = mock.patch.object(opening, "_places", lambda env: [menu])  # not what is installed here
        only.start()
        self.addCleanup(only.stop)
        for said, name in (("calculator", "KCalc"), ("browser", "Konqueror"), ("writer", "Writer"), ("firefox", "Firefox")):
            self.assertEqual(opening._program(ctx, said)[1], name, said)
        with self.assertRaisesRegex(CapabilityError, "several programs fit 'scanner': Scan One, Scan Two"):
            opening._program(ctx, "scanner")
        with self.assertRaisesRegex(CapabilityError, "no program"):
            opening._program(ctx, "zebra")

    def test_a_plan_says_where_exactly(self):
        (self.tmp / "Documents").mkdir()
        (self.tmp / "a.txt").write_text("a")
        asked = self.ask("plan.run", steps=["files.folder path=~/Documents/trips", "files.move path=~/a.txt folder=~/Documents/trips"])
        self.assertEqual(asked.status, "approval_required", asked.error)
        self.assertIn(f"folder {self.tmp}/Documents/trips", self.app.approvals.get(asked.approval_id)["preview"]["steps"][1]["effect"])

    def test_names_are_found_in_a_large_home(self):
        from sakura.instant_caps import named

        for name in ("Documents/Rental contract.pdf", "code/rental/rent.py", "Documents/.rent.txt", "Documents/rent.jpg", "code/rent.md"):
            (self.tmp / name).parent.mkdir(parents=True, exist_ok=True)
            (self.tmp / name).write_text("x")
        self.assertEqual(named(["rent"], 1), [f"{self.tmp}/Documents/Rental contract.pdf"], "papers come before projects")
        self.assertEqual(named(["rent"]), [f"{self.tmp}/code/rent.md", f"{self.tmp}/Documents/Rental contract.pdf"])
        self.assertEqual(named(["zebra"]), [])

    def test_the_shell_is_not_for_moving_papers(self):
        papers = self.tmp / "Documents"
        papers.mkdir()
        (papers / "health insurance.txt").write_text("a")
        for command, wanted in ((f'mkdir -p {papers}/Trips && mv "{papers}/health insurance.txt" {papers}/Trips/ && ls -l {papers}/Trips', "files.move"), ('mv "Documents/health insurance.txt" .', "files.move"),
                                ('mv "Documents/health insurance.txt" Documents/insurance.txt', "files.rename"), ("mkdir Documents/taxes", "files.folder")):
            refused = self.ask("shell.run", command=command, cwd=str(self.tmp))
            self.assertEqual((refused.status, wanted in (refused.error or "")), ("denied", True), command)
        self.assertEqual(len(re.findall(r"files\.\w+ ", self.ask("shell.run", command=f'mkdir {papers}/Trips; mv "{papers}/health insurance.txt" {papers}/Trips').error)), 1, "one tool does both")
        for command in ("rm -r Documents", "mv Documents/*.txt /tmp", "ls Documents", "mv a.txt b.txt && make", "mkdir -p a/b/c", "echo hi > Documents/a.txt", 'mv "Documents/health insurance.txt" /etc/x', "mkdir $HOME/x", "mv 'half", "(mkdir x)", "mkdir x & rm y"):
            self.assertEqual(self.ask("shell.run", command=command, cwd=str(self.tmp)).status, "approval_required", command)
        mine = self.app.executor.execute("shell.run", {"command": "mkdir Documents/mine", "cwd": str(self.tmp)}, actor="user", source="cli")
        self.assertNotEqual(mine.status, "denied", "the owner may use the shell for anything")
        (self.tmp / ".git").mkdir()
        self.assertEqual(self.ask("shell.run", command="mkdir Documents/taxes", cwd=str(self.tmp)).status, "approval_required", "in a project")

    def test_what_is_in_a_file_by_its_name(self):
        (self.tmp / "health insurance.txt").write_text("Policy 4471\nHelpline 01-4412345\n")
        (self.tmp / "other.txt").write_text("Helpline 9\n")
        found = self.app.executor.execute("lookup.find", {"query": "helpline of my insurance"}, actor="user", source="cli").output["results"]
        self.assertEqual([each["text"] for each in found], ["Helpline 01-4412345"])

    def test_a_folder_goes_there_and_back(self):
        papers = self.tmp / "Documents"
        papers.mkdir()
        self.assertEqual(self.do("files.folder", path=str(papers / "trips")).status, "succeeded")
        self.assertNotIn(self.ask("files.folder", path=str(papers / "trips")).status, ("approval_required", "succeeded"))
        self.assertEqual(self.do("files.rename", path=str(papers / "trips"), name="journeys").status, "succeeded")
        back = self.do("undo.last")
        self.assertEqual((back.status, (papers / "trips").is_dir()), ("succeeded", True), back.error)

    def test_documents_only(self):
        for name in ("a.txt", "b.sh", "c.desktop", "d.html", "e"):
            (self.tmp / name).write_text("x")
        (self.tmp / "e").chmod(0o755)
        for name in ("b.sh", "c.desktop", "d.html", "e", "none.txt"):
            self.assertNotIn(self.ask("files.open", path=str(self.tmp / name)).status, ("approval_required", "succeeded"), name)
        with mock.patch("sakura.opening._start") as start:
            self.assertEqual(self.do("files.open", path=str(self.tmp / "a.txt")).status, "succeeded")
        self.assertEqual(start.call_args[0][1], ["open", str(self.tmp / "a.txt")])

    def test_what_waits_is_said(self):
        self.app.captures.add("expense: 450 lunch")
        done = self.ask("spending.summary")
        self.assertEqual((done.status, done.output["count"], done.output["not_counted_yet_in_capture_inbox"]), ("succeeded", 0, 1))

    def test_which_feed(self):
        for text, feed in (("what's the weather tomorrow?", "weather"), ("weather in Paris", None), ("weather on Friday in Kathmandu", "weather"), ("is the air quality ok", "air"), ("dollar rate today", "rates"), ("whether I should go", None)):
            self.assertEqual(feed_for(text), feed, text)
        said = self.app.planner.ask("what's the weather tomorrow?").answer
        self.assertIn("sakura feeds on weather", said)
        self.assertNotIn("Search words", said)
        switch(self.app.db, "weather", True)
        self.assertNotIn("feed is off", str(self.app.planner.ask("what's the weather tomorrow?").answer))
