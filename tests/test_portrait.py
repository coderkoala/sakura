"""Portraits from the owner's own photos. The trainer, the drawing program and systemd are stand-ins here."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sakura import portrait as p, portrait_cli, portrait_worker, talk
from sakura.capabilities import CapabilityError
from sakura.paint import in_full


class PortraitTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.kept, self.system, self.said, self.active = 20, [], [], 0
        for patch in (mock.patch.dict(os.environ, {"HOME": str(self.home), "XDG_DATA_HOME": str(self.home / "data")}), mock.patch.object(p, "_worker", self.worker), mock.patch.object(p, "missing", lambda: ""),
                      mock.patch.object(p, "run_process", self.program), mock.patch.object(p.time, "sleep", lambda _s: None)):
            patch.start()
            self.addCleanup(patch.stop)
        self.photos = self.home / "photos"
        self.photos.mkdir()

    def worker(self, what, start, end, writes, reads=None):
        if what == "convert":
            end.write_bytes(b"made")
            return {"parts": 450, "unknown": 0}
        for number in range(self.kept):
            (end / f"{number + 1:03}.png").write_bytes(b"x")
        return [{"name": f"{number}.jpg", "kept": f"{number + 1:03}.png", "about": []} for number in range(self.kept)] + [{"name": "a.heic", "kept": "", "about": ["not a picture I can read"]}]

    def program(self, argv, **_more):
        self.system.append(argv)
        if argv[0] == "nvidia-smi":
            return SimpleNamespace(returncode=0, stdout="7600\n", stderr="")
        if "cache_directory" in str(argv) or "bwrap" == argv[0]:
            (p.folder() / "mira/cache/x").write_text("x")
        return SimpleNamespace(returncode=self.active if "is-active" in argv else 0, stdout="", stderr="")

    def new(self, looks="short black hair, round glasses."):
        return p.create("Mira", self.photos, looks, "woman", date(2026, 12, 30))[0]

    def saves(self, *steps, broken=()):
        runs = p.folder() / "mira/runs"
        for step in steps:
            (runs / f"night-step{step:08}.safetensors").write_bytes(b"raw")
            state = runs / f"night-step{step:08}-state"
            state.mkdir()
            if step not in broken:
                (state / "random_states_0.pkl").write_bytes(b"x")

    def test_photos_are_copied_with_a_line_of_text_each(self):
        made = self.new()
        place = p.folder() / "mira"
        self.assertEqual((made["photos"], (place / "set/001.txt").read_text()), (20, "a photo of mirax7 woman, short black hair, round glasses\n"))
        self.assertEqual(p.folder().stat().st_mode & 0o777, 0o700)
        with self.assertRaisesRegex(p.PortraitError, "already"):
            self.new()
        p.forget(made)
        self.assertEqual(p.everything(), [])
        self.kept = 3
        with self.assertRaisesRegex(p.PortraitError, "8 to 80"):
            self.new()
        self.assertFalse(place.exists())

    def test_names_stay_inside_their_folder(self):
        self.assertEqual(p.slug("Mira Rai"), "mira-rai")
        for bad in ("..", "/", "7", "", "x" * 40):
            with self.assertRaises(p.PortraitError):
                p.slug(bad)

    def test_a_night_that_broke_off_keeps_what_is_whole(self):
        made = self.new()
        self.saves(100, 200, 300, broken=(300,))
        self.assertEqual((p.collect(made), p.versions(made), made["steps"], made["use"]), (200, [100, 200], 200, 200))
        self.saves(100)
        self.assertEqual((p.collect(made), p.versions(made), p.load("mira")["steps"]), (100, [100, 200, 300], 300))
        self.assertEqual(p.collect(made), 0)
        self.assertEqual(p.load("mira")["steps"], 300)

    def test_training_pauses_the_language_model_and_brings_it_back(self):
        made, tried = self.new(), []

        def run(argv, log, until, tell):
            tried.append(argv[argv.index("--blocks_to_swap") + 1])
            log.write_text("torch.OutOfMemoryError: CUDA out of memory" if len(tried) == 1 else "")
            if len(tried) == 1:
                return 1
            self.saves(100)
            return 0

        with mock.patch.object(p, "run", run):
            self.assertEqual(p.train(made, 100, 30, self.said.append), 100)
        self.assertEqual(tried, ["20", "26"])
        words = [" ".join(each) for each in self.system if each[0].startswith("system")]
        timer, stop, start = (next(n for n, each in enumerate(words) if each.startswith(begin)) for begin in ("systemd-run", f"systemctl --user stop {p.UNIT_NAME}", f"systemctl --user start {p.UNIT_NAME}"))
        self.assertLess(timer, stop)
        self.assertLess(stop, start)
        self.assertIn("--on-active=35min", words[timer])
        with mock.patch.object(p, "run", run):
            p.train(p.load("mira"), 100, 30, self.said.append)
        self.assertEqual(p.load("mira")["steps"], 200)

    def test_it_comes_back_after_an_error_and_after_ctrl_c(self):
        made = self.new()
        for breaks in (RuntimeError, KeyboardInterrupt):
            self.system.clear()
            with mock.patch.object(p, "run", side_effect=breaks), self.assertRaises((RuntimeError, p.PortraitError, OSError)):
                (p.folder() / "mira/last-night.log").write_text("")
                p.train(made, 100, 30, self.said.append)
            self.assertIn(["systemctl", "--user", "start", p.UNIT_NAME], self.system)

    def test_a_language_model_that_was_off_stays_off(self):
        self.active = 3
        with p.Pause(10, self.said.append):
            pass
        self.assertEqual(len(self.system), 1)

    def test_progress_is_read_from_what_the_trainer_prints(self):
        self.assertEqual(p.progress("steps:   0%|  | 0/600 [00:00<?, ?it/s]\rsteps:  26%|##  | 155/600 [08:24<24:07,  3.25s/it, avr_loss=0.328]\r"), (155, "0.328"))
        self.assertEqual(p.progress("loading"), (0, ""))

    def test_the_trainer_sees_no_network(self):
        for name in ("env/bin/python", "src/x"):
            (p.trainer() / name).parent.mkdir(parents=True, exist_ok=True)
        (p.trainer() / "env/bin/python").write_text("")
        argv = p.sandbox(["x"], self.home / "w", card=True)
        self.assertIn("--unshare-all", argv)
        self.assertEqual([argv[at + 1] for at, each in enumerate(argv) if each == "--bind"], [str(self.home / "w")])

    def drawn(self, words, name="mira"):
        return p.in_words(name, words)

    def test_it_is_drawn_only_when_asked_for_by_name(self):
        made = self.new()
        with self.assertRaisesRegex(p.PortraitError, "no version in use"):
            self.drawn("Mira on a hill")
        self.saves(300)
        p.collect(made)
        words, where = self.drawn("Mira on a hill <lora:other:9>, watercolour")
        self.assertEqual(words, "mirax7 woman, short black hair, round glasses, on a hill , watercolour<lora:300:1.1>")
        self.assertEqual(where, str(p.folder() / "mira/versions"))
        self.assertTrue(self.drawn("on a hill")[0].startswith("A photo of mirax7 woman"))
        for bad in ("Mira naked on a beach", "Mira as a child", "a humiliating picture of Mira"):
            with self.assertRaisesRegex(p.PortraitError, "real person"):
                self.drawn(bad)

    def test_the_question_names_the_portrait_and_a_name_alone_draws_nobody(self):
        self.saves_one()
        ctx = SimpleNamespace(records=None)
        self.assertEqual(in_full(ctx, {"words": "Mira on a hill"}), ("Mira on a hill", ""), "so nobody else who may ask for pictures gets one of her")
        self.assertIn("mirax7", in_full(ctx, {"words": "Mira on a hill", "portrait": "Mira"})[0])
        with self.assertRaisesRegex(CapabilityError, "no portrait 'Bob'"):
            in_full(ctx, {"words": "Bob", "portrait": "Bob"})
        asked = {"capability_id": "pictures.make", "args": {"words": "on a hill", "portrait": "Mira"}, "preview": {"effect": "draw a small picture: on a hill"}}
        self.assertIn("portrait: Mira", talk.approval_words(asked))

    def saves_one(self):
        made = self.new()
        self.saves(300)
        p.collect(made)

    def test_names_of_the_trained_parts(self):
        self.assertEqual(portrait_worker.names("lora_unet_layers_3_attention_to_out_0.alpha"), "diffusion_model.layers.3.attention.out.alpha")
        self.assertEqual(portrait_worker.names("lora_unet_layers_12_feed_forward_w2.lora_up.weight"), "diffusion_model.layers.12.feed_forward.w2.lora_up.weight")
        self.assertEqual(portrait_worker.names("lora_unet_context_refiner_0_x.alpha"), "")

    def command(self, *words, answers=(), terminal=True):
        import argparse

        parser = argparse.ArgumentParser()
        portrait_cli.add_parser(parser.add_subparsers())
        args, out = parser.parse_args(["portrait", *words]), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), mock.patch("builtins.input", side_effect=list(answers)), mock.patch.object(portrait_cli.sys, "stdin", SimpleNamespace(isatty=lambda: terminal)):
            code = args.func(None, args)
        return code, out.getvalue()

    def test_the_command(self):
        new = ("new", "Mira", str(self.photos), "--looks", "short black hair")
        self.assertEqual(self.command(*new, answers=["no"])[0], 1)
        self.assertIn("needs a terminal", self.command(*new, terminal=False)[1])
        self.assertEqual(p.everything(), [])
        code, said = self.command(*new, answers=["yes"])
        self.assertEqual(code, 0, said)
        self.assertIn("no  a.heic", said)
        self.assertEqual(self.command("train", "Mira", answers=["no"])[0], 1)
        self.assertIn("not trained yet", self.command("try", "Mira")[1])
        self.saves(100, 200)
        p.collect(p.load("Mira"))
        self.assertIn("at strength 0.9", self.command("use", "Mira", "--version", "100", "--strength", "0.9")[1])
        self.assertIn("not used", self.command("use", "Mira", "--off")[1])
        self.assertEqual(json.loads(self.command("list", "--json")[1])[0]["steps"], 200)
        self.assertEqual(self.command("forget", "Mira", answers=["yes"])[0], 1)
        self.assertEqual(self.command("forget", "Mira", answers=["mira"])[0], 0)
        self.assertFalse((p.folder() / "mira").exists())


if __name__ == "__main__":
    unittest.main()
