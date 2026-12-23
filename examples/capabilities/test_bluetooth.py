from pathlib import Path

from library_case import LibraryCase


class BluetoothTests(LibraryCase):
    folder = Path(__file__).parent

    def setUp(self):
        super().setUp()
        # `computer` is what the made-up programs remember, and `programs` are the only ones there are.
        self.computer.update(on=True, connected={"14:3F:A6:00:11:22": "My headphones"})
        self.programs["bluetoothctl"] = self.bluetoothctl

    def bluetoothctl(self, command, what=""):
        """Gets the arguments, and returns what the real program prints: run it once and copy from there."""
        if command == "show":
            return f"Controller 00:00\n\tPowered: {'yes' if self.computer['on'] else 'no'}\n"
        if command == "devices":
            return "".join(f"Device {address} {name}\n" for address, name in self.computer["connected"].items())
        return f"Device {what}\n\tConnected: {'yes' if what in self.computer['connected'] else 'no'}\n"

    def test_it_names_the_connected_devices(self):
        # `looks` also makes sure that nothing changed, and that the check sees through a wrong answer.
        self.assertEqual(self.looks("bluetooth.connected"), {
            "bluetooth_on": True, "devices": [{"name": "My headphones", "address": "14:3F:A6:00:11:22"}],
        })

    def test_it_says_when_bluetooth_is_off(self):
        self.computer.update(on=False, connected={})
        self.assertEqual(self.looks("bluetooth.connected"), {"bluetooth_on": False, "devices": []})

    def test_a_failing_program_is_explained(self):
        self.programs["bluetoothctl"] = lambda *args: (1, "No default controller available")
        # `fails` returns what the user would read.
        self.assertEqual(self.fails("bluetooth.connected"), "bluetoothctl failed (exit code 1): No default controller available")
