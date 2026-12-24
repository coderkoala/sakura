"""Probe, not part of Sakura. Calculates in a process that the kernel keeps from everything: after the start it may only use memory, write to its one output and end."""
import ast, ctypes, datetime, decimal, fractions, functools, itertools, json, math, re, resource, statistics, struct, sys, _strptime  # all of it before the wall
SYSCALLS = {"x86_64": (0xC000003E, dict(write=1, mmap=9, mprotect=10, munmap=11, brk=12, rt_sigaction=13, rt_sigprocmask=14, rt_sigreturn=15, mremap=25, madvise=28, exit=60, sigaltstack=131, futex=202, clock_gettime=228, exit_group=231))}
def wall(machine):
    arch, numbers = SYSCALLS[machine]; libc = ctypes.CDLL(None, use_errno=True); steps = []
    add = lambda code, jt, jf, k: steps.append(struct.pack("HBBI", code, jt, jf, k))
    add(0x20, 0, 0, 4); add(0x15, 1, 0, arch); add(0x06, 0, 0, 0x80000000)            # another architecture: end
    add(0x20, 0, 0, 0)
    add(0x15, 0, 4, numbers["write"]); add(0x20, 0, 0, 16); add(0x15, 0, 1, 1); add(0x06, 0, 0, 0x7FFF0000); add(0x06, 0, 0, 0x00050001)  # write: only to output 1
    for name, number in numbers.items():
        if name != "write": add(0x15, 0, 1, number); add(0x06, 0, 0, 0x7FFF0000)
    add(0x06, 0, 0, 0x00050001)                                                       # all else: "operation not permitted"
    code = ctypes.create_string_buffer(b"".join(steps)); program = ctypes.create_string_buffer(struct.pack("HxxxxxxP", len(steps), ctypes.addressof(code)))
    if libc.prctl(38, 1, 0, 0, 0) or libc.prctl(22, 2, program, 0, 0): raise SystemExit("no wall, no calculation")
source = sys.stdin.read()
for limit, value in ((resource.RLIMIT_CPU, 3), (resource.RLIMIT_AS, 400 << 20), (resource.RLIMIT_FSIZE, 1 << 16), (resource.RLIMIT_CORE, 0)): resource.setrlimit(limit, (value, value))
sys.stdin.close(); sys.stderr = sys.stdout
wall(sys.argv[1])
names = {"math": math, "statistics": statistics, "Fraction": fractions.Fraction, "Decimal": decimal.Decimal, "itertools": itertools, "functools": functools, "re": re, "json": json, "datetime": datetime, "date": datetime.date, "timedelta": datetime.timedelta, "sys": sys, "today": datetime.date.fromisoformat(sys.argv[2])}
try:
    tree = ast.parse(source); last = tree.body.pop() if tree.body and isinstance(tree.body[-1], ast.Expr) else None
    exec(compile(tree, "calculation", "exec"), names)
    if last: print(repr(eval(compile(ast.Expression(last.value), "calculation", "eval"), names))[:2000])
except BaseException as exc: print(f"error: {type(exc).__name__}: {str(exc)[:160]}")
