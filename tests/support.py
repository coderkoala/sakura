"""Shared test helpers. All state lives in temporary directories."""

import os
import shutil
import tempfile
from pathlib import Path

from sakura import keys, kit, opening, planner, repos
from sakura.app import SakuraApp
from sakura.config import Config, config_from_dict, default_config
from sakura.jobs import WORKER_HEARTBEAT_KEY, JobManager
from sakura.runtime import RuntimePaths

RING_HERE = JobManager._ring_here  # the real one, for the test that gives it something harmless to start
JobManager._ring_here = staticmethod(lambda ask, env: False)  # no test rings the owner's loudspeaker


def make_paths(tmp: Path) -> RuntimePaths:
    home = tmp / "home"
    sakura_home = tmp / "sakura-home"
    return RuntimePaths.from_env(
        {
            "HOME": str(home),
            "SAKURA_HOME": str(sakura_home),
        }
    )


def make_config(server_url: str, *, model: str = "model-a", provider_id: str = "fake") -> Config:
    roles = {
        role: "test-model"
        for role in ("primary", "coding", "fast", "heavy", "embeddings", "vision", "speech")
    }
    return config_from_dict(
        {
            "models": {
                "providers": {
                    provider_id: {
                        "type": "openai_compatible",
                        "base_url": server_url,
                        "locality": "local",
                        "timeout_s": 5.0,
                    }
                },
                "catalog": {
                    "test-model": {
                        "provider": provider_id,
                        "model": model,
                        "context_length": 4096,
                        "context_extended": 8192,
                    }
                },
                "roles": roles,
            }
        }
    )


# Tests must not look through the home folder of whoever runs them. The one that is about this puts it back.
planner.named = lambda words, most=4: []
CODE_FOLDERS = getattr(repos, "real_code_folders", repos.code_folders)  # this file is loaded as support and as tests.support
repos.real_code_folders = CODE_FOLDERS
repos.code_folders = lambda cwd: []  # nor through their projects


def make_app(tmp: Path, *, config: Config | None = None) -> SakuraApp:
    app = SakuraApp.create(paths=make_paths(tmp), config=config or default_config())
    app.jobs._record_worker_heartbeat()  # a computer where reminders come; without this Sakura offers to switch that on
    return app


def never_woken(app: SakuraApp) -> SakuraApp:
    """A computer where nothing looks for reminders yet."""
    app.db.conn.execute("DELETE FROM session_state WHERE key = ?", (WORKER_HEARTBEAT_KEY,))
    app.db.conn.commit()
    return app


def write_executable(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)
    return path


def env_with_fake_bin(fake_bin: Path) -> dict[str, str]:
    env = dict(os.environ)
    env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"
    return env


# And they must not change the computer of whoever runs them: once a test turned the real volume down. A stand-in earlier on the PATH is let through.
CHANGES = {
    "wpctl": lambda args: args[0].startswith("set-"), "powerprofilesctl": lambda args: args[0] == "set", "nmcli": lambda args: args[:2] == ("radio", "wifi") and len(args) > 2, "lp": lambda args: True, "cancel": lambda args: True, "spectacle": lambda args: True, "kscreen-doctor": lambda args: args[0].startswith("output."), "plasma-apply-colorscheme": lambda args: args[0] != "--list-schemes",
    "bluetoothctl": lambda args: args[0] in ("power", "connect", "disconnect"), "busctl": lambda args: "call" in args and args[-1] != "GetActive", "qdbus6": lambda args: len(args) > 3,
}
_really = kit.run_process


def _not_for_real(argv, **more):
    path = shutil.which(argv[0], path=(more.get("env") or os.environ).get("PATH")) or ""
    if path.startswith(("/usr/", "/bin/", "/snap/")) and argv[0] in CHANGES and len(argv) > 1 and CHANGES[argv[0]](tuple(argv[1:])):
        raise AssertionError(f"a test wants to change this computer: {' '.join(argv)}")
    return _really(argv, **more)


kit.run_process = _not_for_real


def _no_program(ctx, words, name):
    if not any(str(each).startswith(tempfile.gettempdir()) for each in words):  # a program that a test made itself may start
        raise AssertionError(f"a test wants to open {name} on this computer")  # one once did
    return _start(ctx, words, name)


_start, opening._start = opening._start, _no_program


def _no_keys(*args, **more):
    raise AssertionError("a test wants to press keys on this computer")


keys.run_process = _no_keys
