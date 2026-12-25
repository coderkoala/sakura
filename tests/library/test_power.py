from library_case import LibraryCase


class PowerTests(LibraryCase):
    def setUp(self):
        super().setUp()
        self.computer["profile"] = "balanced"
        self.programs["powerprofilesctl"] = self.powerprofilesctl

    def powerprofilesctl(self, command, profile=""):
        if command == "get":
            return self.computer["profile"] + "\n"
        if command == "set":
            if profile not in ("performance", "balanced", "power-saver"):
                return (1, f"unknown profile: {profile}")
            self.computer["profile"] = profile
            return ""
        return (1, f"unknown command: {command}")

    def test_it_shows_the_power_profile(self):
        self.assertEqual(self.looks("power.profile"), {"profile": "balanced"})

    def test_it_switches_the_power_profile(self):
        self.assertEqual(
            self.preview("power.set_profile", profile="performance"),
            "switch the power profile to performance. It is balanced now",
        )
        self.assertEqual(self.changes("power.set_profile", profile="power-saver"), {"profile": "power-saver"})
        self.changes("power.set_profile", profile="balanced")

    def test_only_known_profiles_are_accepted(self):
        self.assertIn("profile", self.fails("power.set_profile", profile="turbo"))
        self.assertEqual(self.computer["profile"], "balanced")

    def test_an_unknown_profile_from_the_program_is_named(self):
        self.computer["profile"] = "mystery"
        self.assertEqual(self.fails("power.profile"), "powerprofilesctl reported an unknown power profile: mystery")

    def test_without_the_program_it_says_what_to_install(self):
        del self.programs["powerprofilesctl"]
        self.assertEqual(
            self.fails("power.profile"),
            "powerprofilesctl is not installed. To add it: sudo apt install power-profiles-daemon",
        )
