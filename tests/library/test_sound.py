from library_case import LibraryCase


class SoundTests(LibraryCase):
    def setUp(self):
        super().setUp()
        self.computer.update(volume=0.4, muted=False)
        self.programs["wpctl"] = self.wpctl

    def wpctl(self, command, target, value=""):
        if command == "set-volume":
            self.computer["volume"] = int(value.rstrip("%")) / 100
        elif command == "set-mute":
            self.computer["muted"] = value == "1"
        else:
            return f"Volume: {self.computer['volume']:.2f}{' [MUTED]' if self.computer['muted'] else ''}\n"

    def test_it_shows_the_volume(self):
        self.assertEqual(self.looks("sound.volume"), {"percent": 40, "muted": False})

    def test_it_sets_the_volume(self):
        self.assertEqual(self.preview("sound.set_volume", percent=75), "set the volume to 75%. It is at 40%")
        self.assertEqual(self.changes("sound.set_volume", percent=75), {"percent": 75, "muted": False})

    def test_it_never_goes_above_full(self):
        self.assertIn("percent", self.fails("sound.set_volume", percent=150))
        self.assertEqual(self.computer["volume"], 0.4)

    def test_it_mutes_and_turns_the_sound_on_again(self):
        self.changes("sound.mute", muted=True)
        self.assertIn("turn the sound on. It is at 40% and muted", self.preview("sound.mute", muted=False))
        self.changes("sound.mute", muted=False)

    def test_without_the_program_it_says_what_to_install(self):
        del self.programs["wpctl"]
        self.assertEqual(self.fails("sound.volume"), "wpctl is not installed. To add it: sudo apt install wireplumber")

    def test_a_little_louder_and_quieter(self):
        self.assertEqual(self.preview("sound.step", direction="up"), "set the volume to 50%. It is at 40%")
        self.changes("sound.step", direction="up")
        self.assertEqual(self.changes("sound.step", direction="down"), {"was": 50, "percent": 40, "muted": False})
        self.computer["volume"] = 0.95
        self.assertEqual(self.changes("sound.step", direction="up")["percent"], 100)
