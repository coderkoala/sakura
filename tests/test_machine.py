import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from support import make_app

from sakura import checkups, machine
from sakura.capabilities import CapabilityError

NOW = datetime(2026, 12, 26, 8, 0, tzinfo=timezone.utc)
GB = 1 << 30


def reading(days, used, failed=()):
    return {"at": (NOW - timedelta(days=days)).isoformat(), "used": {"/": used * GB}, "hot": 50, "failed": list(failed)}


class ForecastTests(unittest.TestCase):
    def test_a_steady_rise_gives_the_day(self):
        kept = [reading(days, 100 - days * 2) for days in (6, 4, 2, 0)]
        days, rate = machine.full_in(kept, "/", 20 * GB, NOW)
        self.assertAlmostEqual(days, 10, places=3)
        self.assertAlmostEqual(rate / GB, 2, places=3)

    def test_no_guess_from_too_little_or_without_a_rise(self):
        for kept in ([], [reading(1, 1), reading(0, 2)], [reading(1, 1), reading(0.5, 2), reading(0, 3)], [reading(days, 50) for days in (6, 3, 0)],
                     [reading(days, 50 + days) for days in (6, 3, 0)], [reading(days, 100 - days) for days in (40, 30, 20)]):
            with self.subTest(kept):
                self.assertIsNone(machine.full_in(kept, "/", GB, NOW))
        self.assertIsNone(machine.full_in([reading(days, 9 - days) for days in (6, 3, 0)], "/other", GB, NOW))


class ReachTests(unittest.TestCase):
    def ask(self, address, open_ports=(), refused=(), ping=False, **given):
        def connect(where, timeout):
            if where[1] in open_ports:
                return mock.MagicMock()
            raise ConnectionRefusedError() if where[1] in refused else TimeoutError()
        with mock.patch.object(machine.socket, "getaddrinfo", return_value=[(0, 0, 0, "", (address, 0))]), \
                mock.patch.object(machine.socket, "create_connection", side_effect=connect) as knocked, mock.patch.object(machine, "_ask", return_value="ok" if ping else None):
            try:
                return " ".join(machine.reach_lines(machine.reach(None, given)))
            finally:
                self.knocked = knocked.call_count

    def test_a_computer_at_home(self):
        self.assertEqual(self.ask("192.168.1.20", open_ports=(22, 443), host="nas"), "Yes, nas (192.168.1.20) answers. It offers SSH (22), a secure web page (443).")
        self.assertIn("does not answer", self.ask("192.168.1.20", host="192.168.1.20"))
        self.assertIn("answers.", self.ask("100.100.1.2", refused=(22,), host="pi"))
        self.assertEqual(self.ask("192.168.1.20", refused=(5432,), host="nas", port=5432), "nas (192.168.1.20) is there, but nothing answers on port 5432.")

    def test_nobody_outside_is_knocked_at(self):
        for address in ("8.8.8.8", "2606:4700::1111", "224.0.0.1", "0.0.0.0"):
            with self.assertRaises(CapabilityError, msg=address):
                self.ask(address, host="somewhere.example")
            self.assertEqual(self.knocked, 0)

    def test_an_unknown_name(self):
        with mock.patch.object(machine.socket, "getaddrinfo", side_effect=OSError()):
            self.assertIn("No computer called nas", machine.reach_lines(machine.reach(None, {"host": "nas"}))[0])

    def test_a_program_that_is_only_a_version(self):
        from sakura.library.programs import called
        for file, name in (("/home/u/.local/share/tool/versions/2.1.3", "tool"), ("/usr/bin/php8.5", "php8.5"), ("/opt/v2/node", "node"), ("-", "-"), ("/7", "7")):
            self.assertEqual(called(file), name)


class MachineCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        (self.tmp / "home").mkdir()
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)
        self.ctx = self.app.executor.context()

    def answers(self, table):
        """Programs by the start of their command line; whatever is not named fails."""
        def ask(ctx, *argv, **_):
            said = " ".join(argv)
            return next((text for start, text in table.items() if said.startswith(start)), None)
        patch = mock.patch("sakura.machine._ask", side_effect=ask)
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_checkup_names_the_busy_and_ignores_a_moment_of_heat(self):
        with tempfile.TemporaryDirectory() as folder:
            proc = Path(folder)
            for number, name in (("7", "my (odd) name"), ("8", "idle")):
                (proc / number).mkdir()
                (proc / number / "stat").write_text(f"{number} ({name}) S " + " ".join(["0"] * 50))
            first = checkups._used_so_far(proc)
            self.assertEqual(sorted(name for _pid, name in first), ["idle", "my (odd) name"])
            tick = os.sysconf("SC_CLK_TCK")
            with mock.patch("sakura.checkups._used_so_far", side_effect=[first, {**first, ("7", "my (odd) name"): (100 * tick, 1 << 30)}]):
                self.assertEqual([each["program"] for each in checkups.busiest(0.01)], ["my (odd) name"])
        hot, cool = ([{"source": "hwmon", "label": "Tctl", "temperature_c": value}] for value in (100.0, 62.0))
        self.assertEqual(checkups._steady(hot, cool), cool)
        self.assertEqual(checkups._steady(hot, hot), hot)
        self.assertEqual(checkups.by_kind(["a@1.service", "a@2-3.service", "c.service"]), ["a@.service (2 times since the last start)", "c.service"])
        found = checkups._assess({}, [], {"available": True, "units": ["drkonqi-coredump-processor@1.service", "drkonqi-coredump-processor@2.service"]}, {})
        self.assertTrue(any("1 failed service: drkonqi-coredump-processor@.service (2 times since the last start). They only report" in each["summary"] for each in found["findings"]))

    def test_readings_are_kept_once_an_hour(self):
        self.answers({})
        with mock.patch("sakura.machine.collect_status", return_value={"filesystems": [{"mount": "/", "total_bytes": 10 * GB, "free_bytes": 4 * GB}]}), \
                mock.patch("sakura.machine._failed_services", return_value={"units": ["x.service"]}):
            for minutes in (0, 30, 90):
                machine.take_reading(self.ctx, NOW + timedelta(minutes=minutes))
        kept = machine.readings(self.app.db)
        self.assertEqual([each["at"][11:16] for each in kept], ["08:30", "09:30"])
        self.assertEqual((kept[0]["used"], kept[0]["failed"]), ({"/": 6 * GB}, ["x.service"]))

    def test_the_board_names_what_changed(self):
        import json
        self.answers({"systemctl --user": "sync.service loaded failed failed Sync"})
        self.app.db.conn.execute("INSERT INTO session_state(key, value) VALUES(?, ?)", (machine.KEY, json.dumps([reading(1, 90, ["old.service"]), reading(0.1, 95)])))
        checkup = {"findings": [], "checks": {"disk": {"filesystems": [{"mount": "/", "used_bytes": 95 * GB, "free_bytes": 5 * GB}]}}}
        with mock.patch("sakura.machine._checkup_run", return_value=checkup), mock.patch("sakura.machine._failed_services", return_value={"units": []}), \
                mock.patch("sakura.machine._missing_mounts", return_value=["/data"]):
            output = machine.board(self.ctx, NOW)
        self.assertIn("your service sync.service failed", output["says"])
        self.assertIn("/data is in /etc/fstab and not mounted", output["says"])
        self.assertEqual(output["changed"], ["sync.service (yours) failed since", "old.service is all right again", "/ has 5.0 GiB more on it"])

    def test_the_network_names_the_first_thing_that_fails(self):
        route, ping, name = {"ip -j route": '[{"gateway": "10.0.0.1"}]'}, {"ping": "ok"}, {"resolvectl": "ok"}
        def online(state):
            return {"nmcli": state}
        for table, said in (({}, "not connected"), (route | online("none"), "router does not answer"), (route | ping | online("limited"), "provider"),
                            (route | ping | online("full"), "DNS"), (route | ping | name | online("full"), "The internet works."), (route | ping | online("portal"), "sign-in page"),
                            (route | name | online("full"), "The internet works."), (route | ping | name | online("limited"), "did not pass")):
            with self.subTest(said):
                self.answers(table)
                self.assertIn(said, machine.network(self.ctx, look=True)["where"])

    def test_asking_in_words_sends_nothing_beyond_the_router(self):
        with mock.patch("sakura.machine._ask", return_value=None) as ask:
            ask.side_effect = lambda ctx, *argv, **_: '[{"gateway": "10.0.0.1"}]' if argv[0] == "ip" else "ok" if argv[0] == "ping" else None
            self.assertIn("last check", machine.network(self.ctx)["where"])
        said = [" ".join(each.args[1:]) for each in ask.call_args_list]
        self.assertFalse([each for each in said if "example.org" in each or each.endswith("check")])

    def test_runs_of_a_template_are_one_unit(self):
        self.answers({"systemctl": "b@7.service x"})
        with mock.patch("sakura.machine._failed_services", return_value={"units": ["a@1-2.service", "a@3.service", "c.service"]}):
            self.assertEqual(machine._failed_units(self.ctx), ["a@.service", "c.service", "b@.service (yours)"])

    def test_leftovers_are_listed_and_stay(self):
        self.answers({"journalctl": "Archived and active journals take up 2.5G in the file system."})
        for name in ("big", "small"):
            (self.tmp / ".cache" / name).mkdir(parents=True)
        def sizes(ctx, *paths):
            return {str(path): (3 * GB if path.name == "big" else 5) for path in paths if path.is_dir()}
        with mock.patch("sakura.machine._size", side_effect=sizes):
            found = machine.leftovers(self.ctx, self.tmp)
        self.assertEqual([(each["what"], each["bytes"]) for each in found if each["what"] != "downloaded packages"], [("cache big", 3 * GB), ("system logs", int(2.5 * GB))])
        self.assertTrue((self.tmp / ".cache/big").is_dir())

    def test_keys_are_not_opened(self):
        (self.tmp / ".ssh").mkdir()
        (self.tmp / ".gnupg").mkdir()
        (self.tmp / ".ssh/id.pub").write_text("SECRETISH")
        self.answers({"gpg": f"sec:u:255:22:AAAABBBBCCCCDDDD:{int(NOW.timestamp()) - 864000}:{int(NOW.timestamp())}::u:::\n"})
        found = machine.keys(self.ctx, self.tmp, NOW)
        self.assertEqual([each["what"] for each in found], ["SSH key id", "GPG key CCCCDDDD"])
        self.assertEqual((found[1]["age_days"], found[1]["ends"]), (10, "2026-12-26"))
        self.assertNotIn("SECRETISH", str(found))

    def test_conflicts_skip_hidden_folders(self):
        for name in ("a", ".git"):
            (self.tmp / name).mkdir()
            (self.tmp / name / "x.sync-conflict-20261226-1.md").write_text("")
        self.assertEqual(machine.conflicts(self.tmp), [str(self.tmp / "a/x.sync-conflict-20261226-1.md")])

    def test_only_a_name_is_a_host(self):
        for wrong in ("", "-x", "a b", "https://a.org", "a/../b"):
            with self.subTest(wrong), self.assertRaises(CapabilityError):
                machine.certificate(wrong)

    def test_the_model_has_no_tool_that_connects_to_a_site(self):
        names = {each.id for each in machine.machine_capabilities()}
        self.assertFalse([name for name in names if "cert" in name])
        self.assertTrue(all(each.risk == frozenset({"read"}) or "network" in each.risk for each in machine.machine_capabilities()))

    def test_the_audit_log_keeps_no_details(self):
        self.assertEqual(machine._quiet({"items": ["secret"], "where": "x"}), {"items": "(not kept)", "where": "x"})


if __name__ == "__main__":
    unittest.main()
