from library_case import LibraryCase


class BatteryTests(LibraryCase):
    def setUp(self):
        super().setUp()
        self.battery(capacity="62", status="Discharging", energy_now="50000000", power_now="12500000",
                     energy_full="72000000", energy_full_design="80000000")
        self.file("/sys/class/power_supply/ACAD/online", "0\n")

    def battery(self, **facts):
        for name, value in facts.items():
            self.file(f"/sys/class/power_supply/BAT1/{name}", value + "\n")

    def test_it_says_how_long_the_battery_lasts(self):
        self.assertEqual(self.looks("battery.status"), {
            "percent": 62, "state": "discharging", "plugged_in": False, "hours_left": 4.0, "full_charge_compared_to_new_percent": 90,
        })

    def test_a_charging_battery_has_no_hours_left(self):
        self.battery(status="Charging")
        self.file("/sys/class/power_supply/ACAD/online", "1\n")
        output = self.looks("battery.status")
        self.assertTrue(output["plugged_in"])
        self.assertNotIn("hours_left", output)

    def test_a_computer_without_a_battery_says_so(self):
        for file in (self.root / "sys/class/power_supply/BAT1").iterdir():
            file.unlink()
        (self.root / "sys/class/power_supply/BAT1").rmdir()
        self.assertEqual(self.fails("battery.status"), "this computer has no battery")
