"""Uses a stand-in face finder: each coloured square in a photo is a 'person'."""

import io
import time
import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from doubles.app import create_app
from doubles.grouping import Unit, group
from doubles.library import Library, safe_name, unique_name
from doubles.vision import Face

COLOURS = {"ana": (220, 0, 0), "ben": (0, 200, 0), "cy": (0, 0, 220)}
_rng = np.random.default_rng(0)


class FakeEngine:
    def find_faces(self, rgb):
        out = []
        for slot in range(3):
            pixel = rgb[50, 50 + slot * 100].astype(float)
            if pixel.max() < 150 or pixel.min() > 150:
                continue
            vec = np.zeros(16, np.float32)
            vec[int(pixel.argmax())] = 1
            vec += _rng.normal(0, 0.05, 16).astype(np.float32)
            out.append(Face((slot / 3, 0, 1 / 3, 1), 0.9, vec / np.linalg.norm(vec)))
        return out


_n = 0


def photo(*who):
    global _n
    _n += 1
    im = Image.new("RGB", (300, 100), (255, 255, 255))
    for i, name in enumerate(who):
        im.paste(COLOURS[name], (i * 100, 0, i * 100 + 100, 100))
    im.putpixel((299, 99), (_n % 256, 0, 0))  # keep every file unique
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def client(tmp_path):
    app = create_app(Library(tmp_path, FakeEngine), lambda: "http://192.168.1.5:8000", True)
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 5000)) as c:
        c.guest = TestClient(app, base_url="http://192.168.1.5", client=("192.168.1.9", 5000))
        yield c


def add(client, *photos, name="IMG_1.png"):
    for data in photos:
        assert client.post("/api/photos", files={"file": (name, data)}).status_code == 200
    return settle(client)


def settle(client):
    for _ in range(200):
        s = client.get("/api/state").json()
        if not s["pending"] and all(f["person_id"] or f["ignored"] for p in s["photos"] for f in p["faces"]):
            return s
        time.sleep(0.02)
    raise AssertionError("never finished sorting")


def test_sorts_and_exports(client):
    s = add(client, photo("ana", "ben"), photo("ana"), photo("ben", "ana"), photo("cy"), photo())
    assert [len(p["photo_ids"]) for p in s["people"]] == [3, 2, 1]
    ana = s["people"][0]["id"]
    client.patch(f"/api/people/{ana}", json={"name": "Ana / Mia"})
    names = zipfile.ZipFile(io.BytesIO(client.get("/api/zip").content)).namelist()
    assert len(names) == 6
    assert {"Ana _ Mia/IMG_1.png", "Ana _ Mia/IMG_1 (2).png", "Ana _ Mia/IMG_1 (3).png"} <= set(names)


def test_later_photos_join_named_people(client):
    s = add(client, photo("ana"), photo("ben"))
    pid = s["people"][0]["id"]
    client.patch(f"/api/people/{pid}", json={"name": "First"})
    s = add(client, photo("ana"), photo("ben"))
    assert len(s["people"]) == 2
    assert next(p for p in s["people"] if p["id"] == pid)["name"] == "First"


def test_repeat_and_bad_uploads(client):
    data = photo("ana")
    assert client.post("/api/photos", files={"file": ("a.png", data)}).json()["new"]
    assert not client.post("/api/photos", files={"file": ("b.png", data)}).json()["new"]
    assert client.post("/api/photos", files={"file": ("a.jpg", b"nope")}).status_code == 415


def test_corrections_stick(client):
    s = add(client, photo("ana"), photo("ana"))
    face = s["photos"][0]["faces"][0]["id"]
    new = client.post(f"/api/faces/{face}/move", json={"person_id": None}).json()["person_id"]
    client.patch(f"/api/people/{s['people'][0]['id']}", json={"name": "Ana"})
    s = add(client, photo("ben"))
    assert len(s["people"]) == 3
    kept = client.post(f"/api/people/{new}/merge", json={"into": s["people"][0]["id"]
                       if s["people"][0]["id"] != new else s["people"][1]["id"]})
    assert kept.status_code == 200
    assert len(client.get("/api/state").json()["people"]) == 2
    client.post(f"/api/faces/{face}/ignore")
    s = add(client, photo("cy"))
    assert next(f for p in s["photos"] for f in p["faces"] if f["id"] == face)["ignored"]


def test_guest_sees_only_their_photos(client):
    s = add(client, photo("ana"), photo("ana"), photo("ben"))
    ana, ben = s["people"]
    token = client.post(f"/api/people/{ana['id']}/share").json()["share_url"].split("/s/")[1]
    guest = client.guest
    assert guest.get(f"/s/{token}").status_code == 200
    assert {p["id"] for p in guest.get(f"/s/{token}/data").json()["photos"]} == set(ana["photo_ids"])
    assert guest.get(f"/s/{token}/{ana['photo_ids'][0]}/original").status_code == 200
    assert guest.get(f"/s/{token}/{ben['photo_ids'][0]}/original").status_code == 404
    assert len(zipfile.ZipFile(io.BytesIO(guest.get(f"/s/{token}/zip").content)).namelist()) == 2
    client.delete(f"/api/people/{ana['id']}/share")
    assert guest.get(f"/s/{token}/data").status_code == 404


