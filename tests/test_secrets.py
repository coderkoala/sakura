"""Age-encrypted credentials stored in the owner's dotfiles secrets store, never in sakura.db."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import make_app, make_config

from sakura import secrets
from sakura.config import config_from_dict
from sakura.egress import FakeModel
from sakura.gateway import Gateway


class SecretTests(unittest.TestCase):
    def setUp(self):
        if not shutil.which("age") or not shutil.which("age-keygen"):
            self.skipTest("age is not installed")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.work)
        self.key = self.tmp / "identity"
        gen = subprocess.run(["age-keygen", "-o", str(self.key)], capture_output=True, text=True, check=True)
        self.public = next(line.split(": ", 1)[1] for line in gen.stderr.splitlines() if line.startswith("Public key: "))
        self.secrets = self.tmp / "dotfiles" / "secrets"
        self.secrets.mkdir(parents=True)
        (self.secrets / "recipients.txt").write_text(self.public + "\n", encoding="utf-8")
        self.env = mock.patch.dict(os.environ, {"SAKURA_DOTFILES_SECRETS_DIR": str(self.secrets)})
        self.env.start()
        self.addCleanup(self.env.stop)

    def app(self, replies):
        model = FakeModel(list(replies))
        model.__enter__()
        self.addCleanup(model.__exit__)
        app = make_app(self.tmp, config=config_from_dict(make_config(model.url).to_dict()))
        self.addCleanup(app.close)
        output = []
        gateway = Gateway(app, input_fn=lambda prompt: "", output_fn=output.append, interactive=False)
        return app, gateway, output

    def decrypt(self, name):
        path = secrets.secret_path(name)
        done = subprocess.run(["age", "-d", "-i", str(self.key), str(path)], capture_output=True, text=True, check=True)
        return done.stdout

    def test_remember_secret_encrypts_in_dotfiles_store_and_never_in_db(self):
        app, gateway, output = self.app([{"content": "ok"}])
        gateway.handle_line("remember secret db-password hunter2-super-secret")
        text = "\n".join(output)
        self.assertIn("Saved secret db-password", text)
        self.assertNotIn("hunter2-super-secret", text)
        path = secrets.secret_path("db-password")
        self.assertTrue(path.is_file())
        self.assertTrue(str(path).startswith(str(self.secrets / "home" / ".config" / "sakura" / "secrets")))
        self.assertNotIn("hunter2-super-secret", path.read_text(errors="replace"))
        self.assertEqual(self.decrypt("db-password"), "hunter2-super-secret")
        self.assertEqual(app.memory.list(), [])
        self.assertNotIn(b"hunter2-super-secret", app.paths.db_path.read_bytes())
        self.assertEqual(secrets.list_secrets(), ["db-password"])
        output.clear()
        gateway.handle_line("secrets")
        listing = "\n".join(output)
        self.assertIn("db-password", listing)
        self.assertNotIn("hunter2-super-secret", listing)
        output.clear()
        gateway.handle_line("forget secret db-password")
        self.assertIn("Deleted secret db-password.", "\n".join(output))
        self.assertFalse(path.exists())
        self.assertEqual(secrets.list_secrets(), [])

    def test_remember_this_as_secret_encrypts_previous_answer(self):
        app, gateway, output = self.app([{"content": "The recovery code is alpha-7 beta-9."}])
        gateway.handle_line("what is the recovery code?")
        output.clear()
        gateway.handle_line('remember this as secret "recovery codes"')
        text = "\n".join(output)
        self.assertIn("Saved secret recovery codes", text)
        self.assertNotIn("alpha-7", text)
        self.assertEqual(self.decrypt("recovery codes"), "The recovery code is alpha-7 beta-9.")
        self.assertEqual(app.memory.list(), [])
        self.assertNotIn(b"alpha-7", app.paths.db_path.read_bytes())

    def test_missing_store_and_bad_names_are_errors(self):
        with self.assertRaises(secrets.SecretError):
            secrets.save_secret("bad name!", "value")
        with mock.patch.dict(os.environ, {"SAKURA_DOTFILES_SECRETS_DIR": str(self.tmp / "nowhere")}):
            with self.assertRaises(secrets.SecretError):
                secrets.save_secret("ok", "value")
        app, gateway, output = self.app([{"content": "ok"}])
        gateway.handle_line("forget secret missing")
        self.assertIn("There is no secret missing.", "\n".join(output))


if __name__ == "__main__":
    unittest.main()
