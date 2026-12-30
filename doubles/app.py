"""The web app. Three audiences:

  /, /api/   the whole app: the computer running Doubles and, in "full" mode,
             every device on the same network
  /w/        the view-and-download page the network gets in "view" mode
  /s/<token> whoever has a person's private link, only that person's photos
"""

import io
import ipaddress
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable, Literal
from urllib.parse import urlsplit

import segno
from fastapi import FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from .db import drop_empty_people
from .library import SIZES, BadPhoto, Library, safe_name

STATIC = Path(__file__).parent / "static"
MAX_UPLOAD = 100 * 1024 * 1024
LOCAL_NAMES = {"localhost", "127.0.0.1", "::1"}


class Rename(BaseModel):
    name: str = Field(max_length=80)


class Merge(BaseModel):
    into: int


class Network(BaseModel):
    mode: Literal["full", "view", "off"]


class Move(BaseModel):
    person_id: int | None = None  # None means "someone new"


def _is_loopback(host: str) -> bool:
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or bool(getattr(ip, "ipv4_mapped", None) and ip.ipv4_mapped.is_loopback)


def _is_address(host: str) -> bool:
    """True for IP addresses and .local names, which no website can point at us."""
    if host in LOCAL_NAMES or host.endswith(".local"):
        return True
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def create_app(library: Library, share_base: Callable[[], str], lan: bool) -> FastAPI:
    db = library.db

    @asynccontextmanager
    async def lifespan(_):
        library.start()
        yield
        library.close()

    app = FastAPI(title="Doubles", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def gatekeeper(request: Request, call_next):
        """Decide what a device may reach, based on the network mode.

        The Host and Origin checks stop other websites open in someone's
        browser from reaching the app (DNS rebinding and cross-site posts).
        """
        path = request.url.path
        host = request.url.hostname or ""
        if path.startswith("/w/"):
            if not _is_address(host):
                return JSONResponse({"detail": "Open this page by its address"}, 403)
            mode = network_mode()
            if path == "/w/" and mode == "full":
                return RedirectResponse("/", 302, headers={"Cache-Control": "no-store"})
            if path != "/w/" and mode == "off":
                return JSONResponse({"detail": "Photos aren't being shared right now"}, 403)
        elif not path.startswith(("/s/", "/static/")):
            origin = request.headers.get("origin")
            local = is_host(request)
            # Only the computer running Doubles can change who gets in.
            network = (network_mode() == "full" and _is_address(host)
                       and not (path == "/api/network" and request.method != "GET"))
            same_site = origin is None or urlsplit(origin).netloc == request.headers.get("host")
            allowed = (local or network) and same_site
            if not allowed and path == "/" and _is_address(host):
                return RedirectResponse("/w/", 302, headers={"Cache-Control": "no-store"})
            if not allowed:
                return JSONResponse({"detail": "This isn't available from your device"}, 403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'")
        if path.startswith(("/s/", "/w/", "/api/")):
            response.headers.setdefault("Cache-Control", "no-store")
        else:
            # Pages and scripts must be rechecked, or devices keep running old ones.
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    def is_host(request: Request) -> bool:
        return (request.client is not None and _is_loopback(request.client.host)
                and request.url.hostname in LOCAL_NAMES)

    def network_mode() -> str:
        return library.network_mode() if lan else "off"

    def list_people():
        people: dict = {}
        for f in db.all("SELECT id, photo_id, person_id FROM faces WHERE person_id IS NOT NULL"
                        " ORDER BY quality DESC"):
            people.setdefault(f["person_id"], []).append(f)
        listing = [{"id": p["id"], "name": p["name"], "label": library.person_label(p),
                    "share_url": share_url(p["share_token"]),
                    # Faces are sorted best first, so the first one is the cover.
                    "cover": people[p["id"]][0]["id"],
                    "photo_ids": list(dict.fromkeys(f["photo_id"] for f in people[p["id"]]))}
                   for p in db.all("SELECT * FROM people") if p["id"] in people]
        listing.sort(key=lambda p: (-len(p["photo_ids"]), p["id"]))
        return listing

    def qr_code(url: str):
        buf = io.BytesIO()
        segno.make(url, micro=False).save(buf, kind="svg", scale=5, border=2, dark="#1b2150", light="#fff")
        return Response(buf.getvalue(), media_type="image/svg+xml")

    def person_or_404(person_id: int):
        row = db.one("SELECT * FROM people WHERE id = ?", (person_id,))
        if not row:
            raise HTTPException(404, "That person no longer exists")
        return row

    def guest_or_404(token: str):
        row = db.one("SELECT * FROM people WHERE share_token = ?", (token,))
        if not row:
            raise HTTPException(404, "This link has been turned off")
        return row

    def share_url(token):
        return f"{share_base()}/s/{token}" if token else None

    def photo_file(row, size: str):
        if size == "original":
            path = library.original_path(row["sha256"], row["ext"])
            return FileResponse(path, filename=row["filename"])
        if size not in SIZES:
            raise HTTPException(404)
        return FileResponse(library.root / size / f"{row['sha256']}.jpg",
                            headers={"Cache-Control": "private, max-age=3600"})

    def zip_file(people, name: str):
        path = library.build_zip(people)
        return FileResponse(path, filename=safe_name(name, "photos") + ".zip",
                            background=BackgroundTask(path.unlink, missing_ok=True))

    # ---- pages -----------------------------------------------------------

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/")
    def home():
        return FileResponse(STATIC / "index.html")

    # ---- the app's API -------------------------------------------------------

    @app.get("/api/state")
    def state(request: Request):
        faces: dict = {}
        for f in db.all("SELECT id, photo_id, person_id, ignored, x, y, w, h, quality FROM faces"
                        " ORDER BY quality DESC"):
            faces.setdefault(f["photo_id"], []).append(
                {"id": f["id"], "person_id": f["person_id"], "ignored": bool(f["ignored"]),
                 "box": [f["x"], f["y"], f["w"], f["h"]]})
        photos = [{"id": p["id"], "filename": p["filename"], "status": p["status"],
                   "width": p["width"], "height": p["height"], "faces": faces.get(p["id"], [])}
                  for p in db.all("SELECT * FROM photos ORDER BY COALESCE(taken_at, '9999'), id")]
        return {"people": list_people(), "photos": photos, "lan": lan,
                "network": network_mode(), "network_url": share_base(), "host": is_host(request),
                "pending": sum(p["status"] == "pending" for p in photos),
                "error": library.engine_error}

    @app.post("/api/photos")
    def upload(file: UploadFile):
        data = file.file.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, "Photos can be up to 100 MB each")
        try:
            photo_id, new = library.add(data, file.filename or "photo")
        except BadPhoto as e:
            raise HTTPException(415, str(e)) from e
        return {"id": photo_id, "new": new}

    @app.post("/api/retry")
    def retry():
        library.retry()
        return {}

    @app.delete("/api/photos/{photo_id}")
    def delete_photo(photo_id: int):
        library.delete(photo_id)
        return {}

    @app.get("/api/photos/{photo_id}/{size}")
    def owner_photo(photo_id: int, size: str):
        row = db.one("SELECT * FROM photos WHERE id = ?", (photo_id,))
        if not row:
            raise HTTPException(404)
        return photo_file(row, size)

    @app.get("/api/faces/{face_id}.jpg")
    def face(face_id: int):
        path = library.face_path(face_id)
        if not path.exists():
            raise HTTPException(404)
        return FileResponse(path, headers={"Cache-Control": "private, max-age=3600"})

    @app.patch("/api/people/{person_id}")
    def rename(person_id: int, body: Rename):
        person_or_404(person_id)
        with db.tx() as c:
            c.execute("UPDATE people SET name = ?, confirmed = 1 WHERE id = ?",
                      (body.name.strip(), person_id))
        return {}

    @app.post("/api/people/{person_id}/merge")
    def merge(person_id: int, body: Merge):
        if person_id == body.into:
            raise HTTPException(400, "Pick someone else to merge with")
        gone, kept = person_or_404(person_id), person_or_404(body.into)
        with db.tx() as c:
            c.execute("UPDATE faces SET person_id = ? WHERE person_id = ?", (kept["id"], gone["id"]))
            c.execute("DELETE FROM people WHERE id = ?", (gone["id"],))
            # Keep whatever name and link either of them already had.
            c.execute("UPDATE people SET name = ?, share_token = ?, confirmed = 1 WHERE id = ?",
                      (kept["name"] or gone["name"], kept["share_token"] or gone["share_token"], kept["id"]))
        return {"id": kept["id"]}

    @app.post("/api/faces/{face_id}/move")
    def move(face_id: int, body: Move):
        if body.person_id is not None:
            person_or_404(body.person_id)
        with db.tx() as c:
            target = body.person_id
            if target is None:
                target = c.execute("INSERT INTO people (confirmed) VALUES (1)").lastrowid
            else:
                c.execute("UPDATE people SET confirmed = 1 WHERE id = ?", (target,))
            n = c.execute("UPDATE faces SET person_id = ?, ignored = 0 WHERE id = ?",
                          (target, face_id)).rowcount
            drop_empty_people(c)
        if not n:
            raise HTTPException(404, "That face no longer exists")
        return {"person_id": target}

    @app.post("/api/faces/{face_id}/ignore")
    def ignore(face_id: int):
        with db.tx() as c:
            c.execute("UPDATE faces SET person_id = NULL, ignored = 1 WHERE id = ?", (face_id,))
            drop_empty_people(c)
        return {}

    @app.post("/api/people/{person_id}/ignore")
    def ignore_person(person_id: int):
        with db.tx() as c:
            c.execute("UPDATE faces SET person_id = NULL, ignored = 1 WHERE person_id = ?", (person_id,))
            drop_empty_people(c)
        return {}

    @app.post("/api/people/{person_id}/share")
    def share(person_id: int):
        person_or_404(person_id)
        with db.tx() as c:
            c.execute("UPDATE people SET confirmed = 1, share_token = COALESCE(share_token, ?)"
                      " WHERE id = ?", (secrets.token_urlsafe(16), person_id))
        return {"share_url": share_url(person_or_404(person_id)["share_token"])}

    @app.delete("/api/people/{person_id}/share")
    def unshare(person_id: int):
        with db.tx() as c:
            c.execute("UPDATE people SET share_token = NULL WHERE id = ?", (person_id,))
        return {}

    @app.get("/api/people/{person_id}/qr.svg")
    def qr(person_id: int):
        url = share_url(person_or_404(person_id)["share_token"])
        if not url:
            raise HTTPException(404)
        return qr_code(url)

    @app.put("/api/network")
    def set_network(body: Network):
        db.set_setting("network_mode", body.mode)
        return {}

    @app.get("/api/network/qr.svg")
    def network_qr():
        return qr_code(share_base())

    @app.get("/api/people/{person_id}/zip")
    def person_zip(person_id: int):
        person = person_or_404(person_id)
        return zip_file([person], library.person_label(person))

    @app.get("/api/zip")
    def everyone_zip():
        return zip_file(db.all("SELECT * FROM people ORDER BY id"), "Photos by person")

    # ---- view-only page (the middleware checks it's turned on) ----

    @app.get("/w/")
    def network_page():
        return FileResponse(STATIC / "network.html")

    @app.get("/w/data")
    def network_data(response: Response):
        response.headers["X-Doubles-Mode"] = network_mode()
        return {"people": [{k: p[k] for k in ("id", "label", "cover", "photo_ids")} for p in list_people()],
                "photos": [dict(p) for p in db.all(
                    "SELECT id, filename, width, height FROM photos"
                    " ORDER BY COALESCE(taken_at, '9999'), id")]}

    @app.get("/w/photos/{photo_id}/{size}")
    def network_photo(photo_id: int, size: str):
        return owner_photo(photo_id, size)

    @app.get("/w/faces/{face_id}.jpg")
    def network_face(face_id: int):
        if not db.one("SELECT 1 FROM faces WHERE id = ? AND person_id IS NOT NULL", (face_id,)):
            raise HTTPException(404)
        return face(face_id)

    @app.get("/w/people/{person_id}/zip")
    def network_person_zip(person_id: int):
        return person_zip(person_id)

    @app.get("/w/zip")
    def network_zip():
        return everyone_zip()

    # ---- share links -----------------------------------------------------

    @app.get("/s/{token}")
    def guest_page(token: str):
        # The page itself explains a link that has been turned off.
        return FileResponse(STATIC / "share.html")

    @app.get("/s/{token}/data")
    def guest_data(token: str):
        person = guest_or_404(token)
        return {"name": person["name"],
                "photos": [{"id": p["id"], "filename": p["filename"], "width": p["width"],
                            "height": p["height"]} for p in library.photos_of(person["id"])]}

    @app.get("/s/{token}/zip")
    def guest_zip(token: str):
        person = guest_or_404(token)
        return zip_file([person], library.person_label(person))

    @app.get("/s/{token}/{photo_id}/{size}")
    def guest_photo(token: str, photo_id: int, size: str):
        person = guest_or_404(token)
        row = db.one("SELECT * FROM photos WHERE id = ? AND id IN"
                     " (SELECT photo_id FROM faces WHERE person_id = ?)", (photo_id, person["id"]))
        if not row:
            raise HTTPException(404)
        return photo_file(row, size)

    return app
