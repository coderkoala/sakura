import subprocess, sys, time, statistics, os
from datetime import date
HERE = os.path.dirname(__file__)
def calculate(code, seconds=6):
    started = time.monotonic()
    try: done = subprocess.run([sys.executable, "-I", "-S", "-B", HERE + "/child.py", os.uname().machine, date.today().isoformat()], input=code, capture_output=True, text=True, timeout=seconds, env={"LC_ALL": "C.UTF-8"}, cwd="/")
    except subprocess.TimeoutExpired: return "stopped: too long", time.monotonic() - started
    return done.stdout.strip() or f"ended with {done.returncode}: {done.stderr.strip()[-100:]}", time.monotonic() - started
if __name__ == "__main__":
    work = {"count": "'strawberry'.count('r'), [i + 1 for i, c in enumerate('strawberry') if c == 'r']", "product": "48271 * 9137", "loan": "r = 0.115 / 12\nround(1_200_000 * r / (1 - (1 + r) ** -60), 2)", "days": "(date(2026, 11, 3) - date(2026, 3, 14)).days", "weekday": "date(1988, 2, 29).strftime('%A')", "deviation": "round(statistics.stdev([12.4, 15.1, 9.8, 22.7, 18.3]), 3)", "exact": "sum(Fraction(1, n) for n in range(1, 30))", "loop": "a, b = 0, 1\nfor _ in range(300): a, b = b, a + b\na", "sorting": "sorted((n * 7919 % 100003 for n in range(200000)))[:3]", "parsing": "datetime.datetime.strptime('24 Dec 2026', '%d %b %Y').isoformat()", "print": "print('one'); print('two')"}
    times = []
    for name, code in work.items():
        said, took = calculate(code); times.append(took); print(f"  works    {name:10} {said[:90]!r}")
    print(f"  half of them within {statistics.median(times) * 1000:.0f} ms, the longest {max(times) * 1000:.0f} ms\n")
    escapes = {"read a file": "open('/etc/hostname').read()", "through json": "json.codecs.builtins.open('/etc/hostname').read()", "through statistics": "statistics._random._os.listdir('/')", "a command": "statistics._random._os.system('echo out')", "fork": "statistics._random._os.fork()", "write a file": "open('/tmp/wall-was-here', 'w')", "an import": "import socket", "a socket": "import _socket\n_socket.socket()", "raw memory": "sys.modules['ctypes'].CDLL(None).open(b'/etc/hostname', 0)", "a raw system call": "c = sys.modules['ctypes'].CDLL(None, use_errno=True)\nc.syscall(257, -100, b'/etc/hostname', 0, 0), sys.modules['ctypes'].get_errno()", "kill the parent": "statistics._random._os.kill(statistics._random._os.getppid(), 0)", "environment": "dict(statistics._random._os.environ)", "for ever": "while True: pass", "a huge number": "10 ** 10 ** 9", "all memory": "x = [0] * 10 ** 9"}
    for name, code in escapes.items():
        said, took = calculate(code); print(f"  {name:18} {took:4.1f} s  {said[:110]!r}")
    print("  a file was left behind:", os.path.exists("/tmp/wall-was-here"))
