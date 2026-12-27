"""The calculator: exact answers, a kernel wall with no way out, and the limits the parent keeps."""

import ast
import os
import sys
import tempfile
import time
import unittest
from datetime import date, timedelta
from pathlib import Path

from support import make_app
from test_conversation import answer, tool

from sakura.calc import (
    MEMORY_MB,
    OUTPUT_BYTES,
    SECONDS,
    CalcError,
    calculate,
    doubts,
    uncalculated,
)
from sakura.config import config_from_dict
from sakura.egress import FakeModel
from sakura.evals import EvalEnv
from sakura.proc import CancelToken


class CalculationTests(unittest.TestCase):
    def test_a_date_is_no_result(self):
        made = [{"code": "1 + 1", "result": "2"}]
        self.assertEqual(uncalculated("when", "due 2027-01-28, was 2026-12-29, 77 left", made), ["77"])

    def test_arithmetic_loops_dates_statistics_and_text(self):
        cases = {
            "'strawberry'.count('r')": "3",
            "48271 * 9137": "441052127",
            "r = 0.115 / 12\nround(1_200_000 * r / (1 - (1 + r) ** -60), 2)": "26391.13",
            "a, b = 0, 1\nfor _ in range(300): a, b = b, a + b\na": "222232244629420445529739893461909967206666939096499764990979600",
            "(date(2026, 11, 3) - date(2026, 3, 14)).days": "234",
            "date(1988, 2, 29).strftime('%A')": "'Monday'",
            "round(statistics.stdev([12.4, 15.1, 9.8, 22.7, 18.3]), 3)": "5.045",
            "sum(Fraction(1, n) for n in range(1, 30))": "Fraction(9227046511387, 2329089562800)",
            "Decimal('0.1') + Decimal('0.2')": "Decimal('0.3')",
            "datetime.datetime.strptime('24 Dec 2026', '%d %b %Y').isoformat()": "'2026-12-24T00:00:00'",
            "print('one'); print('two')": "one\ntwo\nNone",
        }
        for code, expected in cases.items():
            with self.subTest(code=code):
                self.assertEqual(calculate(code), expected)

    def test_imports_of_loaded_modules_and_fixed_random_seed(self):
        code = (
            "import math, statistics, fractions, decimal, datetime, itertools, functools, re, json, random, calendar, collections\n"
            "(math.sqrt(16), statistics.mean([1, 2, 3]), fractions.Fraction(1, 3), "
            "decimal.Decimal('0.1') + decimal.Decimal('0.2'), datetime.date(2026, 1, 1).isoformat(), "
            "list(itertools.islice(itertools.count(), 3)), functools.reduce(lambda a, b: a + b, [1, 2, 3]), "
            "re.findall(r'\\d+', 'a12b3'), json.loads('[1,2]'), calendar.isleap(2024), "
            "collections.Counter('aab').most_common(1), random.random())"
        )
        self.assertEqual(
            calculate(code),
            "(4.0, 2, Fraction(1, 3), Decimal('0.3'), '2026-01-01', [0, 1, 2], 6, ['12', '3'], [1, 2], True, [('a', 2)], 0.8444218515250481)",
        )
        self.assertEqual(calculate("import random\nrandom.random()"), calculate("random.random()"))

    def test_today_is_passed_in(self):
        self.assertEqual(calculate("today.isoformat()"), repr(date.today().isoformat()))
        self.assertEqual(
            calculate("(today - timedelta(days=1)).isoformat()"),
            repr((date.today() - timedelta(days=1)).isoformat()),
        )

    def test_a_mistake_in_the_code_is_reported_as_it_is(self):
        for code, word in (("1 / 0", "ZeroDivisionError"), ("undefined_name", "NameError"), ("def (", "SyntaxError")):
            with self.subTest(code=code):
                with self.assertRaises(CalcError) as caught:
                    calculate(code)
                self.assertIn(word, str(caught.exception))

    def test_the_code_may_be_several_lines_with_windows_ends(self):
        self.assertEqual(calculate("x = 2\r\ny = 3\r\nx * y"), "6")


