import json
from pathlib import Path

from library_case import LibraryCase


class ScreenBrightnessTests(LibraryCase):
    def setUp(self):
        super().setUp()
        self.computer.update(brightness=10000, max_brightness=10000, label="Built-in Screen", internal=True)
        self.file("/sys/class/backlight/amdgpu_bl1/brightness", "65535\n")
        self.file("/sys/class/backlight/amdgpu_bl1/max_brightness", "65535\n")
        self.programs["qdbus6"] = self.qdbus6

    def qdbus6(self, service, *args):
        if service != "org.kde.ScreenBrightness":
            return (1, f"no such service: {service}")
        if not args:
            return "/\n/org/kde/ScreenBrightness\n/org/kde/ScreenBrightness/display0\n"
        path, member, *values = args
        if path != "/org/kde/ScreenBrightness/display0":
            return (1, f"no such object: {path}")
        if member.endswith(".Label"):
            return self.computer["label"] + "\n"
        if member.endswith(".IsInternal"):
            return ("true" if self.computer["internal"] else "false") + "\n"
        if member.endswith(".MaxBrightness"):
            return str(self.computer["max_brightness"]) + "\n"
        if member.endswith(".Brightness"):
            return str(self.computer["brightness"]) + "\n"
        if member.endswith(".SetBrightness"):
            self.computer["brightness"] = int(values[0])
            maximum = int(self.computer["max_brightness"])
            backlight = round(self.computer["brightness"] * 65535 / maximum)
            (self.root / "sys/class/backlight/amdgpu_bl1/brightness").write_text(str(backlight) + "\n")
            return ""
        return (1, f"unknown member: {member}")

    def test_it_shows_the_screen_brightness(self):
        self.assertEqual(self.looks("screen.brightness"), {"displays": [
            {"name": "display0", "label": "Built-in Screen", "internal": True, "raw": 10000, "max": 10000, "percent": 100},
        ]})

    def test_it_sets_the_brightness_and_undoes_by_setting_it_back(self):
        self.assertEqual(
            self.preview("screen.set_brightness", percent=50),
            "set the screen brightness to 50%. Built-in Screen is at 100% now",
        )
        self.assertEqual(self.changes("screen.set_brightness", percent=50), {"label": "Built-in Screen", "percent": 50})
        self.changes("screen.set_brightness", percent=100)

    def test_it_never_goes_below_five_percent(self):
        self.assertIn("percent", self.fails("screen.set_brightness", percent=2))
        self.assertEqual(self.computer["brightness"], 10000)

    def test_without_a_built_in_screen_it_says_so(self):
        self.computer["internal"] = False
        self.assertEqual(self.fails("screen.set_brightness", percent=50), "KDE reports no built-in screen brightness control")

    def test_without_the_program_it_says_what_to_install(self):
        del self.programs["qdbus6"]
        self.assertEqual(
            self.fails("screen.brightness"),
            "qdbus6 is not installed. To add it: sudo apt install qdbus-qt6",
        )


class ThemeTests(LibraryCase):
    def setUp(self):
        super().setUp()
        self.computer.update(scheme="BreezeLight")
        self.programs.update({"plasma-apply-colorscheme": self.kde})

    def kde(self, *args):
        if args == ("--list-schemes",):
            return "You have the following color schemes on your system:\n" + "".join(f" * {name}{' (current color scheme)' if name == self.computer['scheme'] else ''}\n" for name in ("BreezeDark", "BreezeLight", "MyDark"))
        self.computer["scheme"] = args[0]
        return ""

    def test_dark_and_light(self):
        self.assertIn("BreezeLight now", self.preview("screen.set_theme", look="dark"))
        self.assertEqual(self.changes("screen.set_theme", look="dark"), {"look": "dark", "before": "BreezeLight"})
        self.assertEqual(self.computer["scheme"], "BreezeDark")
        self.computer["scheme"] = "MyDark"  # the owner's own dark colours stay
        self.assertEqual(self._approved("screen.set_theme", {"look": "dark"}).status, "succeeded")
        self.assertEqual(self.computer["scheme"], "MyDark")


class SizeTests(LibraryCase):
    def setUp(self):
        super().setUp()
        self.computer["scale"] = 1.25
        self.programs["kscreen-doctor"] = self.kscreen

    def kscreen(self, said):
        if said == "-j":
            return json.dumps({"outputs": [{"name": "HDMI-A-1", "enabled": True, "connected": True, "scale": 1, "priority": 2}, {"name": "eDP-1", "enabled": True, "connected": True, "scale": self.computer["scale"], "priority": 1}]})
        self.assertRegex(said, r"^output\.eDP-1\.scale\.")
        self.computer["scale"] = float(said.partition("scale.")[2])
        return ""

    def test_bigger_and_smaller_and_a_percentage(self):
        self.assertEqual(self.preview("screen.set_size", size="bigger"), "show everything on the screen at 150%. It is at 125% now")
        self.assertEqual(self.changes("screen.set_size", size="bigger"), {"before": 125, "percent": 150})
        self.changes("screen.set_size", size="smaller")
        self.changes("screen.set_size", size="200")
        self.assertEqual(self.computer["scale"], 2)

    def test_it_has_an_end(self):
        self.computer["scale"] = 3
        self.assertEqual(self._approved("screen.set_size", {"size": "bigger"}).output, {"before": 300, "percent": 300})
        for size in ("400", "10", "huge"):
            self.fails("screen.set_size", size=size)


class LockTests(LibraryCase):
    def setUp(self):
        super().setUp()
        self.computer["locked"] = False
        self.programs["busctl"] = self.busctl

    def busctl(self, *said):
        if said[-1] == "GetActive":
            return f"b {'true' if self.computer['locked'] else 'false'}\n"
        self.computer["locked"] = True
        return ""

    def test_it_locks(self):
        self.assertIn("Programs go on running", self.preview("screen.lock"))
        self.assertEqual(self.changes("screen.lock"), {"locked": True})


class ShotTests(LibraryCase):
    def setUp(self):
        super().setUp()
        self.programs.update(spectacle=self.spectacle, mkdir=lambda _p, folder: Path(folder).mkdir(parents=True, exist_ok=True))

    def spectacle(self, *said):
        self.computer["said"] = said[:-1]
        Path(said[-1]).parent.mkdir(parents=True, exist_ok=True)
        Path(said[-1]).write_bytes(b"\x89PNG\r\n\x1a\n...")

    def test_it_keeps_a_picture(self):
        self.assertIn("the window in front", self.preview("screen.shot", what="window"))
        file = self.changes("screen.shot", what="window")["file"]
        self.assertTrue(file.startswith(str(self.home / "Pictures/Screenshots")))
        self.assertIn("--activewindow", self.computer["said"])
        self.assertNotEqual(self.changes("screen.shot", what="window")["file"], file)  # in the same second
        self.assertTrue(Path(file).exists())
