"""Pictures from words. The program that draws is a stand-in here."""

import json
import os
import shutil
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sakura import paint
from support import make_app

LAPTOP = """ggml_vulkan: Found 3 Vulkan devices:
ggml_vulkan: 0 = NVIDIA GeForce RTX 4060 Laptop GPU (NVIDIA) | uma: 0 | rebar: 1 | fp16: 1
ggml_vulkan: 1 = AMD Radeon 780M Graphics (RADV PHOENIX) (radv) | uma: 1 | rebar: 1 | fp16: dot2
ggml_vulkan: 2 = llvmpipe (LLVM 20.1.2, 256 bits) (llvmpipe) | uma: 1 | rebar: 1 | fp16: 1
"""
DESKTOP = LAPTOP.splitlines()[1]


class PaintTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.ran, self.says, self.breaks, self.free = [], LAPTOP, False, 700
        for patch in (mock.patch.dict(os.environ, {"HOME": str(self.home), "XDG_DATA_HOME": str(self.home / "data"), "SAKURA_DATA": str(self.home / "data/sakura")}), mock.patch.object(paint, "run_process", self.program),
                      mock.patch.object(paint, "_free_memory", lambda: 20_000), mock.patch.object(paint.shutil, "which", lambda name, **_: f"/usr/bin/{name}")):
            patch.start()
            self.addCleanup(patch.stop)
        for name in paint.NEEDED:
            (paint.home() / name).parent.mkdir(parents=True, exist_ok=True)
            (paint.home() / name).write_text("x")
        self.app = make_app(self.home)
        self.addCleanup(self.app.close)

    def test_nothing_sexual_is_drawn(self):
        for words in ("a naked woman on a beach", "an erotic painting", "NSFW anime girl"):
            result = self.app.executor.execute("pictures.make", {"words": words}, interactive_approver=lambda _payload: True)
            self.assertIn("nothing sexual", result.error or "", words)
        self.assertEqual([each for each in self.ran if "--list-devices" not in each], [])
        for words in ("a robin with a red breast", "Middlesex in the rain", "a castle without windows"):
            self.assertIsNone(paint.NOT_DRAWN.search(words), words)

    def program(self, argv, **_more):
        done = {"returncode": 0, "stdout": "", "stderr": "", "cancelled": False, "timed_out": False}
        if argv[0] == "nvidia-smi":
            done["stdout"] = f"{self.free}\n"
        elif "--list-devices" in argv:
            done["stderr"] = self.says
        else:
            self.ran.append(argv)
            if self.breaks:
                done.update(returncode=1, stderr="[E] error: the model cannot be read")
            else:
                wide, high = (int(argv[argv.index(each) + 1]) for each in ("-W", "-H"))
                Path(argv[argv.index("/out") - 1], "picture.png").write_bytes(paint.PNG + struct.pack(">I4sII", 13, b"IHDR", wide, high) + b"\0\0\0\x99iTXtparameters\0\0\0\0\0" + f"{argv[argv.index('-p') + 1]}\nCFG scale: 1.0, Seed: {argv[argv.index('--seed') + 1]}, Steps: 8".encode())
        return SimpleNamespace(**done)

    def make(self, actor="user", **args):
        return self.app.executor.execute("pictures.make", {"words": "A tea house on a hill, watercolour", **args}, actor=actor, source="model" if actor == "model" else "cli", ctx=self.app.executor.context())

    def test_a_picture_lands_in_its_folder_and_goes_back(self):
        done = self.make(shape="wide", size="large", number=7)
        self.assertEqual(done.status, "succeeded", done.error)
        self.assertEqual((done.output["width"], done.output["height"], done.output["number"]), (1280, 768, 7))
        made = self.home / "Pictures/Sakura/a-tea-house-on-a-hill.png"
        self.assertEqual(done.output["file"], str(made))
        self.assertTrue(self.make().output["file"].endswith("a-tea-house-on-a-hill-2.png"), "nothing is written over")
        self.app.executor.execute("undo.last", {}, actor="user", source="cli", ctx=self.app.executor.context())
        self.assertEqual([each.name for each in made.parent.iterdir()], [made.name])

    def test_one_of_before_with_something_changed(self):
        self.make(words="A tea house. Seed: 5, by day", shape="tall", size="large", number=7, name="house")
        self.make(words="A cat", number=8, name="cat")
        for like in ("house", "House.png", "~/Pictures/Sakura/house.png"):
            done = self.make(words="A tea house by night", like=like, name="night")
            self.assertEqual((done.output["number"], done.output["width"], done.output["height"]), (7, 768, 1280), done.error)
        os.utime(self.home / "Pictures/Sakura/cat.png", (2e9, 2e9))
        self.assertEqual(self.make(words="A black cat", like="last").output["number"], 8)
        self.assertIn("The newest are: cat", self.make(like="dog").error)
        (self.home / "Pictures/Sakura/photo.png").write_bytes(paint.PNG + b"x" * 40)
        self.assertIn("does not say", self.make(like="photo").error)

    def test_a_figure_looks_the_same_by_its_name(self):
        looks = "a small round teal robot with one orange eye"
        self.app.records.add("figure", "Tiko", fields={"looks": looks + "."})
        drawn = lambda words: (self.make(words=words), self.ran[-1][self.ran[-1].index("-p") + 1])[1]
        self.assertEqual(drawn("Tiko on a beach. Tiko waves with Tiko's arm."), f"{looks}, on a beach. it waves with its arm.")
        self.assertEqual(drawn("A photo of tiko, evening light"), f"A photo of {looks}, evening light")
        self.assertEqual(drawn("A shop sign that says 'Tiko'"), f"A shop sign that says 'Tiko' Tiko is {looks}.")
        self.assertEqual(drawn(f"Tiko, {looks}, on a beach"), f"{looks}, on a beach")
        self.assertEqual(drawn(f"Tiko on a beach, {looks}"), f"{looks}, on a beach")
        self.assertEqual(drawn("Tikometer on a desk"), "Tikometer on a desk")
        asked = self.make(actor="model", words="Tiko in the snow")
        self.assertEqual(asked.status, "approval_required")
        self.assertIn(looks, paint.with_figures(self.app.executor.context(), "Tiko in the snow"))
        self.app.records.close(self.app.records.list("figure")[0]["id"])
        self.assertEqual(drawn("Tiko on a beach"), "Tiko on a beach")

    def test_the_chip_that_shares_the_memory_is_taken_first(self):
        self.assertEqual([(each.name, each.title, each.shares) for each in paint.chips_in(LAPTOP)], [("Vulkan0", "NVIDIA GeForce RTX 4060 Laptop GPU", False), ("Vulkan1", "AMD Radeon 780M Graphics", True)])
        self.make()
        self.assertEqual(self.ran[0][self.ran[0].index("--backend") + 1], "Vulkan1")

    def test_a_card_of_its_own_only_when_it_has_room(self):
        self.says = DESKTOP
        self.assertIn("700 MB free", self.make().error)
        self.free = 7000
        self.assertEqual(self.make().output["chip"], "NVIDIA GeForce RTX 4060 Laptop GPU")
        self.says = ""
        self.assertIn("no graphics chip", self.make().error)
        self.assertEqual(len(self.ran), 1)

    def test_it_sees_no_network_and_no_home_folder(self):
        self.make(words="--help me; a cat, 'MEOW' on its collar")
        argv = self.ran[0]
        self.assertIn("--unshare-all", argv)
        self.assertEqual(argv[-2:], ["-p", "help me; a cat, 'MEOW' on its collar"])
        shown = [argv[at + 1] for at, each in enumerate(argv) if each in ("--bind", "--ro-bind", "--ro-bind-try", "--dev-bind-try")]
        self.assertEqual([each for each in shown if each == str(self.home) or each == "/etc" or each == "/"], [])

    def test_the_model_has_to_ask(self):
        self.assertEqual(self.make(actor="model").status, "approval_required")
        self.assertEqual(self.ran, [])

    def test_what_cannot_be_done_is_said(self):
        self.assertIn("say what", self.make(words=" - ").error)
        self.breaks = True
        self.assertIn("the model cannot be read", self.make().error)
        with mock.patch.object(paint, "_free_memory", lambda: 900):
            self.assertIn("900 MB of memory", self.make().error)
        (paint.home() / "draws.gguf").unlink()
        self.assertIn("install-paint.sh", self.make().error)
        self.assertFalse((self.home / "Pictures").exists())

    def test_a_folder_that_leads_away_is_not_used(self):
        with tempfile.TemporaryDirectory() as away:
            (self.home / "Pictures").symlink_to(away)
            self.assertIn("leads out", self.make().error)

    def test_a_name_is_only_a_name(self):
        self.assertTrue(self.make(name="../../.bashrc").output["file"].endswith("/Pictures/Sakura/bashrc.png"))


@unittest.skipUnless(os.environ.get("SAKURA_PAINT") and shutil.which("bwrap"), "draws for real with SAKURA_PAINT=1")
class RealTests(unittest.TestCase):
    def test_a_real_picture(self):
        with tempfile.TemporaryDirectory() as temp, mock.patch.dict(os.environ, {"HOME": temp, "XDG_DATA_HOME": os.environ["SAKURA_PAINT"]}):
            app = make_app(Path(temp).resolve())
            self.addCleanup(app.close)
            done = app.executor.execute("pictures.make", {"words": "Three red apples in a blue bowl, oil painting", "size": "small"}, actor="user", source="cli", ctx=app.executor.context())
            self.assertEqual(done.status, "succeeded", done.error)
            print(json.dumps({name: done.output[name] for name in ("chip", "seconds", "bytes")}))


if __name__ == "__main__":
    unittest.main()
