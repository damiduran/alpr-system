"""Phase 2.11 Automated Tests: ALPR Unified Roles (COMMITTEE / MANAGER / ADMIN) & Fail-Closed Identity Sync."""

import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from alpr_data.db_manager import DBManager
import alpr_web.app as web_app


class TestALPRIdentitySyncAPI(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.test_db_path = str(Path(self.tmp_dir.name) / "test_identity_sync.db")
        self.orig_token = os.environ.get("EVERGRAND_IDENTITY_SYNC_TOKEN")
        self.orig_admins = os.environ.get("ALLOWED_ADMIN_EMAILS")
        self.orig_db = web_app.db

        os.environ["ALLOWED_ADMIN_EMAILS"] = "damiduran@gmail.com"
        os.environ["EVERGRAND_IDENTITY_SYNC_TOKEN"] = "super-secret-sync-token-2026"

        self.db = DBManager(db_path=self.test_db_path)
        web_app.db = self.db
        web_app.app.config["TESTING"] = True
        self.client = web_app.app.test_client()

    def tearDown(self):
        web_app.db = self.orig_db
        if self.orig_token is None:
            os.environ.pop("EVERGRAND_IDENTITY_SYNC_TOKEN", None)
        else:
            os.environ["EVERGRAND_IDENTITY_SYNC_TOKEN"] = self.orig_token
        if self.orig_admins is None:
            os.environ.pop("ALLOWED_ADMIN_EMAILS", None)
        else:
            os.environ["ALLOWED_ADMIN_EMAILS"] = self.orig_admins
        self.tmp_dir.cleanup()

    def _auth_headers(self, token="super-secret-sync-token-2026"):
        return {"Authorization": f"Bearer {token}"}

    def test_legacy_lowercase_roles_migrate_to_unified_roles(self):
        legacy_path = str(Path(self.tmp_dir.name) / "legacy_alpr.db")
        with closing(sqlite3.connect(legacy_path)) as conn:
            conn.execute("""
            CREATE TABLE authorized_emails (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT UNIQUE NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('viewer', 'manager', 'admin')),
                telegram_id TEXT,
                added_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
            """)
            conn.execute("""
            INSERT INTO authorized_emails (email, role, telegram_id) VALUES
                ('damiduran@gmail.com', 'admin', '111111'),
                ('admin@evergrand.info', 'manager', '222222'),
                ('oldviewer@gmail.com', 'viewer', '333333');
            """)
            conn.commit()

        migrated_db = DBManager(db_path=legacy_path)
        self.assertEqual(migrated_db.get_email_role("damiduran@gmail.com"), "ADMIN")
        self.assertEqual(migrated_db.get_email_role("admin@evergrand.info"), "MANAGER")
        self.assertEqual(migrated_db.get_email_role("oldviewer@gmail.com"), "COMMITTEE")
        self.assertTrue(migrated_db.is_telegram_id_authorized("333333"))
        self.assertTrue(migrated_db.upsert_authorized_email("newcomm@gmail.com", "COMMITTEE", telegram_id="444444"))

    def test_fail_closed_when_token_unconfigured(self):
        os.environ.pop("EVERGRAND_IDENTITY_SYNC_TOKEN", None)
        res = self.client.get("/api/internal/identity-sync", headers=self._auth_headers())
        self.assertEqual(res.status_code, 503)

    def test_rejects_missing_or_wrong_bearer_token(self):
        self.assertEqual(self.client.get("/api/internal/identity-sync").status_code, 401)
        self.assertEqual(
            self.client.post(
                "/api/internal/identity-sync",
                json={"action": "upsert", "email": "x@gmail.com", "role": "COMMITTEE"},
                headers=self._auth_headers("wrong-token"),
            ).status_code,
            401,
        )

    def test_upsert_accepts_canonical_roles_directly_without_mapping(self):
        res = self.client.post(
            "/api/internal/identity-sync",
            json={
                "action": "upsert",
                "email": "committee1@gmail.com",
                "role": "COMMITTEE",
                "telegram_id": "777888999",
            },
            headers=self._auth_headers(),
        )
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertEqual(body["role"], "COMMITTEE")
        self.assertEqual(self.db.get_email_role("committee1@gmail.com"), "COMMITTEE")
        self.assertTrue(self.db.is_telegram_id_authorized("777888999"))

        res_bm = self.client.post(
            "/api/internal/identity-sync",
            json={"action": "upsert", "email": "bm@evergrand.info", "role": "MANAGER"},
            headers=self._auth_headers(),
        )
        self.assertEqual(res_bm.status_code, 200)
        self.assertEqual(self.db.get_email_role("bm@evergrand.info"), "MANAGER")

    def test_bulk_sync_preserves_alpr_only_users_and_delete_protects_bootstrap_admin(self):
        # Seed an ALPR-only committee user
        self.db.upsert_authorized_email("alpr-only@gmail.com", "COMMITTEE", telegram_id="111000")

        res = self.client.post(
            "/api/internal/identity-sync",
            json={
                "action": "bulk_sync",
                "users": [
                    {"email": "committee1@gmail.com", "role": "COMMITTEE", "telegram_id": "333111"},
                    {"email": "committee2@gmail.com", "role": "COMMITTEE", "telegram_id": "333222"},
                    {"email": "admin@evergrand.info", "role": "MANAGER", "telegram_id": "222000"},
                ],
            },
            headers=self._auth_headers(),
        )
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data["synced_count"], 3)
        self.assertEqual(self.db.get_email_role("alpr-only@gmail.com"), "COMMITTEE")
        self.assertEqual(self.db.get_email_role("committee2@gmail.com"), "COMMITTEE")
        self.assertEqual(self.db.get_email_role("admin@evergrand.info"), "MANAGER")
        self.assertTrue(self.db.is_telegram_id_authorized("333222"))

        # Delete synced user succeeds
        res_del = self.client.post(
            "/api/internal/identity-sync",
            json={"action": "delete", "email": "committee2@gmail.com"},
            headers=self._auth_headers(),
        )
        self.assertEqual(res_del.status_code, 200)
        self.assertTrue(res_del.get_json()["removed"])
        self.assertIsNone(self.db.get_email_role("committee2@gmail.com"))

        # Bootstrap admin cannot be remotely deleted
        res_admin_del = self.client.post(
            "/api/internal/identity-sync",
            json={"action": "delete", "email": "damiduran@gmail.com"},
            headers=self._auth_headers(),
        )
        self.assertEqual(res_admin_del.status_code, 400)


if __name__ == "__main__":
    unittest.main()
