"""`sakura discord`: what it says before and after the setup. Nothing is started here."""

import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sakura import discord_cli


class DiscordCommandTests(unittest.TestCase):
    def run_it(self, what, *files):
        said = []

        def systemctl(*words):
            said.append(words)
            return SimpleNamespace(returncode=0, stdout="active\n", stderr="")

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(discord_cli, "BOT", Path(folder)), mock.patch.object(discord_cli, "_systemctl", systemctl), \
                mock.patch.object(discord_cli.shutil, "which", lambda name: name), redirect_stdout(io.StringIO()) as out, redirect_stderr(out):
            for name in files:
                (Path(folder) / name).touch()
            return discord_cli._cmd_discord(None, SimpleNamespace(what=what)), out.getvalue(), said

    def test_it_says_how_to_begin(self):
        self.assertEqual(self.run_it("status")[0], 1)
        code, text, said = self.run_it("status", "setup_bot.py")
        self.assertEqual((code, said), (0, []))
        self.assertIn("sakura discord setup", text)
        self.assertEqual(self.run_it("start", "setup_bot.py")[0], 1)

    def test_it_looks_after_the_service(self):
        code, text, said = self.run_it("restart", "setup_bot.py", ".env")
        self.assertEqual((code, said), (0, [("restart",), ("is-active",)]))
        self.assertIn("is on Discord", text)


if __name__ == "__main__":
    unittest.main()