def test_anyone_on_network_can_use_the_app(client):
    g = client.guest
    assert g.get("/", follow_redirects=False).status_code == 200
    s = add(g, photo("ana"), photo("ben"))
    assert s["network"] == "full" and not s["host"]
    a, b = (p["id"] for p in s["people"])
    origin = {"origin": "http://192.168.1.5"}
    assert g.patch(f"/api/people/{a}", json={"name": "Ana"}, headers=origin).status_code == 200
    assert client.get("/api/state").json()["people"][0]["name"] == "Ana"
    assert g.post(f"/api/people/{b}/merge", json={"into": a}).status_code == 200
    assert g.delete(f"/api/photos/{s['photos'][0]['id']}").status_code == 200
    assert g.get("/api/zip").status_code == 200
    # Who gets in is decided on the computer running Doubles.
    assert g.put("/api/network", json={"mode": "off"}).status_code == 403
    # Other websites still can't reach in through a visitor's browser.
    assert g.get("/api/state", headers={"host": "evil.example"}).status_code == 403
    assert g.post("/api/retry", headers={"origin": "http://evil.example"}).status_code == 403


def test_pages_are_not_served_stale(client):
    for path in ("/", "/static/app.js"):
        assert client.get(path).headers["cache-control"] == "no-cache"


def test_upgrade_keeps_sharing_off(client, tmp_path):
    lib = Library(tmp_path / "old", FakeEngine)
    lib.db.set_setting("network_open", "0")
    assert lib.network_mode() == "off"
    lib.close()


def test_view_only_mode_hides_the_app(client):
    client.put("/api/network", json={"mode": "view"})
    assert client.guest.get("/", follow_redirects=False).headers["location"] == "/w/"
    for path in ("/api/state", "/api/zip", "/api/network/qr.svg"):
        assert client.guest.get(path).status_code == 403
    assert client.get("/api/state", headers={"host": "evil.example"}).status_code == 403
    assert client.post("/api/retry", headers={"origin": "http://evil.example"}).status_code == 403
    assert client.post("/api/retry", headers={"origin": "http://localhost"}).status_code == 200


def test_view_only_mode_can_download_but_not_change(client):
    client.put("/api/network", json={"mode": "view"})
    s = add(client, photo("ana"), photo("ana", "ben"), photo())
    pid, photo_id = s["people"][0]["id"], s["photos"][0]["id"]
    client.post(f"/api/people/{pid}/share")
    g = client.guest
    data = g.get("/w/data")
    assert len(data.json()["photos"]) == 3 and "share_url" not in data.text
    paths = ["/w/data", f"/w/photos/{photo_id}/original", f"/w/faces/{s['people'][0]['cover']}.jpg",
             f"/w/people/{pid}/zip", "/w/zip"]
    assert all(g.get(p).status_code == 200 for p in paths)
    # Browsing only: every change is refused, including turning sharing on.
    assert g.delete(f"/api/photos/{photo_id}").status_code == 403
    assert g.patch(f"/api/people/{pid}", json={"name": "x"}).status_code == 403
    assert g.put("/api/network", json={"mode": "full"}).status_code == 403
    assert g.get("/w/data", headers={"host": "evil.example"}).status_code == 403

    client.put("/api/network", json={"mode": "off"})
    assert all(g.get(p).status_code == 403 for p in paths)
    assert g.get("/w/").status_code == 200  # the page explains that sharing is off
    assert g.get("/api/state").status_code == 403
    assert client.get("/api/state").json()["network"] == "off"


def test_private_mode_never_opens(tmp_path):
    app = create_app(Library(tmp_path, FakeEngine), lambda: "http://localhost:8000", False)
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 5000)) as c:
        c.put("/api/network", json={"mode": "full"})
        assert c.get("/w/data").status_code == 403
        other = TestClient(app, base_url="http://192.168.1.5", client=("192.168.1.9", 5000))
        assert other.get("/api/state").status_code == 403


def test_delete_photo_cleans_up(client, tmp_path):
    s = add(client, photo("ana"))
    client.delete(f"/api/photos/{s['photos'][0]['id']}")
    s = client.get("/api/state").json()
    assert s["people"] == [] and s["photos"] == []
    assert not list((tmp_path / "originals").iterdir()) and not list((tmp_path / "faces").iterdir())


def _unit(vec, photo, **kw):
    v = np.array([vec], np.float32)
    return Unit(v / np.linalg.norm(v), {photo}, **kw)


def test_grouping_rules():
    same = [1.0, 0.0]
    assert group([]) == []
    assert len(group([_unit(same, 1), _unit(same, 2), _unit([0, 1], 3)])) == 2
    assert len(group([_unit(same, 1), _unit(same, 1)])) == 2  # same photo
    assert len(group([_unit(same, 1, person_id=1, confirmed=True),
                      _unit(same, 2, person_id=2, confirmed=True)])) == 2
    # A third face can't bridge two faces from one photo.
    assert len(group([_unit(same, 1), _unit(same, 1), _unit(same, 2)])) == 2


def test_grouping_recovers_noisy_people():
    rng = np.random.default_rng(1)
    centres = rng.normal(size=(20, 128))
    truth = rng.integers(0, 20, 400)
    units = [_unit(centres[t] + rng.normal(0, 0.8, 128), i) for i, t in enumerate(truth)]
    groups = group(units)
    assert len(groups) == 20
    assert all(len({truth[i] for i in g}) == 1 for g in groups)


def test_file_names():
    assert safe_name("../../etc", "x") == "_.._etc"
    assert safe_name("CON", "x") == "_CON"
    assert safe_name(" . ", "x") == "x"
    used = set()
    assert [unique_name("A.jpg", used), unique_name("a.jpg", used)] == ["A.jpg", "a (2).jpg"]
