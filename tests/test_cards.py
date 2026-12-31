"""Every tool that asks before it changes something: the question for a yes has to come out on every kind of card, spoken too. Nothing is approved here."""

import json
import os
import re
import shutil
import subprocess
import zipfile
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from library_case import LibraryCase
from sakura import music, talk
from sakura.capabilities import CapabilityError
from sakura.gateway import Gateway
from sakura.hotkey import HotkeySession, approval_text
from sakura.records import KINDS

DAY = (date.today() + timedelta(days=9)).isoformat()
# Values that somebody could really give. `~` is the made-up home, `UID` the event below. A new tool that changes something needs a line here.
ASKED = {
    "calendar.add_event": {"summary": "Lunch with Mira", "start": f"{DAY}T13:00", "end": f"{DAY}T14:00"},
    "calendar.cancel": {"what": "Dentist"},
    "calendar.delete_event": {"uid": "UID"},
    "calendar.edit_event": {"uid": "UID", "summary": "Dentist, second visit", "location": "Patan"},
    "calendar.import": {"path": "~/Downloads/trip.ics"},
    "calendar.move": {"what": "Dentist", "time": "11:00"},
    "contacts.remove": {"who": "Asha Rai"},
    "contacts.edit": {"who": "Asha Rai", "field": "email", "value": "asha@example.com"},
    "contacts.import": {"path": "~/Downloads/people.vcf"},
    "drafts.delete": {"id": 1},
    "drafts.open": {"id": 1},
    "drafts.change": {"body": "Are you free on Friday?"},
    "drafts.write": {"to": "asha@example.com", "subject": "Lunch", "body": "Are you free?\nI am."},
    "files.open": {"path": "~/Documents/a.txt"},
    "files.pack": {"path": "~/Documents"},
    "time.every": {"wants": ["weather", "my tasks"], "at": "08:00", "days": "weekday"},
    "time.not_every": {"what": "tasks"},
    "voice.set": {"setting": "speed", "value": "slow"},
    "focus.start": {"what": "The report", "minutes": 25},
    "focus.stop": {},
    "sound.output": {"name": "speakers"},
    "files.copy": {"path": "~/Documents/a.txt", "folder": "~/Downloads"},
    "files.to_pdf": {"path": "~/Documents/a.txt"},
    "review.answered": {"knew": ["Capital of Bhutan?"]},
    "records.stock_in": {"what": ["12 ESP32 boards", "40 10k resistors"], "place": "blue drawer"},
    "records.stock_out": {"what": ["3 M3 screws"]},
    "pictures.make": {"words": "a tea house on a green hill, watercolour"},
    "files.print": {"path": "~/Documents/a.txt"},
    "files.stop_printing": {},
    "files.move": {"path": "~/Documents/a.txt", "folder": "~/Documents/old"},
    "files.write": {"path": "~/Documents/list.txt", "text": "milk"},
    "files.edit": {"path": "~/Documents/plan.md", "old": "milk", "new": "tea"},
    "files.folder": {"path": "~/Documents/trips"},
    "files.rename_all": {"folder": "~/Documents", "name": "DAY NUMBER"},
    "media.cut": {"path": "~/Downloads/song.wav", "start": "3"},
    "files.rename": {"path": "~/Documents/a.txt", "name": "b.txt"},
    "files.unpack": {"path": "~/Downloads/old.zip"},
    "focus.loud": {},
    "focus.quiet": {"minutes": 90},
    "goals.add": {"title": "Read more"},
    "media.album": {"title": "Pokhara"},
    "media.smaller": {"title": "Pokhara small"},
    "media.convert": {"input": "~/Downloads/song.wav", "format": "mp3"},
    "media.shelve": {"source": "Downloads"},
    "memory.change": {"what": "key", "text": "the key is with Asha"},
    "memory.forget": {"what": "key"},
    "memory.save": {"content": "the car is in the yard"},
    "time.not_later": {},
    "time.stopwatch": {"do": "start"},
    "time.later": {"what": "pause", "when": "in 2 hours"},
    "money.correct": {"what": "tea", "amount": "120"},
    "money.forget": {"what": "tea"},
    "money.import": {"path": "~/Downloads/bank.csv", "currency": "NPR"},
    "waiting.add": {"who": "the landlord", "what": "the heating"},
    "waiting.answered": {"what": "landlord"},
    "wellbeing.add": {"mood": 3, "sleep_hours": "6.5"},
    "money.spent": {"amount": "350", "what": "taxi"},
    "nepal.abroad": {"city": "Lisbon"},
    "nepal.feed": {"name": "weather", "on": True},
    "pdf.merge": {"inputs": ["~/Documents/one.pdf", "~/Documents/two.pdf"], "output": "~/Documents/both.pdf"},
    "pdf.split": {"input": "~/Documents/one.pdf"},
    "player.control": {"action": "next"},
    "player.playlist": {"name": "Rainy evening", "songs": ["Yellow"]},
    "player.play": {"what": "Yellow"},
    "programs.container_restart": {"name": "shop-db"},
    "power.off": {},
    "power.set_profile": {"profile": "performance"},
    "power.sleep": {},
    "power.stay": {},
    "programs.open": {"program": "Test Notes"},
    "radio.device": {"device": "buds", "connect": True},
    "radio.switch": {"kind": "wifi", "on": False},
    "records.add": {"kind": "packing", "title": "Trip", "fields": '{"steps": ["socks", "charger"]}'},
    "records.close": {"what": "Internet"},
    "records.edit": {"what": "Internet", "fields": '{"amount": 1600}'},
    "records.log": {"what": "Internet", "value": "1500"},
    "records.unlog": {"what": "Run"},
    "reminder.cancel": {"what": "call Hari"},
    "reminder.move": {"what": "call Hari", "when": "in 3 hours"},
    "reminder.set": {"message": "tea", "when": "in 2 hours"},
    "renewals.add": {"item": "passport", "expires_on": "2031-05-01", "kind": "passport"},
    "repos.tidy": {"repo": "Atlas"},
    "repos.branch": {"repo": "Atlas", "name": "white tea"},
    "repos.commit": {"repo": "Atlas", "message": "Fix the total"},
    "repos.uncommit": {"repo": "Atlas"},
    "repos.follow": {"repo": "~/second"},
    "screen.copy": {"text": "some words"},
    "screen.lock": {},
    "screen.set_brightness": {"percent": 40},
    "screen.set_size": {"size": "bigger"},
    "screen.set_theme": {"look": "dark"},
    "screen.shot": {},
    "camera.photo": {},
    "service.restart": {"service": "nginx"},
    "shell.run": {"command": "ls -la"},
    "sound.mute": {"muted": True},
    "sound.set_volume": {"percent": 40},
    "sound.step": {"direction": "up"},
    "tidy.clean": {"path": "~/Downloads"},
    "tidy.clear": {"what": "pip"},
    "tidy.convert": {"root": "~/Downloads", "format": "mp3"},
    "tidy.duplicates": {},
    "tidy.sort": {"path": "~/Downloads"},
    "todo.board_add": {"what": "eggs", "name": "Shopping"},
    "todo.board_done": {"what": "milk", "name": "Shopping"},
    "trash.put": {"path": "~/Documents/a.txt"},
    "undo.last": {},
    "windows.arrange": {"action": "show", "program": "firefox"},
    "windows.close": {"program": "firefox"},
}

