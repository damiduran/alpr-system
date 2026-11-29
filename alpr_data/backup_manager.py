"""Cloudflare R2 Automated Backup Manager for Evergrand ALPR.

Features:
1. WAL-Safe Atomic SQLite Snapshots via `sqlite3.Connection.backup()` + `PRAGMA integrity_check`
   before gzip compression (never raw-copies a live WAL database).
2. Daily timestamped DB snapshots (`alpr/db/alpr_YYYY-MM-DD_HHMMSS.db.gz`) + rolling
   `alpr/db/alpr_latest.db.gz` pointer, with automatic retention pruning (default: 30 days).
3. Incremental image sync (`/app/data/downloads/*.jpg` -> `alpr/images/<filename>`), skipping
   on-the-fly `thumbnails/` and already-uploaded photos so nightly runs take seconds.
4. Built-in `verify_latest_db_backup()` restore integrity check.
"""

from __future__ import annotations

import gzip
import hashlib
import os
import shutil
import sqlite3
import tempfile
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import pytz

SYDNEY_TZ = pytz.timezone("Australia/Sydney")
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


def _r2_config() -> Dict[str, Any]:
    return {
        "account_id": os.getenv("R2_ACCOUNT_ID", "").strip(),
        "access_key_id": os.getenv("R2_ACCESS_KEY_ID", "").strip(),
        "secret_access_key": os.getenv("R2_SECRET_ACCESS_KEY", "").strip(),
        "bucket": os.getenv("R2_BUCKET_NAME", "evergrand-backups").strip() or "evergrand-backups",
        "prefix": os.getenv("R2_BACKUP_PREFIX", "alpr").strip().strip("/") or "alpr",
        "retention_days": max(1, int(os.getenv("R2_BACKUP_RETENTION_DAYS", "30") or 30)),
        "schedule_hour_aest": int(os.getenv("BACKUP_HOUR_AEST", "2") or 2) % 24,
    }


def is_r2_configured() -> bool:
    cfg = _r2_config()
    return bool(cfg["account_id"] and cfg["access_key_id"] and cfg["secret_access_key"] and cfg["bucket"])


def get_r2_status() -> Dict[str, Any]:
    cfg = _r2_config()
    return {
        "configured": is_r2_configured(),
        "bucket": cfg["bucket"],
        "prefix": cfg["prefix"],
        "retention_days": cfg["retention_days"],
        "schedule_hour_aest": cfg["schedule_hour_aest"],
    }


