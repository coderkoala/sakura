"""Local runtime paths. Everything Sakura stores lives under user-owned XDG dirs."""

import os
from dataclasses import dataclass
from pathlib import Path

from .privacy import create_private_folders, ensure_private_dir, tighten_database_files, tighten_private_file


@dataclass(frozen=True)
class RuntimePaths:
    config_dir: Path
    data_dir: Path
    config_file: Path
    db_path: Path
    manifest_path: Path
    remote_path: Path
    local_path: Path
    routines_path: Path
    mcp_path: Path
    discord_path: Path
    calendar_path: Path
    systemd_user_dir: Path
    repo_root: Path

    @classmethod
    def from_env(cls, env=None) -> "RuntimePaths":
        env = os.environ if env is None else env
        home = Path(env.get("HOME", str(Path.home()))).expanduser()
        sakura_home = env.get("SAKURA_HOME")
        if sakura_home:
            base = Path(sakura_home).expanduser()
            config_dir = base
            data_dir = base
        else:
            config_dir = Path(env.get("XDG_CONFIG_HOME", home / ".config")).expanduser() / "sakura"
            data_dir = Path(env.get("XDG_DATA_HOME", home / ".local" / "share")).expanduser() / "sakura"
        config_file = Path(env.get("SAKURA_CONFIG", config_dir / "config.toml")).expanduser()
        db_path = Path(env.get("SAKURA_DB", data_dir / "sakura.db")).expanduser()
        manifest_path = Path(
            env.get(
                "SAKURA_MACHINE_PROFILE",
                env.get(
                    "SAKURA_MACHINE_MANIFEST",
                    config_dir / "machine-profile.json",
                ),
            )
        ).expanduser()
        remote_path = Path(env.get("SAKURA_REMOTE", config_dir / "remote.toml")).expanduser()
        local_path = Path(env.get("SAKURA_LOCAL", config_dir / "local.toml")).expanduser()
        routines_path = Path(env.get("SAKURA_ROUTINES", config_dir / "routines.toml")).expanduser()
        mcp_path = Path(env.get("SAKURA_MCP", config_dir / "mcp.toml")).expanduser()
        discord_path = Path(env.get("SAKURA_DISCORD", config_dir / "discord.toml")).expanduser()
        calendar_path = Path(
            env.get("SAKURA_CALENDAR", data_dir / "calendar.ics")
        ).expanduser()
        systemd_user_dir = Path(
            env.get("SAKURA_SYSTEMD_DIR", home / ".config" / "systemd" / "user")
        ).expanduser()
        repo_root = Path(__file__).resolve().parents[2]
        return cls(
            config_dir=config_dir,
            data_dir=data_dir,
            config_file=config_file,
            db_path=db_path,
            manifest_path=manifest_path,
            remote_path=remote_path,
            local_path=local_path,
            routines_path=routines_path,
            mcp_path=mcp_path,
            discord_path=discord_path,
            calendar_path=calendar_path,
            systemd_user_dir=systemd_user_dir,
            repo_root=repo_root,
        )

    def ensure_dirs(self) -> None:
        # Sakura-owned storage is private by default (0700 dirs / 0600 files).
        ensure_private_dir(self.config_dir)
        ensure_private_dir(self.data_dir)
        if self.db_path.parent == self.config_dir:
            ensure_private_dir(self.db_path.parent)
        elif self.db_path.parent == self.data_dir:
            ensure_private_dir(self.db_path.parent)
        else:
            create_private_folders(self.db_path.parent)
        tighten_private_file(self.config_file)
        tighten_database_files(self.db_path)
