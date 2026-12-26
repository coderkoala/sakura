"""The wall around a calculation. Run as a separate process by calc.py; never imported by Sakura.

After the wall is in place this process may only use memory, write to its one output and end. The kernel
enforces it with a seccomp filter: every syscall but the few the Python runtime needs is refused.
"""

import ast
import bisect
import calendar
import collections
import ctypes
import datetime
import decimal
import fractions
import functools
import heapq
import itertools
import json
import math
import operator
import random
import re
import resource
import statistics
import string
import sys
import _strptime  # makes datetime.strptime work without opening a file afterwards

SYSTEMS = {
    # audit arch, and the syscalls the runtime itself needs. Everything else is refused.
    "x86_64": (0xC000003E, dict(write=1, mmap=9, mprotect=10, munmap=11, brk=12, rt_sigaction=13, rt_sigprocmask=14,
                               rt_sigreturn=15, mremap=25, madvise=28, exit=60, sigaltstack=131, futex=202,
                               clock_gettime=228, exit_group=231)),
    "aarch64": (0xC00000B7, dict(write=64, mmap=222, mprotect=226, munmap=215, brk=214, rt_sigaction=134,
                                 rt_sigprocmask=135, rt_sigreturn=139, mremap=216, madvise=233, exit=93,
                                 sigaltstack=132, futex=98, clock_gettime=113, exit_group=94)),
}
ALLOW = 0x7FFF0000
KILL = 0x80000000
REFUSE = 0x00050001  # SECCOMP_RET_ERRNO | EPERM


class _Filter(ctypes.Structure):
    _fields_ = [("code", ctypes.c_ushort), ("jt", ctypes.c_ubyte), ("jf", ctypes.c_ubyte), ("k", ctypes.c_uint32)]


class _Program(ctypes.Structure):
    _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.POINTER(_Filter))]


def wall(machine):
    """Install the seccomp filter. On another architecture the process is ended instead of running."""
    if machine not in SYSTEMS:
        raise SystemExit("no wall, no calculation")
    arch, numbers = SYSTEMS[machine]
    libc = ctypes.CDLL(None, use_errno=True)
    steps = []

    def add(code, jt=0, jf=0, k=0):
        steps.append(_Filter(code, jt, jf, k))

    # struct seccomp_data: nr at 0, arch at 4, args[0] at 16 (little endian, low 32 bits).
    add(0x20, 0, 0, 4)  # load arch
    add(0x15, 1, 0, arch)  # right architecture: continue; another one: kill
    add(0x06, 0, 0, KILL)
    add(0x20, 0, 0, 0)  # load syscall number
    add(0x15, 0, 4, numbers["write"])  # write: only to fd 1
    add(0x20, 0, 0, 16)
    add(0x15, 0, 1, 1)
    add(0x06, 0, 0, ALLOW)
    add(0x06, 0, 0, REFUSE)
    for name, number in numbers.items():
        if name == "write":
            continue
        add(0x15, 0, 1, number)  # this syscall: allow; otherwise try the next one
        add(0x06, 0, 0, ALLOW)
    add(0x06, 0, 0, REFUSE)  # everything else
    code = (_Filter * len(steps))(*steps)
    program = _Program(len(steps), code)
    libc.prctl(4, 0, 0, 0, 0)  # PR_SET_DUMPABLE: being killed for a forbidden call is no crash to report to the desktop
    if libc.prctl(38, 1, 0, 0, 0) or libc.prctl(22, 2, ctypes.byref(program), 0, 0):
        raise SystemExit("no wall, no calculation")


def emit(text):
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


source = sys.stdin.read()
for limit, value in ((resource.RLIMIT_CPU, 3), (resource.RLIMIT_AS, 400 << 20),
                     (resource.RLIMIT_FSIZE, 1 << 16), (resource.RLIMIT_CORE, 0)):
    resource.setrlimit(limit, (value, value))
sys.stdin.close()
sys.stderr = sys.stdout
wall(sys.argv[1])

random.seed(0)
names = {
    "math": math, "statistics": statistics, "Fraction": fractions.Fraction, "Decimal": decimal.Decimal,
    "itertools": itertools, "functools": functools, "re": re, "json": json, "random": random,
    "datetime": datetime, "date": datetime.date, "timedelta": datetime.timedelta,
    "calendar": calendar, "collections": collections, "heapq": heapq, "bisect": bisect,
    "operator": operator, "string": string, "sys": sys,
    "today": datetime.date.fromisoformat(sys.argv[2]),
}
try:
    tree = ast.parse(source)
    last = tree.body.pop() if tree.body and isinstance(tree.body[-1], ast.Expr) else None
    exec(compile(tree, "calculation", "exec"), names)
    if last is not None:
        value = eval(compile(ast.Expression(last.value), "calculation", "eval"), names)
        emit(repr(value))
except BaseException as exc:
    emit(f"error: {type(exc).__name__}: {str(exc)[:160]}")
    raise SystemExit(1)
