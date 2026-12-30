"""Everything that touches photos on disk, plus the background sorter."""

import hashlib
import io
import logging
import re
import tempfile
import threading
import time
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

from .db import Database, drop_empty_people
from .grouping import DEFAULT_THRESHOLD, Unit, group

register_heif_opener()
log = logging.getLogger("doubles")

FORMATS = {"JPEG": ".jpg", "MPO": ".jpg", "PNG": ".png", "WEBP": ".webp",
           "HEIF": ".heic", "TIFF": ".tif", "BMP": ".bmp"}
SIZES = {"thumb": 480, "view": 2000}


class BadPhoto(ValueError):
    pass


def safe_name(name: str, fallback: str) -> str:
    """Make a name usable as a file or folder on Windows, macOS and Linux."""
    name = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", name).strip(" .")[:100].strip(" .")
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name):
        name = "_" + name
    return name or fallback


def unique_name(name: str, used: set) -> str:
    """Avoid clashes, ignoring case because most desktop file systems do."""
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    candidate, i = name, 2
    while candidate.lower() in used:
        candidate = f"{stem} ({i}){dot}{ext}"
        i += 1
    used.add(candidate.lower())
    return candidate


class Library:
    def __init__(self, root: Path, engine_factory, threshold: float = DEFAULT_THRESHOLD):
        self.root = root
        for sub in ("originals", "thumb", "view", "faces", "tmp"):
            (root / sub).mkdir(parents=True, exist_ok=True)
        for stale in (root / "tmp").iterdir():
            stale.unlink()
        self.db = Database(root / "doubles.db")
        self.threshold = threshold
        self.engine_error: str | None = None
        self._engine_factory = engine_factory
        self._wake = threading.Event()
        self._stop = False
        self._thread = threading.Thread(target=self._run, daemon=True)

    # ---- lifecycle -------------------------------------------------------

    def start(self):
        self._thread.start()

    def close(self):
        self._stop = True
        self._wake.set()
        if self._thread.is_alive():
            self._thread.join(timeout=30)
        self.db.close()

    def retry(self):
        self._wake.set()

    def network_mode(self) -> str:
        """What other devices may do: "full", "view" or "off"."""
        # Respect sharing having been turned off in an earlier version.
        default = "off" if self.db.setting("network_open", "1") == "0" else "full"
        return self.db.setting("network_mode", default)

    # ---- adding and removing --------------------------------------------

    def add(self, data: bytes, filename: str) -> tuple[int, bool]:
        """Store a photo. Returns its id and whether it was new."""
        digest = hashlib.sha256(data).hexdigest()
        if row := self.db.one("SELECT id FROM photos WHERE sha256 = ?", (digest,)):
            return row["id"], False
        try:
            with Image.open(io.BytesIO(data)) as im:
                ext = FORMATS.get(im.format)
                if not ext:
                    raise BadPhoto("This file type isn't supported")
                exif = im.getexif()
                taken = exif.get_ifd(0x8769).get(0x9003) or exif.get(0x0132)
                upright = ImageOps.exif_transpose(im).convert("RGB")
        except BadPhoto:
            raise
        except Exception as e:
            raise BadPhoto("This file couldn't be read as a photo") from e

        self.original_path(digest, ext).write_bytes(data)
        for size, side in SIZES.items():
            copy = upright.copy()
            copy.thumbnail((side, side), Image.Resampling.LANCZOS)
            copy.save(self.root / size / f"{digest}.jpg", quality=86)
        with self.db.tx() as c:
            cur = c.execute(
                "INSERT OR IGNORE INTO photos (sha256, filename, ext, width, height, taken_at)"
                " VALUES (?,?,?,?,?,?)",
                (digest, Path(filename.replace("\\", "/")).name or "photo" + ext, ext,
                 upright.width, upright.height, str(taken).strip("\x00 ") if taken else None))
            row = c.execute("SELECT id FROM photos WHERE sha256 = ?", (digest,)).fetchone()
        self._wake.set()
        return row["id"], cur.rowcount == 1

    def delete(self, photo_id: int):
        with self.db.tx() as c:
            row = c.execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
            if not row:
                return
            faces = c.execute("SELECT id FROM faces WHERE photo_id = ?", (photo_id,)).fetchall()
            c.execute("DELETE FROM photos WHERE id = ?", (photo_id,))
            drop_empty_people(c)
        self.original_path(row["sha256"], row["ext"]).unlink(missing_ok=True)
        for size in SIZES:
            (self.root / size / f"{row['sha256']}.jpg").unlink(missing_ok=True)
        for f in faces:
            self.face_path(f["id"]).unlink(missing_ok=True)

    def original_path(self, digest, ext) -> Path:
        return self.root / "originals" / (digest + ext)

    def face_path(self, face_id: int) -> Path:
        return self.root / "faces" / f"{face_id}.jpg"

    # ---- background sorting ---------------------------------------------

    def _run(self):
        engine = None
        # Catch faces that were found but not grouped before a shutdown.
        needs_grouping = True
        while not self._stop:
            row = self.db.one("SELECT * FROM photos WHERE status = 'pending' ORDER BY id LIMIT 1")
            if row is None:
                if needs_grouping:
                    try:
                        self.regroup()
                    except Exception:
                        log.exception("Grouping failed")
                    needs_grouping = False
                    continue
                self._wake.wait()
                self._wake.clear()
                continue
            if engine is None:
                try:
                    engine = self._engine_factory()
                    self.engine_error = None
                except Exception as e:
                    log.error("Face models unavailable: %s", e)
                    self.engine_error = str(e)
                    self._wake.clear()
                    self._wake.wait(timeout=30)
                    continue
            try:
                self._scan(engine, row)
                needs_grouping = True
            except Exception:
                log.exception("Could not scan %s", row["filename"])
                with self.db.tx() as c:
                    c.execute("UPDATE photos SET status = 'failed' WHERE id = ?", (row["id"],))

    def _scan(self, engine, row):
        with Image.open(self.original_path(row["sha256"], row["ext"])) as im:
            upright = ImageOps.exif_transpose(im).convert("RGB")
        faces = engine.find_faces(np.asarray(upright))
        with self.db.tx() as c:
            # The photo may have been deleted while it was being scanned.
            if not c.execute("SELECT 1 FROM photos WHERE id = ?", (row["id"],)).fetchone():
                return
            for f in faces:
                face_id = c.execute(
                    "INSERT INTO faces (photo_id, x, y, w, h, quality, embedding)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (row["id"], *f.box, f.quality, f.embedding.astype(np.float32).tobytes()),
                ).lastrowid
                self._save_face(upright, f.box, face_id)
            c.execute("UPDATE photos SET status = 'done' WHERE id = ?", (row["id"],))

    def _save_face(self, image, box, face_id):
        x, y, w, h = box[0] * image.width, box[1] * image.height, box[2] * image.width, box[3] * image.height
        # A square around the face, slid inwards so it stays within the photo.
        side = min(max(w, h) * 1.5, image.width, image.height)
        left = min(max(x + w / 2 - side / 2, 0), image.width - side)
        top = min(max(y + h / 2 - side / 2, 0), image.height - side)
        square = tuple(round(v) for v in (left, top, left + side, top + side))
        image.crop(square).resize((240, 240), Image.Resampling.LANCZOS).save(
            self.face_path(face_id), quality=88)

    def regroup(self):
        """Place every unsorted face, and join unconfirmed people that match."""
        with self.db.tx() as c:
            rows = c.execute(
                "SELECT f.id, f.photo_id, f.person_id, f.embedding, p.confirmed FROM faces f"
                " LEFT JOIN people p ON p.id = f.person_id WHERE f.ignored = 0 ORDER BY f.id"
            ).fetchall()
            if all(r["person_id"] is not None for r in rows):
                return
            buckets: dict = {}
            for r in rows:
                key = ("p", r["person_id"]) if r["person_id"] is not None else ("f", r["id"])
                buckets.setdefault(key, []).append(r)
            keyed = list(buckets.values())
            units = [Unit(np.stack([np.frombuffer(r["embedding"], np.float32) for r in b]),
                          {r["photo_id"] for r in b}, b[0]["person_id"], bool(b[0]["confirmed"]))
                     for b in keyed]
            for members in group(units, self.threshold):
                existing = [units[i] for i in members if units[i].person_id is not None]
                existing.sort(key=lambda u: (not u.confirmed, u.person_id))
                target = existing[0].person_id if existing else c.execute(
                    "INSERT INTO people DEFAULT VALUES").lastrowid
                ids = [(target, r["id"]) for i in members for r in keyed[i]
                       if r["person_id"] != target]
                c.executemany("UPDATE faces SET person_id = ? WHERE id = ?", ids)
            drop_empty_people(c)

    # ---- export ----------------------------------------------------------

    def person_label(self, person) -> str:
        return person["name"] or f"Person {person['id']}"

    def photos_of(self, person_id: int):
        return self.db.all(
            "SELECT * FROM photos WHERE id IN (SELECT photo_id FROM faces WHERE person_id = ?)"
            " ORDER BY COALESCE(taken_at, '9999'), id", (person_id,))

    def build_zip(self, people) -> Path:
        """Write a ZIP of originals; several people get one folder each."""
        # Cancelled downloads can leave their ZIP behind.
        for old in (self.root / "tmp").glob("*.zip"):
            try:
                if time.time() - old.stat().st_mtime > 6 * 3600:
                    old.unlink()
            except OSError:
                pass  # still being sent, or already gone
        folders: set = set()
        out = tempfile.NamedTemporaryFile(dir=self.root / "tmp", suffix=".zip", delete=False)
        try:
            # Photos are already compressed, so just store them.
            with out, zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
                for person in people:
                    label = safe_name(self.person_label(person), f"Person {person['id']}")
                    prefix = unique_name(label, folders) + "/"
                    used: set = set()
                    for p in self.photos_of(person["id"]):
                        path = self.original_path(p["sha256"], p["ext"])
                        if path.exists():
                            name = safe_name(p["filename"], f"photo-{p['id']}{p['ext']}")
                            z.write(path, prefix + unique_name(name, used))
        except BaseException:
            Path(out.name).unlink(missing_ok=True)
            raise
        return Path(out.name)
