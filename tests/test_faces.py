import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import make_app

from sakura import faces


def face(kind: float, other: float = 0.0) -> dict:
    """128 numbers: the same `kind` is the same person."""
    return {"left": 0.1, "numbers": [other + (1.0 if index % 4 == kind else 0.0) for index in range(128)]}


class FacesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.photos = self.tmp / "Pictures"
        self.photos.mkdir()
        self.app = make_app(self.tmp)
        self.addCleanup(self.app.close)
        self.where = faces.database(self.app)
        self.seen: dict[str, list] = {}
        self.asked: list[str] = []

    def put(self, name, *found):
        path = self.photos / name
        path.write_bytes(name.encode())
        self.seen[str(path)] = list(found)
        return path

    def worker(self, folder, photos):
        self.asked += photos
        return {path: self.seen[path] for path in photos}

    def look(self):
        return faces.look(self.where, self.photos, worker=self.worker)

    def test_look_name_find_and_forget(self):
        one, both = self.put("one.jpg", face(0)), self.put("both.jpg", face(0, 0.05), face(1))
        self.put("other.jpg", face(1, 0.05))
        self.put("tree.jpg")
        self.assertEqual({key: value for key, value in self.look().items() if key in ("looked_at", "photos", "faces")}, {"looked_at": 4, "photos": 4, "faces": 4})
        self.assertEqual(stat.S_IMODE(self.where.stat().st_mode), 0o600)
        self.assertEqual([each["photos"] for each in faces.groups(self.where)], [2, 2])
        with self.assertRaisesRegex(faces.FacesError, "2 faces in it"):
            faces.name(self.where, "Asha", both)
        self.assertEqual(faces.name(self.where, "Asha", one)["examples"], 1)
        self.assertEqual(faces.name(self.where, "Bina", both, 2)["looks_like"], "")
        self.assertEqual({Path(path).name for path in faces.photos_of(self.where, "asha")["photos"]}, {"one.jpg", "both.jpg"})
        self.assertEqual({Path(path).name for path in faces.photos_of(self.where, "Bina")["photos"]}, {"other.jpg", "both.jpg"})
        self.assertEqual(faces.groups(self.where), [])
        self.assertEqual(faces.name(self.where, "Chandra", one)["looks_like"], "")  # one example of its own replaces the old name of that face
        faces.forget(self.where, "Bina")
        with self.assertRaisesRegex(faces.FacesError, "nobody is called"):
            faces.photos_of(self.where, "Bina")
        faces.forget(self.where, None)
        self.assertFalse(self.where.exists())

    def test_only_what_is_new_is_looked_at(self):
        one = self.put("one.jpg", face(0))
        self.look()
        self.put("two.jpg", face(0))
        one.unlink()
        self.asked.clear()
        self.assertEqual((self.look()["gone"], [Path(path).name for path in self.asked]), (1, ["two.jpg"]))

    def test_the_model_asks_for_a_name(self):
        self.assertIn("sakura faces look", self.app.executor.execute("media.person", {"person": "Asha"}).error)
        path = self.put("one.jpg", face(0))
        self.look()
        faces.name(self.where, "Asha Rai", path)
        done = self.app.executor.execute("media.person", {"person": "Asha"})
        self.assertEqual((done.status, done.output["name"], done.output["count"]), ("succeeded", "Asha Rai", 1))
        self.assertNotIn("numbers", json.dumps(done.output))

    def test_deleting_everything_takes_faces_along_and_no_export_has_them(self):
        faces_file = self.where
        self.put("one.jpg", face(0))
        self.look()
        self.assertNotIn("faces.db", json.dumps(self.app.data.export_data(), default=str))
        self.app.data.delete("all", apply=True)
        self.assertFalse(faces_file.exists())

    def test_the_program_gets_no_network_and_only_the_photos(self):
        seen = {}

        def run(argv, **more):
            seen.update(argv=argv, given=json.loads(more["input_text"]))
            return mock.Mock(stdout=json.dumps({"path": "/p/a.jpg", "faces": []}) + "\n", stderr="")

        with mock.patch.object(faces, "run_process", run):
            self.assertEqual(faces._worker(Path("/p"), ["/p/a.jpg"]), {"/p/a.jpg": []})
        argv = " ".join(seen["argv"])
        self.assertIn("--unshare-all", argv)
        self.assertNotIn("--share-net", argv)
        self.assertNotIn("--bind", seen["argv"])
        self.assertNotIn(f"--ro-bind {os.path.expanduser('~')} ", argv)
