from library_case import LibraryCase
from sakura.capabilities import CapabilityContext


class TemperatureTests(LibraryCase):
    def setUp(self):
        super().setUp()
        self.file("/sys/class/hwmon/hwmon1/name", "acpi_fan\n")
        self.file("/sys/class/hwmon/hwmon1/fan1_input", "2900\n")
        self.file("/sys/class/hwmon/hwmon2/name", "k10temp\n")
        self.file("/sys/class/hwmon/hwmon2/temp1_input", "62000\n")
        self.file("/sys/class/hwmon/hwmon2/temp1_label", "Tctl\n")
        self.file("/sys/class/hwmon/hwmon3/name", "nvme\n")
        self.file("/sys/class/hwmon/hwmon3/temp1_input", "40850\n")
        self.file("/sys/class/hwmon/hwmon3/temp2_input", "not-a-number\n")
        self.file("/sys/class/hwmon/hwmon4/name", "empty\n")

    def test_it_reads_temperatures_and_fans(self):
        self.assertEqual(self.looks("temperature.now"), {
            "temperatures": [
                {"source": "k10temp", "label": "Tctl", "temperature_c": 62.0},
                {"source": "nvme", "label": "temp1", "temperature_c": 40.9},
            ],
            "fans": [{"source": "acpi_fan", "label": "fan1", "rpm": 2900}],
        })

    def test_it_skips_unreadable_and_out_of_range_values(self):
        self.file("/sys/class/hwmon/hwmon2/temp2_input", "999000\n")
        output = self.looks("temperature.now")
        self.assertEqual([item["label"] for item in output["temperatures"]], ["Tctl", "temp1"])

    def test_no_sensors_is_a_clear_failure(self):
        for path in list(self.root.rglob("*")):
            if path.is_file():
                path.unlink()
        self.assertEqual(self.fails("temperature.now"), "no temperature sensors were found on this computer")

    def test_a_sensor_may_move_between_the_two_readings(self):
        output = self.looks("temperature.now")
        check = self.app.registry.get("temperature.now").verify
        context = CapabilityContext(cwd=str(self.home))
        self.file("/sys/class/hwmon/hwmon1/fan1_input", "3100\n")
        self.file("/sys/class/hwmon/hwmon2/temp1_input", "66400\n")
        self.assertTrue(check(context, {}, output).passed)
        self.file("/sys/class/hwmon/hwmon2/temp1_input", "99000\n")
        self.assertFalse(check(context, {}, output).passed)
        self.file("/sys/class/hwmon/hwmon2/temp1_input", "62000\n")
        self.file("/sys/class/hwmon/hwmon2/temp1_label", "Tccd1\n")
        self.assertFalse(check(context, {}, output).passed)
