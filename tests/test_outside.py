import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from support import make_app

from sakura import advice, leave, nepali, phonebox
from sakura.captures import parse_capture
from sakura.devices import DeviceError
from sakura.feeds import _get
from sakura.jobs import JobError
from sakura.mail import MailError
from sakura.records import parse_day
from sakura.webpage import WebError, post

TODAY = date(2026, 12, 27)
NOW = datetime(2026, 12, 27, 2, 0, tzinfo=timezone.utc)
NPM = "https://registry.npmjs.org/"


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        patch = mock.patch.dict("os.environ", {"HOME": str(self.home), "XDG_DATA_HOME": str(self.tmp / "data")})
        patch.start()
        self.addCleanup(patch.stop)
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)
        self.told = []
        self.app.jobs.announce = lambda title, body, **more: self.told.append((title, body))


class NepaliTests(unittest.TestCase):
    def test_days(self):
        said = {"भोलि": "2026-12-28", "हिजो": "2026-12-26", "शुक्रबार": "2027-01-01", "पुस २० गते": "2027-01-04", "२०८३-०९-१६": "2026-12-31", "10 Poush": "2027-12-25", "2083-09-16 bs": "2026-12-31"}
        self.assertEqual({each: parse_day(each, TODAY).isoformat() for each in said}, said)

    def test_a_line_for_the_inbox(self):
        def read(text):
            found = parse_capture(text, now=NOW, base_date=TODAY)
            return found["destination"], found["fields"]
        with mock.patch("sakura.jobs.datetime", wraps=datetime):
            where, fields = read("भोलि बेलुका ७:३० बजे औषधि खान सम्झाऊ")
        self.assertEqual((where, fields["text"], fields["at_text"]), ("reminder", "औषधि खान", "2026-12-28 19:30"))
        self.assertEqual(read("bholi bihana 9 baje medicine samjhau")[1]["at_text"], "2026-12-28 09:00")
        self.assertEqual(read("भेट: पर्सि ३ बजे डाक्टर")[1]["start"], "2026-12-29T15:00:00")
        self.assertEqual(read("todo: कर फारम २५ पुससम्म")[1]["due_date"], "2027-01-09")
        spent = read("खर्च: हिजो तरकारी १,२०० रुपैयाँ")
        self.assertEqual((spent[0], spent[1]["amount"], spent[1]["currency"], spent[1]["note"], spent[1]["spent_on"]), ("expense", "1200", "NPR", "तरकारी", "2026-12-26"))
        for same in ("todo: 5 push ups", "note: do 10 magh things", "कस्तो छ", "expense: 500 NPR momo", "call Ram at 9"):
            self.assertEqual(nepali.in_english(same, TODAY), same)

    def test_hours(self):
        for text, wanted in (("राति १० बजे", (22, 0)), ("राति १२ बजे", (0, 0)), ("राति २ बजे", (2, 0)), ("बिहान १२ बजे", (0, 0)), ("दिउँसो १२ बजे", (12, 0)), ("११ बजे", (11, 0)), ("४:१५ बजे", (16, 15)), ("२५ बजे", None)):
            self.assertEqual(nepali.take_clock(text.translate(nepali.BACK))[0], wanted, text)

    def test_recognition_only_when_installed(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict("os.environ", {"XDG_DATA_HOME": folder}):
            self.assertEqual((nepali.ocr_options(), nepali.hearing()), ([], None))
            place = Path(folder) / "sakura" / "tessdata"
            place.mkdir(parents=True)
            (place / "nep.traineddata").touch()
            self.assertEqual(nepali.ocr_options(), [], "without English the English papers would suffer")
            (place / "eng.traineddata").touch()
            self.assertEqual(nepali.ocr_options()[-1], "eng+nep")


    def test_nepali_is_heard_by_the_model_for_nepali(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict("os.environ", {"XDG_DATA_HOME": folder}), mock.patch("sakura.nepali.shutil.which", return_value="/usr/bin/ffmpeg"):
            place = Path(folder) / "sakura" / "whisper"
            place.mkdir(parents=True)
            (place / "whisper-cli").touch(mode=0o755)
            (place / nepali.GENERAL).touch()
            for spoken, language, own, wanted in (("ne", "", True, [nepali.GENERAL, nepali.FOR_NEPALI]), ("en", "", True, [nepali.GENERAL] * 2), ("ne", "", False, [nepali.GENERAL]),
                                                  ("ne", "ne", True, [nepali.FOR_NEPALI]), ("ne", "en", True, [nepali.GENERAL])):
                (place / nepali.FOR_NEPALI).touch() if own else (place / nepali.FOR_NEPALI).unlink(missing_ok=True)
                used = []

                def run(argv, **more):
                    if argv[0] == "ffmpeg":
                        Path(argv[-1]).touch()
                    else:
                        used.append(Path(argv[2]).name)
                    return SimpleNamespace(returncode=0, stdout="[BLANK_AUDIO] a word\n", stderr=f"auto-detected language: {spoken} (p = 0.9)" if "-dl" in argv else "", error=None)
                with mock.patch.object(nepali, "run_process", run):
                    self.assertEqual((nepali.hear(Path("/x.wav"), language), used), ("a word", wanted))


class AdviceTests(Base):
    def setUp(self):
        super().setUp()
        self.repo = self.home / "shop"
        self.repo.mkdir()
        self.sent = []

    def lock(self, **packages):
        rows = {f"node_modules/{name.replace('__', '/')}": each for name, each in packages.items()}
        (self.repo / "package-lock.json").write_text(json.dumps({"name": "secret-project", "lockfileVersion": 3, "packages": {"": {"name": "secret-project"}, **rows}}))

    def look(self):
        def send(url, body, kind, **more):
            asked = json.loads(body)["queries"]
            self.sent.append((url, asked))
            return 200, json.dumps({"results": [{"vulns": [{"id": "GHSA-1"}, {"id": "GHSA-2"}]} if each["package"]["name"] == "lodash" else {} for each in asked]}).encode()

        def get(url):
            fixed = "4.17.21" if url.endswith("GHSA-1") else "4.17.19"
            return SimpleNamespace(text=json.dumps({"summary": "Command injection\x1b[31m", "database_specific": {"severity": "HIGH"}, "affected": [
                {"package": {"name": "lodash"}, "ranges": [{"type": "SEMVER", "events": [{"introduced": "0"}, {"fixed": "3.0.0"}, {"fixed": fixed}]}]}]}))
        with mock.patch.object(advice, "find_repo", lambda ctx, what: (self.repo, None)):
            return advice.look(self.app.executor.context(), send=send, get=get)

    def test_other_lock_files(self):
        old = '# yarn lockfile v1\n\n"@babel/core@^7.0.0", "@babel/core@^7.1.0":\n  version "7.1.2"\n  resolved "https://registry.yarnpkg.com/@babel/core/-/core-7.1.2.tgz#abc"\n\nown@1.0.0:\n  version "1.0.0"\n  resolved "https://npm.my-company.example/own.tgz"\n'
        self.assertEqual(advice._yarn(old), ({("npm", "@babel/core", "7.1.2")}, 1))
        new = '__metadata:\n  version: 8\n\n"lodash@npm:^4.17.0":\n  version: 4.17.15\n  resolution: "lodash@npm:4.17.15"\n\n"shop@workspace:.":\n  version: 0.0.0-use.local\n  resolution: "shop@workspace:."\n'
        self.assertEqual(advice._yarn(new), ({("npm", "lodash", "4.17.15")}, 0))
        pnpm = ("lockfileVersion: '9.0'\n\nimporters:\n\n  .:\n    dependencies: {}\n\npackages:\n\n  '@babel/core@7.1.2':\n    resolution: {integrity: sha512-a}\n\n  lodash@4.17.15:\n    resolution: {integrity: sha512-b}\n\n"
                "  own@1.0.0:\n    resolution: {integrity: sha512-c, tarball: https://npm.my-company.example/own.tgz}\n\nsnapshots:\n\n  hidden@1.0.0: {}\n")
        self.assertEqual(advice._pnpm(pnpm), ({("npm", "@babel/core", "7.1.2"), ("npm", "lodash", "4.17.15")}, 1))
        self.assertEqual(advice._pnpm("lockfileVersion: 5.4\npackages:\n\n  /react-dom/18.2.0_react@18.2.0:\n    resolution: {integrity: sha512-a}\n")[0], {("npm", "react-dom", "18.2.0")})
        self.assertEqual(advice._pnpm("lockfileVersion: '6.0'\npackages:\n\n  /react-dom@18.2.0(react@18.2.0):\n    resolution: {integrity: sha512-a}\n")[0], {("npm", "react-dom", "18.2.0")})
        url = {"notification-url": "https://packagist.org/downloads/"}
        self.assertEqual(advice._composer(json.dumps({"packages": [{"name": "symfony/http-kernel", "version": "v5.4.0", **url}, {"name": "my/own", "version": "1.0.0"}], "packages-dev": [{"name": "a/b", "version": "dev-main", **url}]})),
                         ({("Packagist", "symfony/http-kernel", "5.4.0")}, 2))
        gems = "GIT\n  remote: https://github.com/me/own.git\n  specs:\n    own (1.0)\n      rack\n\nGEM\n  remote: https://rubygems.org/\n  specs:\n    nokogiri (1.13.0-x86_64-linux)\n      racc (~> 1.4)\n    rack (2.2.3)\n\nDEPENDENCIES\n  rack\n"
        self.assertEqual(advice._gems(gems), ({("RubyGems", "nokogiri", "1.13.0"), ("RubyGems", "rack", "2.2.3")}, 1))
        (self.repo / "pnpm-lock.yaml").write_text(pnpm)
        self.assertEqual(self.look()["asked"], 2)
        (self.repo / ".npmrc").write_text("@babel:registry=https://npm.my-company.example/\n")
        found = self.look()
        self.assertEqual((found["asked"], found["not_sent"], len(self.sent)), (0, 3, 1))

    def test_only_public_packages_are_named(self):
        self.lock(lodash={"version": "4.17.15", "resolved": NPM + "lodash/-/lodash-4.17.15.tgz"}, own={"version": "1.0.0", "resolved": "https://npm.my-company.example/own.tgz"},
                  linked={"link": True, "resolved": "packages/linked"}, git={"version": "2.0.0", "resolved": "git+ssh://git@github.com/me/git.git#abc"})
        (self.repo / "uv.lock").write_text('[[package]]\nname="flask"\nversion="3.0.0"\nsource={registry="https://pypi.org/simple"}\n[[package]]\nname="mine"\nversion="1"\nsource={editable="."}\n')
        (self.repo / "Cargo.lock").write_text('[[package]]\nname="serde"\nversion="1.0.1"\nsource="registry+https://github.com/rust-lang/crates.io-index"\n[[package]]\nname="inner"\nversion="0.1.0"\n')
        (self.repo / "requirements.txt").write_text("--index-url https://pypi.my-company.example\nhidden==1.0\n")
        (self.repo / "go.sum").touch()
        found = self.look()
        self.assertEqual({(each["package"]["name"], each["version"]) for each in self.sent[0][1]}, {("lodash", "4.17.15"), ("flask", "3.0.0"), ("serde", "1.0.1")})
        self.assertNotRegex(json.dumps(self.sent), "secret-project|own|mine|inner|hidden|shop")
        self.assertEqual((found["not_sent"], found["unread"]), (5, ["go.sum"]))
        rows = advice.by_package(found)
        self.assertEqual([(each["package"], each["to"], len(each["ids"])) for each in rows], [("lodash", "4.17.21", 2)])
        self.assertNotIn("\x1b", "".join(advice.lines(found)))
        self.assertEqual([each["title"] for each in advice.queue(self.app, found)], ["Upgrade lodash in shop to 4.17.21"])
        self.assertEqual(advice.queue(self.app, found), [], "not twice")

    def test_an_odd_answer_is_not_good_news(self):
        self.lock(lodash={"version": "4.17.15", "resolved": NPM + "lodash.tgz"})
        for status, raw in ((500, b""), (200, b"<html>"), (200, b'{"results": []}'), (200, b"{}")):
            with self.assertRaises(WebError), mock.patch.object(advice, "find_repo", lambda ctx, what: (self.repo, None)):
                advice.look(self.app.executor.context(), send=lambda *a, **k: (status, raw))

    def test_no_details_is_still_a_problem(self):
        self.lock(lodash={"version": "4.17.15", "resolved": NPM + "lodash.tgz"})
        def slow(url):
            raise WebError("no answer")
        with mock.patch.object(advice, "find_repo", lambda ctx, what: (self.repo, None)):
            found = advice.look(self.app.executor.context(), send=lambda *a, **k: (200, b'{"results": [{"vulns": [{"id": "GHSA-9"}]}]}'), get=slow)
        self.assertIn("- lodash 4.17.15: GHSA-9. 1 without a known fix", advice.lines(found))

    def test_once_a_week_and_only_what_is_new(self):
        self.app.records.add("repo", "shop", fields={"path": str(self.repo)}, today=TODAY)
        ids, asked = ["A"], []

        def look_at(ctx, title):
            asked.append(title)
            return {"problems": [{"id": each, "package": "lodash", "version": "1"} for each in ids]}
        advice.look_when_due(self.app, NOW, look_at)
        self.assertEqual(asked, [], "off at first")
        advice.switch(self.app.db, True)
        for day, now_ids in ((0, ["A"]), (1, ["A", "B"]), (8, ["A", "B"]), (16, ["A", "B"])):
            ids = now_ids
            advice.look_when_due(self.app, NOW + timedelta(days=day), look_at)
        self.assertEqual((len(asked), [body.partition(",")[0] for _title, body in self.told]), (3, ["shop: 1 new known problem", "shop: 1 new known problem"]))


class LeaveTests(Base):
    def mail(self, number, head, mailbox="inbox"):
        path = self.tmp / f"{number}.eml"
        path.write_text(f"From: Shop <{number}@shop.example>\nTo: me@example.org\nSubject: Sale\nMessage-ID: <{number}@shop.example>\nDate: Sat, 26 Dec 2026 10:00:00 +0000\n{head}\n\nBuy\n")
        self.app.mail.import_eml(path, mailbox=mailbox)
        return f"{number}@shop.example"

    def test_ways(self):
        one = self.mail("one", "List-Unsubscribe: <mailto:off@shop.example>,\n <https://shop.example/u?t=abc>\nList-Unsubscribe-Post: List-Unsubscribe=One-Click")
        sent = []
        way = leave.way_out(self.app, one)
        self.assertEqual((way["how"], way["address"]), ("post", "https://shop.example/u?t=abc"))
        self.assertNotIn("abc", leave.said(way))
        leave.leave(self.app, way, lambda *args: sent.append(args) or (200, b""))
        self.assertEqual(sent, [("https://shop.example/u?t=abc", b"List-Unsubscribe=One-Click", "application/x-www-form-urlencoded")])
        with self.assertRaises(WebError):
            leave.leave(self.app, way, lambda *args: (404, b""))
        by_mail = leave.way_out(self.app, self.mail("two", "List-Unsubscribe: <mailto:off@shop.example?subject=stop%20it>"))
        leave.leave(self.app, by_mail, lambda *args: self.fail("no request"))
        self.assertEqual([(each["to"], each["subject"], each["state"]) for each in self.app.drafts.list()], [(["off@shop.example"], "stop it", "draft")])
        self.assertEqual(leave.way_out(self.app, self.mail("three", "List-Unsubscribe: <https://shop.example/u>"))["how"], "page")

    def test_when_not(self):
        spam = self.mail("spam", "List-Unsubscribe: <https://bad.example/u>\nList-Unsubscribe-Post: List-Unsubscribe=One-Click", "spam")
        for sender in (spam, self.mail("none", "X-A: b"), self.mail("plain", "List-Unsubscribe: <http://shop.example/u>"), "who@example.org"):
            with self.assertRaises(MailError):
                leave.way_out(self.app, sender)

    def test_never_to_this_network(self):
        with self.assertRaises(WebError):
            post("http://shop.example/u", b"", "text/plain", lambda host, port: self.fail("not looked up"))
        for address in ("https://localhost/u", "https://127.0.0.1/u"):
            with self.assertRaises(WebError):
                post(address, b"", "text/plain")


class PhoneTests(Base):
    def setUp(self):
        super().setUp()
        self.place = phonebox.open_folder(self.app.db, str(self.home / "Phone"))

    def come(self, name, text="x"):
        (self.place / name).write_text(text, encoding="utf-8")

    def take(self):
        return phonebox.arrivals(self.app, datetime.now(timezone.utc).timestamp() + 60)

    def test_which_folder(self):
        (self.home / "Downloads").mkdir()
        (self.home / "Downloads" / "old.txt").touch()
        for bad in (self.home, self.tmp, self.home / ".ssh", self.home / "Downloads"):
            with self.assertRaises(DeviceError):
                phonebox.open_folder(self.app.db, str(bad))
        phonebox.open_folder(self.app.db, None)
        self.come("a.txt", "todo: x")
        self.assertEqual((self.take(), (self.place / "a.txt").exists()), ([], True))

    def test_text_goes_to_the_inbox_and_starts_nothing(self):
        self.come("note.txt", "todo: buy milk\n\ndone 99\nrm -rf /\napprove 1\nyes")
        self.assertRegex(self.take()[0]["said"], "^done 99: .*4 in the capture inbox$")
        self.assertEqual({each["source"] for each in self.app.captures.list()}, {"phone"})
        self.assertEqual((self.take(), (self.place / "taken" / "note.txt").exists()), ([], True))

    def test_what_is_left_alone(self):
        self.come("new.part")
        self.come("id_rsa", "x")
        self.come("film.xyz")
        (self.tmp / "outside.txt").write_text("todo: from elsewhere")
        (self.place / "link.txt").symlink_to(self.tmp / "outside.txt")
        self.assertEqual({(each["file"], each["ok"]) for each in self.take()}, {("id_rsa", False), ("film.xyz", False)})
        self.assertEqual((self.take(), len(self.told), self.app.captures.list()), ([], 1, []), "said once")
        self.come("half.txt", "todo: x")
        self.assertEqual(phonebox.arrivals(self.app), [], "it may still grow")

    def test_a_sound(self):
        self.come("memo.m4a")
        self.come("memo2.m4a")
        self.come("note.txt", "todo: x")
        with mock.patch.object(phonebox, "transcribe_audio", lambda config, path: {"text": "Call the bank tomorrow"}):
            self.assertEqual([each["file"] for each in self.take()], ["note.txt", "memo.m4a"])
        self.assertTrue((self.place / "memo2.m4a").exists(), "one at a time")

    def test_a_photo_that_cannot_be_read_stays(self):
        self.come("photo.jpg")
        with mock.patch("sakura.pictures.text_of", lambda path: ""):
            self.assertFalse(self.take()[0]["ok"])
        self.assertTrue((self.place / "photo.jpg").exists())
        self.come("photo2.jpg")
        with mock.patch("sakura.pictures.text_of", lambda path: "Certificate of attendance"):
            self.assertTrue(self.take()[0]["ok"])
        self.assertEqual(self.app.records.list("scan")[0]["fields"]["file"], str(self.place / "taken" / "photo2.jpg"))

    def test_orders(self):
        task = self.app.records.add("task", "Paint", today=TODAY)
        self.assertEqual(phonebox.order(self.app, f"done {task['id']}"), "Done: Paint")
        for none in ("do it", "yes", "approve", "done everything", "done 1 2h", "snooze"):
            if none != "snooze":
                self.assertIsNone(phonebox.order(self.app, none), none)
        job = self.app.jobs.submit_reminder("Medicine", due_at="+1s")
        with self.assertRaises(JobError):
            phonebox.order(self.app, "done")
        self.app.db.conn.execute("UPDATE jobs SET state = 'succeeded', finished_at = ? WHERE id = ?", (NOW.isoformat(), job["id"]))
        self.assertEqual(phonebox.order(self.app, "snooze 2h"), "Again in 2h: Medicine")
        self.assertEqual([each["payload"]["message"] for each in self.app.jobs.list("scheduled")], ["Medicine"])
        phonebox.order(self.app, "done")
        self.assertEqual(self.app.jobs.list("scheduled"), [], "done after later: it does not come again")
        self.app.db.conn.execute("UPDATE jobs SET state = 'cancelled', finished_at = '2099-01-01T00:00:00+00:00' WHERE id != ?", (job["id"],))
        self.app.jobs.submit_reminder("Never came", due_at="+1h")
        self.app.jobs.cancel(self.app.jobs.list("scheduled")[0]["id"])
        self.assertEqual(phonebox.order(self.app, "done"), "Done: Medicine")

    def test_a_list_that_comes_back(self):
        phonebox.board(self.app, "Shopping", add=["milk", "rice", "soap"])
        self.come("Shopping (1).txt", "[x] Milk\n[ ] rice\n- eggs\n[ ] done 1\n")
        self.assertEqual(self.take()[0]["said"], "Shopping: new eggs, done 1, done milk")
        now = phonebox.board(self.app, "shopping")
        self.assertEqual((now["open"], now["done"]), (["rice", "soap", "eggs", "done 1"], ["milk"]))
        self.assertEqual(phonebox.board(self.app, "Shopping", done="ric", clear=True)["open"], ["soap", "eggs", "done 1"])
        self.assertEqual(phonebox.board(self.app, "Shopping", add=["milk"])["open"][-1], "milk")
        for bad in ("../x", "Nothing", ""):
            with self.assertRaises(DeviceError):
                phonebox.board(self.app, bad)
        self.assertIsNone(_get(self.app.db, "phone.inbox.left", None))


if __name__ == "__main__":
    unittest.main()
