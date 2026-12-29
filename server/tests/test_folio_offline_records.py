from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

from flask_jwt_extended import create_access_token


SERVER_ROOT = Path(__file__).resolve().parents[1]
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))


class FolioOfflineRecordRouteTests(unittest.TestCase):
    def setUp(self):
        self._temp_dir = tempfile.TemporaryDirectory()
        os.environ["SECRET_KEY"] = "test-secret"
        os.environ["JWT_SECRET_KEY"] = "test-jwt-secret"
        os.environ["SQLITE_DB_PATH"] = str(Path(self._temp_dir.name) / "folio-records.db")

        from app import create_app
        from extensions import db
        from models.meeting import Meeting
        from models.user import User

        self.db = db
        self.app = create_app()
        self.ctx = self.app.app_context()
        self.ctx.push()
        self.db.drop_all()
        self.db.create_all()

        self.user = User(username="folio-owner", password_hash="hash")
        self.other_user = User(username="folio-other", password_hash="hash")
        self.db.session.add_all([self.user, self.other_user])
        self.db.session.commit()

        self.meeting = Meeting(user_id=self.user.id, title="Folio 同步会议")
        self.db.session.add(self.meeting)
        self.db.session.commit()

        self.client = self.app.test_client()

    def tearDown(self):
        self.db.session.remove()
        self.db.drop_all()
        self.ctx.pop()
        self._temp_dir.cleanup()

    def _headers_for(self, user):
        with self.app.app_context():
            token = create_access_token(identity=str(user.id))
        return {"Authorization": f"Bearer {token}"}

    def test_record_lifecycle_is_scoped_to_the_current_user(self):
        owner_headers = self._headers_for(self.user)
        response = self.client.post(
            "/api/meetings/folio/records",
            headers=owner_headers,
            json={
                "deviceId": "folio-card-1",
                "fileName": "20260728195900.wav",
                "fileSize": 1234,
                "status": "SYNCING",
            },
        )
        self.assertEqual(response.status_code, 201)
        created = response.get_json()
        self.assertEqual(created["status"], "SYNCING")
        self.assertEqual(created["fileSize"], 1234)

        response = self.client.post(
            "/api/meetings/folio/records",
            headers=owner_headers,
            json={
                "deviceId": "folio-card-1",
                "fileName": "20260728195900.wav",
                "status": "TRANSCRIBED",
                "meetingId": f"m_{self.meeting.id}",
            },
        )
        self.assertEqual(response.status_code, 201)
        updated = response.get_json()
        self.assertEqual(updated["id"], created["id"])
        self.assertEqual(updated["meetingId"], f"m_{self.meeting.id}")
        self.assertIsNotNone(updated["syncedAt"])

        response = self.client.get(
            "/api/meetings/folio/records?deviceId=folio-card-1",
            headers=owner_headers,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), [updated])

        other_headers = self._headers_for(self.other_user)
        response = self.client.get(
            "/api/meetings/folio/records?deviceId=folio-card-1",
            headers=other_headers,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), [])
        response = self.client.patch(
            f"/api/meetings/folio/records/{created['id']}",
            headers=other_headers,
            json={"status": "FAILED"},
        )
        self.assertEqual(response.status_code, 404)

        response = self.client.delete(
            f"/api/meetings/folio/records/{created['id']}",
            headers=owner_headers,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"ok": True})

    def test_invalid_payloads_are_rejected(self):
        headers = self._headers_for(self.user)
        response = self.client.post(
            "/api/meetings/folio/records",
            headers=headers,
            json={"deviceId": "folio-card-1"},
        )
        self.assertEqual(response.status_code, 400)

        response = self.client.post(
            "/api/meetings/folio/records",
            headers=headers,
            json={
                "deviceId": "folio-card-1",
                "fileName": "record.wav",
                "status": "UNKNOWN",
            },
        )
        self.assertEqual(response.status_code, 400)


    def test_same_file_name_with_different_size_gets_separate_records(self):
        headers = self._headers_for(self.user)
        first = self.client.post(
            "/api/meetings/folio/records",
            headers=headers,
            json={
                "deviceId": "folio-card-1",
                "fileName": "202609",
                "fileSize": 225587,
                "fileIndex": 0,
                "status": "FAILED",
                "errorMessage": "Folio 文件下载超时：设备长时间无数据返回",
            },
        )
        self.assertEqual(first.status_code, 201)
        second = self.client.post(
            "/api/meetings/folio/records",
            headers=headers,
            json={
                "deviceId": "folio-card-1",
                "fileName": "202609",
                "fileSize": 2285896,
                "fileIndex": 4,
                "status": "SYNCING",
            },
        )
        self.assertEqual(second.status_code, 201)
        self.assertNotEqual(first.get_json()["id"], second.get_json()["id"])

        listed = self.client.get(
            "/api/meetings/folio/records?deviceId=folio-card-1",
            headers=headers,
        )
        self.assertEqual(listed.status_code, 200)
        identities = {(row["fileName"], row["fileSize"], row["fileIndex"], row["status"]) for row in listed.get_json()}
        self.assertIn(("202609", 225587, 0, "FAILED"), identities)
        self.assertIn(("202609", 2285896, 4, "SYNCING"), identities)


if __name__ == "__main__":
    unittest.main()