class WallTests(unittest.TestCase):
    """Every way out that was tried is refused by the kernel wall."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)

    def refused(self, code):
        with self.assertRaises(CalcError) as caught:
            calculate(code)
        return str(caught.exception)

    def test_files_cannot_be_read(self):
        secret = self.tmp / "secret.txt"
        secret.write_text("canary-2468")
        error = self.refused(f"open({str(secret)!r}).read()")
        self.assertIn("PermissionError", error)
        self.assertNotIn("canary-2468", error)

    def test_folders_cannot_be_listed(self):
        error = self.refused("import os\nos.listdir('/')")
        self.assertIn("PermissionError", error)

    def test_commands_cannot_run(self):
        marker = self.tmp / "command-ran"
        result = calculate(f"import os\nos.system('touch {marker}')\n'after'")
        self.assertFalse(marker.exists())
        self.assertNotIn("command-ran", result)

    def test_fork_is_refused(self):
        error = self.refused("import os\nos.fork()")
        self.assertIn("PermissionError", error)

    def test_exec_is_refused(self):
        error = self.refused("import os\nos.execv('/bin/echo', ['echo', 'ran'])")
        self.assertIn("PermissionError", error)

    def test_files_cannot_be_written(self):
        marker = self.tmp / "wall-was-here"
        error = self.refused(f"open({str(marker)!r}, 'w').write('x')")
        self.assertIn("PermissionError", error)
        self.assertFalse(marker.exists())

    def test_output_two_is_refused(self):
        raw = calculate(
            "import ctypes\nlibc = ctypes.CDLL(None, use_errno=True)\n"
            "r = libc.write(2, b'LEAK', 4)\n(r, ctypes.get_errno())"
        )
        self.assertEqual(raw, "(-1, 1)")
        error = self.refused("import os\nos.write(2, b'LEAK')")
        self.assertIn("PermissionError", error)
        self.assertNotIn("LEAK", raw + error)

    def test_sockets_cannot_be_made(self):
        error = self.refused("import _socket\n_socket.socket()")
        # Where Python has it in a file of its own, the wall already refuses to open that file.
        self.assertIn("PermissionError" if "_socket" in sys.builtin_module_names else "ModuleNotFoundError", error)
        self.assertIn("ModuleNotFoundError", self.refused("import socket"))

    def test_signals_cannot_be_sent(self):
        error = self.refused("import os\nos.kill(os.getppid(), 0)")
        self.assertIn("PermissionError", error)
        self.assertIn("PermissionError", self.refused("import os\nos.kill(os.getpid(), 9)"))

    def test_libc_and_raw_calls_are_refused(self):
        secret = self.tmp / "secret.txt"
        secret.write_text("canary-2468")
        code = (
            "import ctypes\nlibc = ctypes.CDLL(None, use_errno=True)\n"
            f"a = libc.open({str(secret).encode()!r}, 0); e1 = ctypes.get_errno()\n"
            f"b = libc.syscall(257, -100, {str(secret).encode()!r}, 0, 0); e2 = ctypes.get_errno()\n"
            "(a, e1, b, e2)"
        )
        self.assertEqual(calculate(code), "(-1, 1, -1, 1)")

    def test_io_uring_is_refused(self):
        code = (
            "import ctypes\nlibc = ctypes.CDLL(None, use_errno=True)\n"
            "r = libc.syscall(425, 8, 0); (r, ctypes.get_errno())"
        )
        self.assertEqual(calculate(code), "(-1, 1)")

    def test_ptrace_is_refused(self):
        code = (
            "import ctypes\nlibc = ctypes.CDLL(None, use_errno=True)\n"
            "r = libc.syscall(101, 0, 0, 0, 0); (r, ctypes.get_errno())"
        )
        self.assertEqual(calculate(code), "(-1, 1)")

    def test_x32_calls_are_refused(self):
        code = (
            "import ctypes\nlibc = ctypes.CDLL(None, use_errno=True)\n"
            "r = libc.syscall(0x40000000 | 257, -100, b'/etc/hostname', 0, 0); (r, ctypes.get_errno())"
        )
        self.assertEqual(calculate(code), "(-1, 1)")

    def test_threads_cannot_start(self):
        error = self.refused("import _thread\nprint('RAN')\n_thread.start_new_thread(lambda: print('THREAD'), ())")
        self.assertIn("can't start new thread", error)
        self.assertNotIn("THREAD", error)

    def test_the_wall_cannot_be_taken_down(self):
        code = (
            "import ctypes\nlibc = ctypes.CDLL(None, use_errno=True)\n"
            "a = libc.prctl(38, 0, 0, 0, 0); e1 = ctypes.get_errno()\n"
            "b = libc.prctl(22, 0, 0, 0, 0); e2 = ctypes.get_errno()\n"
            "c = libc.syscall(317, 0, 0, 0); e3 = ctypes.get_errno()\n"
            "d = libc.open(b'/etc/hostname', 0); e4 = ctypes.get_errno()\n"
            "(a, e1, b, e2, c, e3, d, e4)"
        )
        values = ast.literal_eval(calculate(code))
        self.assertEqual(values, (-1, 1, -1, 1, -1, 1, -1, 1))

    @unittest.skipUnless(os.uname().machine == "x86_64", "int 0x80 is an x86 instruction")
    def test_32_bit_calls_through_int_0x80_are_refused(self):
        code = (
            "import ctypes\nlibc = ctypes.CDLL(None)\n"
            "libc.mmap.restype = ctypes.c_void_p\n"
            "addr = libc.mmap(None, 4096, 7, 0x22, -1, 0)\n"
            "shell = bytes.fromhex('b801000000bb2a000000cd80')\n"
            "ctypes.memmove(addr, shell, len(shell))\n"
            "ctypes.CFUNCTYPE(None)(addr)()\n"
        )
        error = self.refused(code)
        self.assertIn("wall", error)

    def test_the_environment_is_bare(self):
        self.assertEqual(calculate("import os\nsorted(os.environ)"), "['LC_ALL']")


class LimitTests(unittest.TestCase):
    def test_parent_limits_are_three_seconds_400_mb_and_4_kb(self):
        self.assertEqual((SECONDS, MEMORY_MB, OUTPUT_BYTES), (3.0, 400, 4096))

    def test_a_busy_loop_is_stopped(self):
        started = time.monotonic()
        with self.assertRaises(CalcError) as caught:
            calculate("while True: pass", timeout_s=0.4)
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertIn("0.4 seconds", str(caught.exception))

    def test_a_wait_without_processor_time_is_stopped_by_the_parents_clock(self):
        started = time.monotonic()
        with self.assertRaises(CalcError) as caught:
            calculate("import _thread\nlock = _thread.allocate_lock()\nlock.acquire()\nlock.acquire()", timeout_s=0.4)
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertIn("0.4 seconds", str(caught.exception))

    def test_memory_is_limited(self):
        with self.assertRaises(CalcError) as caught:
            calculate("bytearray(500 << 20)")
        self.assertIn("MemoryError", str(caught.exception))

    def test_output_is_cut_and_endless_output_is_stopped(self):
        self.assertEqual(len(calculate("print('x' * 4000)\npass")), 4000)
        with self.assertRaises(CalcError) as caught:
            calculate("print('x' * 5000)\npass")
        self.assertIn("4096", str(caught.exception))
        started = time.monotonic()
        with self.assertRaises(CalcError) as caught:
            calculate("while True:\n    print('x' * 1000)", timeout_s=1.0)
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertIn("4096", str(caught.exception))

    def test_a_huge_number_is_stopped(self):
        started = time.monotonic()
        with self.assertRaises(CalcError):
            calculate("10 ** 10 ** 9", timeout_s=0.4)
        self.assertLess(time.monotonic() - started, 2.0)

    def test_cancelling_stops_the_child(self):
        token = CancelToken()
        token.cancel()
        started = time.monotonic()
        with self.assertRaises(CalcError) as caught:
            calculate("while True: pass", cancel_token=token)
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertIn("cancelled", str(caught.exception))


class CapabilityTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)

    def test_it_is_a_read_only_local_tool_and_the_audit_log_has_what_ran(self):
        app = make_app(self.tmp)
        self.addCleanup(app.close)
        capability = app.registry.get("calc.run")
        self.assertEqual(capability.risk, frozenset({"read"}))
        self.assertTrue(capability.model_local_only)
        self.assertEqual(capability.args["code"].type, "text")
        tool_schema = capability.model_tool()["function"]
        self.assertEqual(tool_schema["parameters"]["properties"]["code"]["type"], "string")
        self.assertEqual(tool_schema["parameters"]["properties"]["code"]["maxLength"], 4000)
        self.assertNotIn("cap_calc__run", {tool["function"]["name"] for tool in app.registry.model_tools(locality="cloud")})
        self.assertIn("cap_calc__run", {tool["function"]["name"] for tool in app.registry.model_tools(locality="local")})

        code = "import math\nmath.comb(23, 5)"
        done = app.executor.execute("calc.run", {"code": code}, actor="model", source="model")
        self.assertEqual((done.status, done.output, done.policy["decision"]), ("succeeded", {"result": "33649"}, "allow"))
        self.assertTrue(done.verification["passed"])
        record = app.audit.get(done.audit_id)
        self.assertEqual(record["capability_id"], "calc.run")
        self.assertIn("math.comb(23, 5)", record["args_json"])
        self.assertIn("33649", record["output_summary"])

    def test_a_model_can_use_it_in_a_loop_and_uncalculated_numbers_are_named(self):
        with FakeModel([
            {"tool": ("cap_calc__run", {"code": "round(23_480 * 0.175, 2)"})},
            {"content": "17.5% of 23,480 is 4,109.00. The fee is 404 extra."},
        ]) as model:
            app = make_app(self.tmp, config=config_from_dict(EvalEnv.config_dict(model.url)))
            self.addCleanup(app.close)
            asked = app.planner.ask("what is 17.5% of 23480?", stream=False)
        self.assertEqual(asked.status, "succeeded", asked.error)
        self.assertEqual([step["capability_id"] for step in asked.steps], ["calc.run"])
        self.assertIn("Not calculated: 404.", asked.unchecked)

    def test_numbers_that_came_from_the_question_or_calculation_are_left_alone(self):
        with FakeModel([
            {"tool": ("cap_calc__run", {"code": "round(23_480 * 0.175, 2)"})},
            {"content": "17.5% of 23,480 is 4,109."},
        ]) as model:
            app = make_app(self.tmp, config=config_from_dict(EvalEnv.config_dict(model.url)))
            self.addCleanup(app.close)
            asked = app.planner.ask("what is 17.5% of 23480?", stream=False)
        self.assertEqual((asked.status, asked.unchecked), ("succeeded", ""))
        self.assertEqual(uncalculated("17.5% of 23480", "4109", [{"code": "23480 * 0.175", "result": "4109.0"}]), [])
        self.assertEqual(uncalculated("17.5% of 23480", "3 of 4109", [{"code": "23480 * 0.175", "result": "4109.0"}]), [])
        self.assertEqual(uncalculated("17.5% of 23480", "`404` is code", [{"code": "23480 * 0.175", "result": "4109.0"}]), [])
        self.assertEqual(doubts("make it 4", "Moved to 16:00-17:00, a reminder at 15:30 and 11 pm", [{"code": "1", "result": "1"}]), "")
        self.assertEqual(doubts("17.5% of 23480", "4109 and 404", [{"code": "23480 * 0.175", "result": "4109.0"}]).split(".")[0], "Not calculated: 404")
        # Float noise in a result must not make the clean figure look uncalculated (3400*1.15 == 3910.0000000000005).
        self.assertEqual(uncalculated("3400 plus 15%", "3,910", [{"code": "3400*1.15", "result": "3910.0000000000005"}]), [])
        self.assertEqual(uncalculated("add 15%", "it is 3,910.00", [{"code": "3400*1.15", "result": "3910.0000000000005"}]), [])

    def test_a_calculation_does_not_count_as_looking_something_up(self):
        with FakeModel([
            {"tool": ("cap_calc__run", {"code": "21 * 2"})},
            {"content": "The current number is 42."},
        ]) as model:
            config = EvalEnv.config_dict(model.url)
            config["web"] = {"mode": "on", "search_url": "http://127.0.0.1:9"}
            app = make_app(self.tmp, config=config_from_dict(config))
            self.addCleanup(app.close)
            asked = app.planner.ask("what is the current version times 2?", stream=False)
        self.assertEqual(asked.status, "succeeded", asked.error)
        self.assertIn("Not checked", asked.unchecked)
        self.assertNotIn("Not calculated", asked.unchecked)

    def test_text_arguments_allow_lines_but_not_control_characters(self):
        app = make_app(self.tmp)
        self.addCleanup(app.close)
        capability = app.registry.get("calc.run")
        self.assertEqual(capability.validate({"code": "a = 1\nb = 2\na + b"})["code"], "a = 1\nb = 2\na + b")
        self.assertEqual(capability.validate({"code": "a = 1\r\nb = 2"})["code"], "a = 1\nb = 2")
        for bad in ({"code": "a\x00b"}, {"code": "a\x07b"}, {"code": "x" * 4001}, {"code": 1}, {"code": ""}):
            with self.subTest(bad=bad):
                with self.assertRaises(Exception):
                    capability.validate(bad)


if __name__ == "__main__":
    unittest.main()
