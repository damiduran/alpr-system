"""Automated tests for WAL-safe Cloudflare R2 Backup Manager, incremental image sync, retention pruning, and REST RBAC."""

import gzip
import io
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from alpr_data.backup_manager import (
    R2BackupManager,
    create_wal_safe_sqlite_snapshot,
)
from alpr_data.db_manager import DBManager
import alpr_web.app as web_app


class FakeR2Client:
    """In-memory S3/R2 stub supporting put_object, get_object, list_objects_v2, and delete_object."""

    def __init__(self):
        self.objects = {}  # key -> {"Body": bytes, "LastModified": datetime, "Metadata": dict}

    def put_object(self, Bucket, Key, Body, ContentType="", Metadata=None):
        self.objects[Key] = {
            "Body": bytes(Body),
            "LastModified": datetime.now(timezone.utc),
            "Metadata": dict(Metadata or {}),
            "ContentType": ContentType,
        }
        return {"ETag": "fake"}

    def get_object(self, Bucket, Key):
        obj = self.objects[Key]
        return {"Body": io.BytesIO(obj["Body"]), "Metadata": obj["Metadata"]}

    def list_objects_v2(self, Bucket, Prefix="", ContinuationToken=None):
        contents = [
            {"Key": k, "LastModified": v["LastModified"], "Size": len(v["Body"])}
            for k, v in sorted(self.objects.items())
            if k.startswith(Prefix)
        ]
        return {"Contents": contents, "IsTruncated": False}

    def delete_object(self, Bucket, Key):
        self.objects.pop(Key, None)
        return {}


class TestR2BackupManager(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)
        self.db_path = str(self.root / "alpr.db")
        self.download_dir = self.root / "downloads"
        self.download_dir.mkdir()
        (self.download_dir / "thumbnails").mkdir()

        self.db = DBManager(db_path=self.db_path)
        self.db.insert_detection(plate_number="BKP123", confidence=95.0, detection_date="2026-11-29", detection_time="10:00:00")
        self.db.upsert_authorized_email("damiduran@gmail.com", "ADMIN", telegram_id="8685332424")
        self.db.upsert_vehicle_tag("BKP123", "WATCHLIST", notes="Test backup tag")

        # Create 2 real images + 1 thumbnail (thumbnails must be skipped)
        (self.download_dir / "img_001.jpg").write_bytes(b"\xff\xd8\xffFAKEJPG1")
        (self.download_dir / "img_002.jpg").write_bytes(b"\xff\xd8\xffFAKEJPG2")
        (self.download_dir / "thumbnails" / "img_001.jpg").write_bytes(b"THUMB")

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_wal_safe_snapshot_and_restore_integrity(self):
        gz_out = str(self.root / "snap.db.gz")
        info = create_wal_safe_sqlite_snapshot(self.db_path, gz_out)
        self.assertEqual(info["integrity"], "ok")
        self.assertEqual(info["counts"]["detections"], 1)
        self.assertEqual(info["counts"]["vehicle_tags"], 1)
        self.assertEqual(len(info["sha256"]), 64)

        # Decompress and verify restored SQLite database independently
        restored = self.root / "restored.db"
        restored.write_bytes(gzip.decompress(Path(gz_out).read_bytes()))
        with closing(sqlite3.connect(str(restored))) as conn:
            self.assertEqual(conn.execute("PRAGMA integrity_check;").fetchone()[0], "ok")
            plate = conn.execute("SELECT plate_number FROM detections").fetchone()[0]
            self.assertEqual(plate, "BKP123")

    def test_full_backup_incremental_sync_and_30_day_pruning(self):
        fake_s3 = FakeR2Client()
        # Seed an old 45-day-old DB snapshot that MUST be pruned
        old_key = "alpr/db/alpr_2026-10-01_020000.db.gz"
        fake_s3.objects[old_key] = {
            "Body": b"old",
            "LastModified": datetime.now(timezone.utc) - timedelta(days=45),
            "Metadata": {},
        }

        mgr = R2BackupManager(s3_client=fake_s3, bucket="evergrand-backups", prefix="alpr")
        res1 = mgr.run_backup(db_path=self.db_path, download_dir=str(self.download_dir))

        self.assertEqual(res1["status"], "ok")
        self.assertEqual(res1["pruned_db_snapshots"], 1)
        self.assertNotIn(old_key, fake_s3.objects)
        self.assertIn("alpr/db/alpr_latest.db.gz", fake_s3.objects)
        self.assertEqual(res1["images_uploaded"], 2)
        self.assertEqual(res1["images_skipped"], 0)
        self.assertNotIn("alpr/images/thumbnails", fake_s3.objects)

        # Second run with 1 new image -> only uploads the 1 new image, skips existing 2
        (self.download_dir / "img_003.jpg").write_bytes(b"\xff\xd8\xffFAKEJPG3")
        res2 = mgr.run_backup(db_path=self.db_path, download_dir=str(self.download_dir))
        self.assertEqual(res2["images_uploaded"], 1)
        self.assertEqual(res2["images_skipped"], 2)
        self.assertEqual(res2["images_total_in_r2"], 3)

        # Verify restore helper reads back cleanly from R2
        v = mgr.verify_latest_db_backup()
        self.assertTrue(v["ok"])
        self.assertEqual(v["detections_count"], 1)

    def test_admin_backup_rest_api_rbac(self):
        orig_db = web_app.db
        web_app.db = self.db
        web_app.app.config["TESTING"] = True
        client = web_app.app.test_client()
        try:
            # MANAGER is forbidden (403)
            with client.session_transaction() as sess:
                sess["user_id"] = "admin@evergrand.info"
                sess["username"] = "admin@evergrand.info"
                sess["role"] = "MANAGER"
            self.assertEqual(client.get("/api/admin/backup/status").status_code, 403)
            self.assertEqual(client.post("/api/admin/backup").status_code, 403)

            # ADMIN gets 200 on status
            with client.session_transaction() as sess:
                sess["user_id"] = "damiduran@gmail.com"
                sess["username"] = "damiduran@gmail.com"
                sess["role"] = "ADMIN"
            st = client.get("/api/admin/backup/status")
            self.assertEqual(st.status_code, 200)
            self.assertIn("bucket", st.get_json())
        finally:
            web_app.db = orig_db


if __name__ == "__main__":
    unittest.main()
