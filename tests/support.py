"""Shared test helpers. All state lives in temporary directories."""

import os
from pathlib import Path

from sakura import planner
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
