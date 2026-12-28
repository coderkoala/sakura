"""Presses keys through the desktop's own portal. Run by keys.py with the system's Python, which has the D-Bus binding.

Reads one JSON object from its input: {"token": "...", "keys": [[29, 109], ...]} or {"token": "...", "text": "..."}. It opens a session, for which
the desktop asks the owner unless they allowed it for good, does this one thing, closes the session and writes {"done": true, "token": "..."},
or {"asked": true, ...} when the desktop had to ask: then no key was pressed.
"""

import json
import sys
import time

try:
    from gi.repository import Gio, GLib
except ImportError:
    print(json.dumps({"error": "this needs the package python3-gi"}))
    raise SystemExit(0) from None

NAME, PATH, REMOTE = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop", "org.freedesktop.portal.RemoteDesktop"
KEYBOARD = 1
UNTIL_REVOKED = 2


class Refused(Exception):
    pass


class Portal:
    def __init__(self):
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.loop = GLib.MainLoop()
        self.count = 0
        self.session = None

    def call(self, method, signature, *values):
        return self.bus.call_sync(NAME, PATH, REMOTE, method, GLib.Variant(signature, values), None, Gio.DBusCallFlags.NONE, 10000, None)

    def ask(self, method, signature, *values, wait=15, **options):
        """A call that is answered later by a signal, whose path is known beforehand."""
        self.count += 1
        token = f"sakura{self.count}"
        path = f"{PATH}/request/{self.bus.get_unique_name()[1:].replace('.', '_')}/{token}"
        answer = []

        def came(_bus, _sender, _path, _interface, _signal, parameters):
            answer.extend(parameters.unpack())
            self.loop.quit()

        listening = self.bus.signal_subscribe(NAME, "org.freedesktop.portal.Request", "Response", path, None, Gio.DBusSignalFlags.NONE, came)
        late = GLib.timeout_add_seconds(wait, self.loop.quit)
        self.call(method, signature, *values, {"handle_token": GLib.Variant("s", token), **options})
        if not answer:
            self.loop.run()
        self.bus.signal_unsubscribe(listening)
        if answer:
            GLib.source_remove(late)
        if not answer or answer[0] != 0:
            raise Refused("nobody answered the desktop's question" if not answer else "it was not allowed at the screen")
        return answer[1]

    def open(self, token):
        self.session = self.ask("CreateSession", "(a{sv})", session_handle_token=GLib.Variant("s", "sakura"))["session_handle"]
        more = {"restore_token": GLib.Variant("s", token)} if token else {}
        self.ask("SelectDevices", "(oa{sv})", self.session, types=GLib.Variant("u", KEYBOARD), persist_mode=GLib.Variant("u", UNTIL_REVOKED), **more)
        started = self.ask("Start", "(osa{sv})", self.session, "", wait=60)
        if not started.get("devices", 0) & KEYBOARD:
            raise Refused("the keyboard was not allowed at the screen")
        return started.get("restore_token", "")

    def close(self):
        if self.session:
            self.bus.call_sync(NAME, self.session, "org.freedesktop.portal.Session", "Close", None, None, Gio.DBusCallFlags.NONE, 5000, None)

    def key(self, method, code, down):
        self.call(method, "(oa{sv}iu)", self.session, {}, code, int(down))

    def chord(self, codes):
        held = []
        try:
            for code in codes:
                held.append(code)
                self.key("NotifyKeyboardKeycode", code, True)
        finally:  # a key that stays down would spoil everything after it
            for code in reversed(held):
                self.key("NotifyKeyboardKeycode", code, False)

    def text(self, text):
        for each in text:
            code = ord(each) if ord(each) < 0x100 else 0x01000000 + ord(each)
            self.key("NotifyKeyboardKeysym", code, True)
            self.key("NotifyKeyboardKeysym", code, False)
            time.sleep(0.004)


def main():
    wanted = json.load(sys.stdin)
    portal, token = Portal(), ""
    try:
        began = time.monotonic()
        token = portal.open(wanted.get("token", ""))
        if time.monotonic() - began > 1.5:  # the desktop asked. Another window may be in front since then
            said = {"asked": True}
        else:
            time.sleep(0.05)
            for codes in wanted.get("keys", []):
                portal.chord(codes)
                time.sleep(0.03)
            portal.text(wanted.get("text", ""))
            time.sleep(0.1)
            said = {"done": True}
    except (Refused, GLib.Error) as exc:
        said = {"error": getattr(exc, "message", "") or str(exc)}
    try:
        portal.close()
    except GLib.Error:
        pass
    print(json.dumps({**said, "token": token}))


if __name__ == "__main__":
    main()
