import io

from flask_jwt_extended import create_access_token
import pytest

from app import create_app
from extensions import db
from models import User


@pytest.fixture
def brand_client(tmp_path, monkeypatch):
    upload_dir = tmp_path / "uploads"
    monkeypatch.setenv("BRAND_SETTINGS_PATH", str(tmp_path / "brand.json"))
    app = create_app("production")
    app.config.update(TESTING=True, UPLOAD_DIR=str(upload_dir))
    with app.app_context():
        user = User(username="brand_owner", password_hash="x")
        db.session.add(user)
        db.session.commit()
        token = create_access_token(identity=str(user.id))
    client = app.test_client()
    client.environ_base["HTTP_AUTHORIZATION"] = "Bearer " + token
    yield client, app.test_client()
    with app.app_context():
        db.session.remove()
        db.drop_all()


def _png_bytes() -> bytes:
    return b"\x89PNG\r\n\x1a\n" + b"\x00" * 128


def test_brand_defaults_and_public_endpoints(brand_client):
    auth_client, public_client = brand_client
    data = public_client.get("/api/system/brand").get_json()
    assert data["customerName"] == "" and data["displayTitle"] == "智能会议助手" and data["logoUrl"] == ""
    assert public_client.get("/api/system/logo").status_code == 404
    assert public_client.put("/api/system/brand", json={"customerName": "某某矿业"}).status_code == 401

    updated = auth_client.put("/api/system/brand", json={"customerName": "某某矿业集团"})
    assert updated.status_code == 200
    body = updated.get_json()
    assert body["displayTitle"] == "某某矿业集团 · 智能会议助手"
    assert public_client.get("/api/system/brand").get_json()["displayTitle"] == body["displayTitle"]

    reset = auth_client.put("/api/system/brand", json={"customerName": ""})
    assert reset.get_json()["displayTitle"] == "智能会议助手"
    assert auth_client.put("/api/system/brand", json={"customerName": "a\nb"}).status_code == 400
    assert auth_client.put("/api/system/brand", json={"customerName": "x" * 61}).status_code == 400


def test_logo_upload_validation_and_replacement(brand_client):
    auth_client, public_client = brand_client
    bad = auth_client.post("/api/system/logo", data={"logo": (io.BytesIO(b"hello"), "logo.txt")})
    assert bad.status_code == 400
    spoofed = auth_client.post("/api/system/logo", data={"logo": (io.BytesIO(b"not a png"), "logo.png")})
    assert spoofed.status_code == 400
    oversized = auth_client.post(
        "/api/system/logo",
        data={"logo": (io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"0" * (2 * 1024 * 1024)), "big.png")},
    )
    assert oversized.status_code == 400

    png = _png_bytes()
    saved = auth_client.post("/api/system/logo", data={"logo": (io.BytesIO(png), "brand.png")})
    assert saved.status_code == 200
    url = saved.get_json()["logoUrl"]
    assert url.startswith("/api/system/logo?v=")
    fetched = public_client.get(url)
    assert fetched.status_code == 200 and fetched.data == png and fetched.mimetype == "image/png"

    jpg_bytes = b"\xff\xd8\xff\xe0" + b"j" * 64
    saved_jpg = auth_client.post("/api/system/logo", data={"logo": (io.BytesIO(jpg_bytes), "brand.jpg")})
    assert saved_jpg.status_code == 200
    new_url = saved_jpg.get_json()["logoUrl"]
    assert public_client.get(new_url).data == jpg_bytes
    brand_dir = public_client.application.config["UPLOAD_DIR"] + "/branding"
    import os
    files = os.listdir(brand_dir)
    assert files == ["logo.jpg"], files
