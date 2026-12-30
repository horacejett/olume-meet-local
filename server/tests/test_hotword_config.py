"""Multi-list hotword config persistence, merging and API tests."""
from pathlib import Path
from types import SimpleNamespace

from flask_jwt_extended import create_access_token
import pytest

from app import create_app
from extensions import db
from models import User
from services.asr_hotwords import load_hotword_entries
from services import hotword_config


@pytest.fixture
def hw_env(monkeypatch, tmp_path):
    cfg_path = tmp_path / "run" / "hotword_lists.json"
    monkeypatch.setenv("HOTWORD_CONFIG_PATH", str(cfg_path))
    monkeypatch.delenv("ASR_HOTWORDS_FILE", raising=False)
    return SimpleNamespace(cfg_path=cfg_path, tmp_path=tmp_path)


def test_unsaved_config_falls_back_to_default_txt(hw_env):
    cfg = hotword_config.get_config()
    assert cfg["saved"] is False
    assert cfg["enabled"] is True
    assert len(cfg["lists"]) == 1
    entries = load_hotword_entries()
    assert any(e.word == "掘进头" for e in entries)


def test_multiple_lists_merge_and_master_switch(hw_env):
    hotword_config.save_config({
        "enabled": True,
        "lists": [
            {"id": "coal", "name": "煤矿", "enabled": True, "content": "掘进头 100\n探放水 90"},
            {"id": "sec", "name": "安全", "enabled": True, "content": "掘进头 80\n三违 95"},
            {"id": "off", "name": "停用表", "enabled": False, "content": "不应出现 100"},
        ],
    })
    entries = load_hotword_entries()
    words = {e.word: e.weight for e in entries}
    assert words["掘进头"] == 100
    assert words["探放水"] == 90 and words["三违"] == 95
    assert "不应出现" not in words

    hotword_config.save_config({
        "enabled": True,
        "lists": [
            {"id": "coal", "name": "煤矿", "enabled": True, "content": "掘进头 100\n探放水 90"},
            {"id": "sec", "name": "安全", "enabled": False, "content": "三违 95"},
        ],
    })
    words = {e.word for e in load_hotword_entries()}
    assert "三违" not in words and "掘进头" in words

    hotword_config.save_config({"enabled": False, "lists": [{"id": "coal", "content": "掘进头 100"}]})
    assert load_hotword_entries() == []


def test_explicit_custom_path_bypasses_lists(hw_env, monkeypatch):
    custom = hw_env.tmp_path / "custom.txt"
    custom.write_text("自定义词 88\n", encoding="utf-8")
    hotword_config.save_config({"enabled": False, "lists": []})
    monkeypatch.setenv("ASR_HOTWORDS_FILE", str(custom))
    assert [(e.word, e.weight) for e in load_hotword_entries()] == [("自定义词", 88)]


def test_hotword_api_roundtrip_and_auth(hw_env):
    app = create_app("production")
    app.config.update(TESTING=True, UPLOAD_DIR=str(hw_env.tmp_path / "uploads"))
    with app.app_context():
        user = User(username="hw-owner", password_hash="x")
        db.session.add(user)
        db.session.commit()
        token = create_access_token(identity=str(user.id))
    client = app.test_client()
    try:
        assert client.get("/api/system/hotwords").status_code == 401
        headers = {"Authorization": f"Bearer {token}"}
        r = client.put("/api/system/hotwords", json={
            "enabled": True,
            "lists": [
                {"name": "表A", "enabled": True, "content": "甲词 80"},
                {"name": "表B", "enabled": True, "content": "乙词 70"},
            ],
        }, headers=headers)
        assert r.status_code == 200
        data = r.get_json()
        assert data["saved"] is True and data["effectiveCount"] == 2
        assert all(item["id"] for item in data["lists"])

        r2 = client.get("/api/system/hotwords", headers=headers)
        assert r2.status_code == 200 and r2.get_json()["effectiveCount"] == 2
        assert hotword_config.hotword_config_path().exists()

        r3 = client.put("/api/system/hotwords", json={
            "enabled": True,
            "lists": [{"name": "去重表", "enabled": True, "content": "掘进头,80\n掘进头,100\n探放水 90"}],
        }, headers=headers)
        assert r3.status_code == 200
        saved_lists = r3.get_json()["lists"]
        assert saved_lists[0]["content"] == "掘进头 100\n探放水 90"

        bad = client.put("/api/system/hotwords", json={"enabled": True, "lists": "bad"}, headers=headers)
        assert bad.status_code == 400
    finally:
        with app.app_context():
            db.session.remove()
            db.drop_all()
