from library_case import LibraryCase

KNOWN = {"AA:BB:CC:DD:EE:01": "WH-1000XM5", "AA:BB:CC:DD:EE:02": "JBL Flip", "AA:BB:CC:DD:EE:03": "JBL Go"}


class RadioTests(LibraryCase):
    def setUp(self):
        super().setUp()
        self.computer.update(wifi=True, bluetooth=True, connected=["AA:BB:CC:DD:EE:01"])
        self.programs.update(nmcli=self.nmcli, bluetoothctl=self.bluetoothctl)

    def nmcli(self, *said):
        if len(said) == 3:
            self.computer["wifi"] = said[2] == "on"
        return "enabled\n" if self.computer["wifi"] else "disabled\n"

    def bluetoothctl(self, command, what=""):
        if command == "show":
            return f"Controller 00:11 (public)\n\tPowered: {'yes' if self.computer['bluetooth'] else 'no'}\n"
        if command == "devices":
            return "".join(f"Device {address} {name}\n" for address, name in KNOWN.items() if what == "Paired" or address in self.computer["connected"])
        if command == "power":
            self.computer["bluetooth"] = what == "on"
        elif command == "connect":
            self.computer["connected"] = [*self.computer["connected"], what]
        elif command == "disconnect":
            self.computer["connected"] = [each for each in self.computer["connected"] if each != what]

    def test_what_is_on(self):
        found = self.looks("radio.status")
        self.assertEqual((found["wifi"], found["bluetooth"], [each["connected"] for each in found["devices"]]), (True, True, [True, False, False]))

    def test_it_switches(self):
        self.assertIn("may go offline", self.preview("radio.switch", kind="wifi", on=False))
        self.changes("radio.switch", kind="wifi", on=False)
        self.assertTrue(self.computer["bluetooth"])
        self.changes("radio.switch", kind="bluetooth", on=False)
        self.changes("radio.switch", kind="bluetooth", on=True)

    def test_a_device_by_a_part_of_its_name(self):
        self.assertEqual(self.preview("radio.device", device="flip", connect=True), "connect JBL Flip. It is not connected now")
        self.changes("radio.device", device="flip", connect=True)
        self.changes("radio.device", device="wh-1000", connect=False)
        self.assertIn("JBL Flip, JBL Go", self.fails("radio.device", device="jbl", connect=True))
        self.assertIn("no paired device", self.fails("radio.device", device="car", connect=True))