def create_wal_safe_sqlite_snapshot(db_path: str, gz_output_path: str) -> Dict[str, Any]:
    """
    Creates an atomic, WAL-safe snapshot of `db_path` using SQLite's online backup API,
    verifies `PRAGMA integrity_check == 'ok'`, and writes a gzip-compressed `.db.gz` file.
    """
    src_path = Path(db_path)
    if not src_path.exists():
        raise FileNotFoundError(f"SQLite database not found at {src_path}")

    with tempfile.TemporaryDirectory() as tmp_dir:
        raw_snap = Path(tmp_dir) / "snapshot.db"
        with closing(sqlite3.connect(str(src_path), timeout=30.0)) as src_conn:
            src_conn.execute("PRAGMA busy_timeout=30000;")
            with closing(sqlite3.connect(str(raw_snap))) as dst_conn:
                src_conn.backup(dst_conn)
                dst_conn.commit()

        # Verify integrity and gather row counts on the standalone snapshot
        with closing(sqlite3.connect(str(raw_snap))) as check_conn:
            integrity = check_conn.execute("PRAGMA integrity_check;").fetchone()[0]
            if str(integrity).lower() != "ok":
                raise RuntimeError(f"SQLite snapshot integrity_check failed: {integrity}")

            counts: Dict[str, int] = {}
            for tbl in ("detections", "authorized_emails", "vehicle_tags"):
                try:
                    counts[tbl] = int(check_conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
                except sqlite3.OperationalError:
                    counts[tbl] = 0

        # Gzip compress and compute SHA-256
        out_path = Path(gz_output_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with raw_snap.open("rb") as f_in, gzip.open(out_path, "wb", compresslevel=6) as f_out:
            shutil.copyfileobj(f_in, f_out)

        sha = hashlib.sha256()
        with out_path.open("rb") as f_gz:
            for chunk in iter(lambda: f_gz.read(65536), b""):
                sha.update(chunk)

        return {
            "raw_size_bytes": raw_snap.stat().st_size,
            "gz_size_bytes": out_path.stat().st_size,
            "sha256": sha.hexdigest(),
            "integrity": "ok",
            "counts": counts,
        }


class R2BackupManager:
    """Manages atomic SQLite backups, retention pruning, and incremental image sync to Cloudflare R2."""

    def __init__(self, s3_client: Optional[Any] = None, bucket: Optional[str] = None, prefix: Optional[str] = None):
        cfg = _r2_config()
        self.account_id = cfg["account_id"]
        self.access_key_id = cfg["access_key_id"]
        self.secret_access_key = cfg["secret_access_key"]
        self.bucket = bucket or cfg["bucket"]
        self.prefix = (prefix or cfg["prefix"]).strip("/")
        self.retention_days = cfg["retention_days"]
        self._s3 = s3_client

    def _get_s3_client(self):
        if self._s3 is not None:
            return self._s3
        if not (self.account_id and self.access_key_id and self.secret_access_key):
            raise RuntimeError("Cloudflare R2 credentials are not configured (R2_ACCOUNT_ID / R2_ACCESS_KEY_ID / R2_SECRET_ACCESS_KEY).")
        import boto3
        from botocore.config import Config as BotoConfig

        endpoint_url = f"https://{self.account_id}.r2.cloudflarestorage.com"
        self._s3 = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            aws_access_key_id=self.access_key_id,
            aws_secret_access_key=self.secret_access_key,
            region_name="auto",
            config=BotoConfig(signature_version="s3v4", retries={"max_attempts": 3, "mode": "standard"}),
        )
        return self._s3

    def _list_objects(self, prefix: str) -> List[Dict[str, Any]]:
        s3 = self._get_s3_client()
        results: List[Dict[str, Any]] = []
        token: Optional[str] = None
        while True:
            kwargs: Dict[str, Any] = {"Bucket": self.bucket, "Prefix": prefix}
            if token:
                kwargs["ContinuationToken"] = token
            resp = s3.list_objects_v2(**kwargs)
            results.extend(resp.get("Contents") or [])
            if not resp.get("IsTruncated"):
                break
            token = resp.get("NextContinuationToken")
        return results

    def prune_old_db_snapshots(self, now_utc: Optional[datetime] = None) -> int:
        """Deletes timestamped DB snapshots older than `self.retention_days` (never deletes `alpr_latest.db.gz`)."""
        s3 = self._get_s3_client()
        cutoff = (now_utc or datetime.now(timezone.utc)) - timedelta(days=self.retention_days)
        db_prefix = f"{self.prefix}/db/"
        pruned = 0
        for obj in self._list_objects(db_prefix):
            key = obj.get("Key") or ""
            fname = key.rsplit("/", 1)[-1]
            if fname == "alpr_latest.db.gz" or not fname.startswith("alpr_") or not fname.endswith(".db.gz"):
                continue
            last_mod = obj.get("LastModified")
            if isinstance(last_mod, datetime):
                if last_mod.tzinfo is None:
                    last_mod = last_mod.replace(tzinfo=timezone.utc)
                if last_mod < cutoff:
                    s3.delete_object(Bucket=self.bucket, Key=key)
                    pruned += 1
        return pruned

    def sync_images_incremental(self, download_dir: str) -> Dict[str, int]:
        """Uploads only new vehicle images from `download_dir` (top-level, skipping `thumbnails/`)."""
        dpath = Path(download_dir)
        if not dpath.exists():
            return {"uploaded": 0, "skipped": 0, "total_in_r2": 0}

        img_prefix = f"{self.prefix}/images/"
        existing_keys: Set[str] = {obj["Key"] for obj in self._list_objects(img_prefix) if obj.get("Key")}
        s3 = self._get_s3_client()

        uploaded = 0
        skipped = 0
        for entry in sorted(dpath.iterdir()):
            if not entry.is_file():
                continue
            if entry.suffix.lower() not in IMAGE_EXTENSIONS:
                continue
            key = f"{img_prefix}{entry.name}"
            if key in existing_keys:
                skipped += 1
                continue
            content_type = "image/png" if entry.suffix.lower() == ".png" else "image/jpeg"
            with entry.open("rb") as fh:
                s3.put_object(
                    Bucket=self.bucket,
                    Key=key,
                    Body=fh.read(),
                    ContentType=content_type,
                )
            existing_keys.add(key)
            uploaded += 1

        return {
            "uploaded": uploaded,
            "skipped": skipped,
            "total_in_r2": len(existing_keys),
        }

    def run_backup(
        self,
        db_path: Optional[str] = None,
        download_dir: Optional[str] = None,
        include_images: bool = True,
    ) -> Dict[str, Any]:
        """Executes a full WAL-safe SQLite snapshot + retention prune + incremental image sync."""
        started = time.monotonic()
        base_dir = Path(__file__).resolve().parent.parent
        resolved_db = db_path or os.getenv("DB_PATH", str(base_dir / "data" / "alpr.db"))
        resolved_downloads = download_dir or str(base_dir / "data" / "downloads")

        s3 = self._get_s3_client()
        now_syd = datetime.now(SYDNEY_TZ)
        ts_slug = now_syd.strftime("%Y-%m-%d_%H%M%S")
        db_key = f"{self.prefix}/db/alpr_{ts_slug}.db.gz"
        latest_key = f"{self.prefix}/db/alpr_latest.db.gz"

        with tempfile.TemporaryDirectory() as tmp_dir:
            gz_path = Path(tmp_dir) / f"alpr_{ts_slug}.db.gz"
            snap_info = create_wal_safe_sqlite_snapshot(resolved_db, str(gz_path))
            gz_bytes = gz_path.read_bytes()

        metadata = {
            "sha256": snap_info["sha256"],
            "detections": str(snap_info["counts"].get("detections", 0)),
            "authorized_emails": str(snap_info["counts"].get("authorized_emails", 0)),
            "vehicle_tags": str(snap_info["counts"].get("vehicle_tags", 0)),
            "timestamp_aest": now_syd.isoformat(),
        }

        s3.put_object(
            Bucket=self.bucket,
            Key=db_key,
            Body=gz_bytes,
            ContentType="application/gzip",
            Metadata=metadata,
        )
        s3.put_object(
            Bucket=self.bucket,
            Key=latest_key,
            Body=gz_bytes,
            ContentType="application/gzip",
            Metadata=metadata,
        )

        pruned = self.prune_old_db_snapshots()
        img_stats = (
            self.sync_images_incremental(resolved_downloads)
            if include_images
            else {"uploaded": 0, "skipped": 0, "total_in_r2": 0}
        )

        return {
            "status": "ok",
            "bucket": self.bucket,
            "timestamp_aest": now_syd.strftime("%Y-%m-%d %H:%M:%S AEST"),
            "db_key": db_key,
            "latest_key": latest_key,
            "db_raw_bytes": snap_info["raw_size_bytes"],
            "db_gz_bytes": snap_info["gz_size_bytes"],
            "db_sha256": snap_info["sha256"],
            "counts": snap_info["counts"],
            "pruned_db_snapshots": pruned,
            "images_uploaded": img_stats["uploaded"],
            "images_skipped": img_stats["skipped"],
            "images_total_in_r2": img_stats["total_in_r2"],
            "duration_seconds": round(time.monotonic() - started, 2),
        }

    def verify_latest_db_backup(self) -> Dict[str, Any]:
        """Downloads `alpr_latest.db.gz` from R2, decompresses it, and verifies SQLite integrity."""
        s3 = self._get_s3_client()
        latest_key = f"{self.prefix}/db/alpr_latest.db.gz"
        obj = s3.get_object(Bucket=self.bucket, Key=latest_key)
        gz_bytes = obj["Body"].read()

        with tempfile.TemporaryDirectory() as tmp_dir:
            restored_db = Path(tmp_dir) / "restored.db"
            restored_db.write_bytes(gzip.decompress(gz_bytes))
            with closing(sqlite3.connect(str(restored_db))) as conn:
                integrity = conn.execute("PRAGMA integrity_check;").fetchone()[0]
                detections = int(conn.execute("SELECT COUNT(*) FROM detections").fetchone()[0])
                users = int(conn.execute("SELECT COUNT(*) FROM authorized_emails").fetchone()[0])
                return {
                    "ok": str(integrity).lower() == "ok",
                    "integrity": integrity,
                    "latest_key": latest_key,
                    "gz_bytes": len(gz_bytes),
                    "detections_count": detections,
                    "authorized_emails_count": users,
                }