PLAYER = "org.mpris.MediaPlayer2.vlc"
FIELD = {"number": 1500, "date": DAY, "list": ["one", "two"], "bool": True}
NAMED = {"currency": "NPR", "direction": "to me", "better": "lower"}


def one_page() -> bytes:
    """The smallest PDF that is a real one."""
    out, places = b"%PDF-1.4\n", []
    for number, body in enumerate((b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>", b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 99 99]/Resources<<>>>>"), 1):
        places.append(len(out))
        out += b"%d 0 obj%sendobj\n" % (number, body)
    table = b"".join(b"%010d 00000 n \n" % each for each in places)
    return out + b"xref\n0 4\n0000000000 65535 f \n" + table + b"trailer<</Size 4/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % len(out)


def never(*_args, **_more):
    raise CapabilityError("this ran without a yes")


class CardTests(LibraryCase):
    def setUp(self):
        super().setUp()
        (self.home / "bin").mkdir()
        menu = self.home / "share" / "applications"
        menu.mkdir(parents=True)
        (menu / "notes.desktop").write_text("[Desktop Entry]\nType=Application\nName=Test Notes\nExec=true\n")
        here = {"XDG_DATA_HOME": str(self.home / "share"), "XDG_DATA_DIRS": "/none", "DISPLAY": ":99", "WAYLAND_DISPLAY": "", "XDG_RUNTIME_DIR": "/none", "DBUS_SESSION_BUS_ADDRESS": "unix:path=/none", "XDG_CURRENT_DESKTOP": "KDE",
                "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@example.com", "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@example.com"}
        patch = mock.patch.dict(os.environ, here)
        patch.start()
        self.addCleanup(patch.stop)
        self.programs.update(wpctl=lambda *asked: "Audio\n ├─ Sinks:\n │  *   40. Living Room HDMI [vol: 0.40]\n │      41. Analog speakers [vol: 0.40]\n │  \n ├─ Sources:\n" if "status" in str(asked) else "Volume: 0.40", busctl=self.busctl, nmcli=lambda *_: "enabled", qdbus6=self.qdbus6, journalctl=lambda *_: "\n".join(self.log),
                             bluetoothctl=lambda *said: "Powered: yes" if said[0] == "show" else "Device AA:BB:CC:DD:EE:FF Test Buds" if said[-1] == "Paired" else "")
        self.programs.update(powerprofilesctl=lambda *said: "balanced" if said[0] == "get" else "  performance:\n* balanced:\n  power-saver:", spectacle=lambda *_: "", ffmpeg=lambda *_: "", mkdir=lambda *_: "", gio=lambda *_: "", **{"kscreen-doctor": lambda *_: '{"outputs": [{"name": "eDP-1", "enabled": true, "connected": true, "scale": 1.25, "priority": 1}]}', "plasma-apply-colorscheme": lambda *_: " * BreezeLight (current color scheme)"})
        self.log = []
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.home)  # a model may only name files in the folder that Sakura was opened in

    def busctl(self, *said):
        if "list" in said:
            return json.dumps([{"name": PLAYER}])
        about = {"xesam:title": {"data": "Resham"}, "xesam:artist": {"data": ["Somebody"]}, "mpris:trackid": {"data": "/1"}}
        return json.dumps({"data": about if said[-1] == "Metadata" else "Playing"})

    def qdbus6(self, service, path="", member="", *said):
        if "ScreenBrightness" in service:
            return {"Label": "Built-in", "IsInternal": "true", "MaxBrightness": "100", "Brightness": "70"}.get(member.rsplit(".", 1)[-1], "/org/kde/ScreenBrightness/display0")
        if member.endswith(".loadScript"):
            with open(said[0], encoding="utf-8") as script:
                mark = json.loads(re.search(r"const MARK = (.+);", script.read())[1])
            self.log.append(f"js: {mark}" + json.dumps([{"program": "firefox", "id": "{2}", "front": True, "minimized": False, "maximized": False}]))
        return "0"

    def fill(self):
        """What the owner already has."""
        load, papers, repo = self.home / "Downloads", self.home / "Documents", self.home / "atlas"
        for folder in (load, papers, repo, self.home / "Pictures", self.home / ".cache/pip/http"):
            folder.mkdir(parents=True, exist_ok=True)
        (self.home / ".cache/pip/http/wheel").write_text("x")
        for name in ("a.txt", "one.pdf", "two.pdf"):
            (papers / name).write_bytes(one_page())
        (papers / "plan.md").write_text("bread\nmilk\n")
        (self.home / "Pictures/lake.jpg").write_bytes(b"\xff\xd8\xff\xd9")
        for name in ("song.wav", "photo.jpg"):
            (load / name).write_bytes(b"x")
            os.utime(load / name, (1_700_000_000,) * 2)
        with zipfile.ZipFile(load / "old.zip", "w") as archive:
            archive.writestr("old/a.txt", "a")
        (load / "people.vcf").write_text("BEGIN:VCARD\nVERSION:3.0\nFN:Hari Thapa\nTEL:+9779800000001\nEND:VCARD\n")
        (load / "trip.ics").write_text(f"BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nUID:t1\nDTSTART:{DAY.replace('-', '')}T100000Z\nDTEND:{DAY.replace('-', '')}T110000Z\nSUMMARY:Trip\nEND:VEVENT\nEND:VCALENDAR\n")
        (load / "bank.csv").write_text("Date,Description,Debit\n2026-12-01,Grocery,450\n2026-12-02,Taxi,300\n")
        subprocess.run(["git", "init", "-q", str(self.home / "second")], check=True)
        for argv in (["init", "-qb", "main"], ["commit", "-q", "--allow-empty", "-m", "zero"], ["commit", "-q", "--allow-empty", "-m", "one"], ["branch", "done"]):
            subprocess.run(["git", *argv], cwd=repo, check=True)
        app = self.app
        for name, value in (("user.name", "Me"), ("user.email", "me@example.org")):
            subprocess.run(["git", "config", name, value], cwd=repo, check=True)
        (repo / "changed.txt").write_text("new\n")
        app.records.add("repo", "Atlas", fields={"path": str(repo)})
        app.records.add("bill", "Internet", fields={"amount": 1500}, due="+3d")
        app.records.add("fact", "Capital of Bhutan?", fields={"answer": "Thimphu", "deck": "geography"})
        app.records.add("habit", "Run")
        app.records.log(app.records.add("part", "M3 screws")["id"], value=20)
        app.executor.execute("time.every", {"wants": ["tasks"], "at": "08:00", "days": "day"}, actor="user", source="deterministic")
        app.records.log("Run")
        app.contacts.add("Asha Rai", emails=["old@example.com"])
        app.drafts.add(body="Hello", to=["asha@example.com"], subject="Hello")
        app.memory.add("user", "the key is under the mat")
        app.waiting.add("the landlord", "the rent", sent_at="2026-12-01")
        self.uid = app.calendar.add_event("Dentist", f"{DAY}T10:00:00", f"{DAY}T11:00:00")["uid"]

        for tool, args in (("reminder.set", {"message": "call Hari", "when": "in 2 hours"}), ("time.later", {"what": "lock", "when": "in 2 hours"}), ("money.spent", {"amount": "90", "what": "tea"}), ("todo.board_add", {"what": "milk", "name": "Shopping"})):
            self.assertEqual(app.executor.execute(tool, args, actor="user", source="deterministic").status, "succeeded", tool)

    def nothing_runs(self):
        printer = mock.patch("sakura.opening._printer", return_value="Home")
        printer.start()
        self.addCleanup(printer.stop)
        songs = mock.patch("sakura.music.find", return_value=[music.Song(Path("/home/me/Music/Yellow.mp3"), "Yellow", "Coldplay")])
        songs.start()
        self.addCleanup(songs.stop)
        box = mock.patch("sakura.containers.find", return_value=("1" * 64, "shop-db"))
        box.start()
        self.addCleanup(box.stop)
        jobs = mock.patch("sakura.opening._to_stop", return_value=["Home-7"])
        jobs.start()
        self.addCleanup(jobs.stop)
        for name, cap in list(self.app.registry._capabilities.items()):
            if not set(cap.risk) <= {"read"}:
                self.app.registry._capabilities[name] = replace(cap, run_fn=never)

    def cards(self, tool, args):
        waiting = self.app.executor.execute(tool, args, actor="model", source="model")
        self.assertEqual(waiting.status, "approval_required", f"{tool}: {waiting.error}")
        payload = HotkeySession(self.app).approval_payload(self.app.approvals.get(waiting.approval_id))
        gateway = Gateway(self.app, input_fn=lambda _: "", output_fn=lambda *_: None, interactive=False)
        for card in (gateway._card(payload), gateway._request_lines(payload), approval_text(payload)):
            self.assertTrue(card)
        said = talk.approval_words(payload, talk.by_voice(self.app, payload)[1])
        self.assertGreater(len(said), 8)
        self.assertNotRegex(said, r"[{}\[\]]|\bNone\b|\bTrue\b", f"{tool} is not in words")
        if os.environ.get("SHOW_CARDS"):
            print(f"{tool:22} {said}")
        return said

    def test_every_tool_can_be_asked_about(self):
        self.fill()
        self.nothing_runs()
        mine = {cap.id for cap in self.app.registry.list() if not set(cap.risk) <= {"read"} and not cap.owner_only}  # those never ask
        self.assertEqual(mine - set(ASKED), set(), "a new tool needs a line in ASKED")
        for tool, args in ASKED.items():
            if tool in ("media.album", "media.smaller") and not shutil.which("ffmpeg") or tool.startswith("pdf.") and not shutil.which("pdfunite") or tool == "files.to_pdf" and not (shutil.which("soffice") and shutil.which("bwrap")):
                continue
            with self.subTest(tool), mock.patch("sakura.paint.missing", return_value=""), mock.patch("sakura.batches._length", return_value=60.0):
                self.cards(tool, json.loads(json.dumps(args).replace("~", str(self.home)).replace("UID", self.uid)))

    def test_files_are_named_in_their_order(self):
        said = talk.approval_words({"capability_id": "pdf.merge", "preview": {"effect": "merge 2 PDFs"}, "args": {"inputs": [f"{self.home}/Documents/b.pdf", f"{self.home}/a.pdf"]}})
        self.assertEqual(said, "merge 2 PDFs. inputs: b.pdf in Documents, then a.pdf in your home folder.")

    def test_every_kind_of_record_can_be_asked_about(self):
        self.nothing_runs()
        for kind in KINDS.values():
            with self.subTest(kind.id):
                fields = {each.name: NAMED.get(each.name) or FIELD.get(each.type, "something") for each in kind.fields}
                self.assertIn("Test", self.cards("records.add", {"kind": kind.id, "title": "Test", "fields": json.dumps(fields), **({"due": "2031-01-15"} if kind.needs_date and not kind.first_after else {})}))
