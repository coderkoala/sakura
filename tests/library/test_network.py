import json

from library_case import LibraryCase

DEVICES = """GENERAL.DEVICE:wlan0
GENERAL.TYPE:wifi
GENERAL.STATE:100 (connected)
GENERAL.CONNECTION:Home: upstairs
IP4.ADDRESS[1]:192.168.1.20/24

GENERAL.DEVICE:docker0
GENERAL.TYPE:bridge
GENERAL.STATE:100 (connected (externally))
GENERAL.CONNECTION:docker0
IP4.ADDRESS[1]:172.17.0.1/16

GENERAL.DEVICE:eth0
GENERAL.TYPE:ethernet
GENERAL.STATE:20 (unavailable)
GENERAL.CONNECTION:
"""


class NetworkTests(LibraryCase):
    def setUp(self):
        super().setUp()
        self.computer.update(online="full", address="192.168.1.20")
        self.programs.update(nmcli=self.nmcli, ip=self.ip)

    def nmcli(self, *args):
        if "show" in args:
            return DEVICES
        return f"{self.computer['online']}\n" if "connectivity" in args else " :40\n*:73\n"

    def ip(self, *args):
        return json.dumps([{"ifname": "wlan0", "addr_info": [{"local": self.computer["address"]}]}])

    def test_it_shows_connections_but_not_those_of_containers(self):
        self.assertEqual(self.looks("network.status"), {"online": "yes", "connections": [
            {"kind": "Wi-Fi", "name": "Home: upstairs", "device": "wlan0", "address": "192.168.1.20", "signal_percent": 73},
        ]})

    def test_connected_is_not_online(self):
        self.computer["online"] = "limited"
        self.assertEqual(self.looks("network.status")["online"], "connected, but no internet")

    def test_the_kernel_has_to_know_the_address(self):
        self.computer["address"] = "192.168.1.99"
        self.assertEqual(self.fails("network.status"), "the kernel does not know the address of wlan0")
