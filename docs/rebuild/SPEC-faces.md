# Faces in photos

Allowed by the owner on 27 December 2026: local only (`faces.py`, `faces_worker.py`, `faces_cli.py`, `scripts/install-faces.sh`, `tests/test_faces.py`).

- **Nothing happens by itself.** Photos are looked at only by `sakura faces look [FOLDER]`, and nobody has a name until the owner gives one with `sakura faces name`. The jobs worker does not look.
- **What is kept:** for each face 128 numbers and its place in the photo, in `faces.db` next to Sakura's database, mode 0600. It is in no export and no backup. `sakura faces forget NAME` removes a
  name; `sakura faces forget --all` and `sakura data delete all --apply` overwrite and delete the file. It is not encrypted: whoever can read the owner's files can also see the photos.
- **The program** (OpenCV with YuNet, MIT, and SFace, Apache 2.0) is pinned by commit and checksum, lives in an environment of its own, and runs in `bwrap` without a network. It sees the photos, its models and nothing else of the home.
- **The model** has one tool, `media.person`, read-only and for local models only. It gets paths and dates, never the numbers.
- **How sure:** cosine 0.363, the value of its makers. On 30 public photos of six astronauts (28 faces) the highest likeness of two different people was 0.31, so nobody was mixed up. That is a small sample: relatives and children are harder,
  so every answer says that a likeness can be wrong.
- **Not read:** HEIC and raw files, screenshots, and faces under 32 pixels.
