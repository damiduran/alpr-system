import os
import sqlite3
import json
from datetime import datetime, timedelta

VALID_ROLES = ("COMMITTEE", "MANAGER", "ADMIN")
VALID_TAG_CATEGORIES = ("RESIDENT", "CONTRACTOR", "VISITOR_WARNING", "BANNED", "WATCHLIST")


class DBManager:
    def __init__(self, db_path=None):
        if db_path is None:
            db_path = os.getenv('DB_PATH', 'data/alpr.db')
        self.db_path = db_path
        
        # Ensure parent directory exists
        db_dir = os.path.dirname(self.db_path)
        if db_dir:
            os.makedirs(db_dir, exist_ok=True)
            
        self._ensure_tables()

    def _get_connection(self):
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=30000;")
        return conn

    def _ensure_tables(self):
        detections_schema = """
        CREATE TABLE IF NOT EXISTS detections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            plate_number TEXT NOT NULL,
            confidence REAL,
            vehicle_make TEXT,
            vehicle_model TEXT,
            vehicle_color TEXT,
            body_type TEXT,
            orientation TEXT,
            year TEXT,
            detection_date TEXT,
            detection_time TEXT,
            image_path TEXT,
            raw_json TEXT
        );
        """
        authorized_emails_schema = """
        CREATE TABLE IF NOT EXISTS authorized_emails (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('COMMITTEE', 'MANAGER', 'ADMIN')),
            telegram_id TEXT,
            added_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """
        vehicle_tags_schema = """
        CREATE TABLE IF NOT EXISTS vehicle_tags (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            plate_number TEXT UNIQUE NOT NULL,
            category TEXT NOT NULL CHECK(category IN ('RESIDENT', 'CONTRACTOR', 'VISITOR_WARNING', 'BANNED', 'WATCHLIST')),
            notes TEXT DEFAULT '',
            alert_on_sighting INTEGER DEFAULT 0,
            tagged_by TEXT DEFAULT '',
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """
        try:
            with self._get_connection() as conn:
                conn.execute(detections_schema)
                conn.execute(authorized_emails_schema)
                conn.execute(vehicle_tags_schema)
                # Safe migration for existing databases created before telegram_id column
                cursor = conn.cursor()
                cursor.execute("PRAGMA table_info(authorized_emails)")
                existing_cols = [row[1] for row in cursor.fetchall()]
                if "telegram_id" not in existing_cols:
                    conn.execute("ALTER TABLE authorized_emails ADD COLUMN telegram_id TEXT")

                # Safe idempotent migration: upgrade legacy lowercase ('viewer', 'manager', 'admin')
                # to canonical Evergrand roles ('COMMITTEE', 'MANAGER', 'ADMIN')
                cursor.execute(
                    "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'authorized_emails'"
                )
                tbl_row = cursor.fetchone()
                tbl_sql = (tbl_row[0] or "") if tbl_row else ""
                if tbl_sql and "'COMMITTEE'" not in tbl_sql:
                    conn.execute("DROP TABLE IF EXISTS authorized_emails_new")
                    conn.execute("""
                    CREATE TABLE authorized_emails_new (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        email TEXT UNIQUE NOT NULL,
                        role TEXT NOT NULL CHECK(role IN ('COMMITTEE', 'MANAGER', 'ADMIN')),
                        telegram_id TEXT,
                        added_at TEXT DEFAULT CURRENT_TIMESTAMP
                    );
                    """)
                    conn.execute("""
                    INSERT INTO authorized_emails_new (id, email, role, telegram_id, added_at)
                    SELECT
                        id,
                        email,
                        CASE LOWER(TRIM(role))
                            WHEN 'admin' THEN 'ADMIN'
                            WHEN 'manager' THEN 'MANAGER'
                            ELSE 'COMMITTEE'
                        END,
                        telegram_id,
                        added_at
                    FROM authorized_emails
                    """)
                    conn.execute("DROP TABLE authorized_emails")
                    conn.execute("ALTER TABLE authorized_emails_new RENAME TO authorized_emails")

                conn.commit()
                self._seed_authorized_emails_from_env(conn)
        except Exception as e:
            print(f"Error initializing tables: {e}")

    def _seed_authorized_emails_from_env(self, conn):
        """Seeds initial ADMIN, MANAGER, and COMMITTEE emails from environment variables if not already present."""
        cursor = conn.cursor()
        committee_raw = os.getenv('ALLOWED_COMMITTEE_EMAILS', os.getenv('ALLOWED_VIEWER_EMAILS', ''))
        env_mappings = [
            ('ADMIN', os.getenv('ALLOWED_ADMIN_EMAILS', os.getenv('ALLOWED_EMAILS', ''))),
            ('MANAGER', os.getenv('ALLOWED_MANAGER_EMAILS', '')),
            ('COMMITTEE', committee_raw),
        ]
        admin_emails = []
        for role, raw_str in env_mappings:
            for email in [e.strip().lower() for e in raw_str.split(',') if e.strip()]:
                if role == 'ADMIN':
                    admin_emails.append(email)
                cursor.execute(
                    "INSERT OR IGNORE INTO authorized_emails (email, role) VALUES (?, ?)",
                    (email, role)
                )

        # If AUTHORIZED_USERS has a primary Telegram ID and the primary admin email has no telegram_id yet, seed it
        auth_tg_raw = os.getenv('AUTHORIZED_USERS', '')
        auth_tg_ids = [u.strip() for u in auth_tg_raw.split(',') if u.strip().isdigit()]
        if admin_emails and auth_tg_ids:
            cursor.execute(
                """
                UPDATE authorized_emails
                SET telegram_id = ?
                WHERE email = ? AND (telegram_id IS NULL OR telegram_id = '')
                """,
                (auth_tg_ids[0], admin_emails[0])
            )
        conn.commit()

    def get_email_role(self, email: str):
        normalized = (email or '').strip().lower()
        if not normalized:
            return None
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT role FROM authorized_emails WHERE email = ?", (normalized,))
                row = cursor.fetchone()
                if row:
                    return row[0]
        except Exception as e:
            print(f"Error fetching email role: {e}")
        return None

    def is_telegram_id_authorized(self, telegram_id) -> bool:
        """Checks if a numeric Telegram user/chat ID is associated with any authorized user in SQLite."""
        tg_str = str(telegram_id or '').strip()
        if not tg_str:
            return False
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT COUNT(*) FROM authorized_emails WHERE telegram_id = ?",
                    (tg_str,)
                )
                return cursor.fetchone()[0] > 0
        except Exception as e:
            print(f"Error checking Telegram ID authorization: {e}")
            return False

    def list_authorized_emails(self):
        query = """
        SELECT id, email, role, COALESCE(telegram_id, '') AS telegram_id, added_at
        FROM authorized_emails
        ORDER BY
            CASE role
                WHEN 'ADMIN' THEN 1
                WHEN 'MANAGER' THEN 2
                WHEN 'COMMITTEE' THEN 3
                ELSE 4
            END,
            email ASC
        """
        try:
            with self._get_connection() as conn:
                conn.row_factory = sqlite3.Row
                cursor = conn.cursor()
                cursor.execute(query)
                return [dict(r) for r in cursor.fetchall()]
        except Exception as e:
            print(f"Error listing authorized emails: {e}")
            return []

    def upsert_authorized_email(self, email: str, role: str, telegram_id=None) -> bool:
        normalized = (email or '').strip().lower()
        role_norm = (role or '').strip().upper()
        if not normalized or '@' not in normalized or role_norm not in VALID_ROLES:
            return False

        try:
            with self._get_connection() as conn:
                if telegram_id is None:
                    query = """
                    INSERT INTO authorized_emails (email, role)
                    VALUES (?, ?)
                    ON CONFLICT(email) DO UPDATE SET role = excluded.role
                    """
                    conn.execute(query, (normalized, role_norm))
                else:
                    tg_clean = str(telegram_id).strip()
                    query = """
                    INSERT INTO authorized_emails (email, role, telegram_id)
                    VALUES (?, ?, ?)
                    ON CONFLICT(email) DO UPDATE SET
                        role = excluded.role,
                        telegram_id = excluded.telegram_id
                    """
                    conn.execute(query, (normalized, role_norm, tg_clean))
                conn.commit()
                return True
        except Exception as e:
            print(f"Error upserting authorized email: {e}")
            return False

    def remove_authorized_email(self, email: str) -> bool:
        normalized = (email or '').strip().lower()
        if not normalized:
            return False
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("DELETE FROM authorized_emails WHERE email = ?", (normalized,))
                conn.commit()
                return cursor.rowcount > 0
        except Exception as e:
            print(f"Error removing authorized email: {e}")
            return False

    def insert_detection(self, plate_number, confidence=None, vehicle_make=None, 
                         vehicle_model=None, vehicle_color=None, body_type=None,
                         orientation=None, year=None, detection_date=None, 
                         detection_time=None, image_path=None, raw_json=None):
        query = """
        INSERT INTO detections (
            plate_number, confidence, vehicle_make, vehicle_model, 
            vehicle_color, body_type, orientation, year,
            detection_date, detection_time, image_path, raw_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        if isinstance(raw_json, dict):
            raw_json = json.dumps(raw_json)
            
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(query, (
                    plate_number, confidence, vehicle_make, vehicle_model,
                    vehicle_color, body_type, orientation, year,
                    detection_date, detection_time, image_path, raw_json
                ))
                return cursor.lastrowid
        except Exception as e:
            print(f"Error inserting detection: {e}")
            return None

    def get_all_detections(self):
        query = "SELECT * FROM detections ORDER BY detection_date DESC, detection_time DESC"
        try:
            with self._get_connection() as conn:
                conn.row_factory = sqlite3.Row
                cursor = conn.cursor()
                cursor.execute(query)
                return [dict(row) for row in cursor.fetchall()]
        except Exception as e:
            print(f"Error fetching all detections: {e}")
            return []

    def get_recent_detections(self, limit=5):
        query = "SELECT * FROM detections ORDER BY id DESC LIMIT ?"
        try:
            with self._get_connection() as conn:
                conn.row_factory = sqlite3.Row
                cursor = conn.cursor()
                cursor.execute(query, (limit,))
                return [dict(row) for row in cursor.fetchall()]
        except Exception as e:
            print(f"Error fetching recent detections: {e}")
            return []

    def search_by_plate(self, plate_number):
        query = "SELECT * FROM detections WHERE plate_number LIKE ? ORDER BY detection_date DESC"
        try:
            with self._get_connection() as conn:
                conn.row_factory = sqlite3.Row
                cursor = conn.cursor()
                cursor.execute(query, (f"%{plate_number}%",))
                return [dict(row) for row in cursor.fetchall()]
        except Exception as e:
            print(f"Error searching by plate: {e}")
            return []

    def delete_detections(self, ids):
        if not ids:
            return False
        try:
            # Cast all ids to integers for safety
            sanitized_ids = [int(i) for i in ids]
            placeholders = ','.join('?' for _ in sanitized_ids)
            query = f"DELETE FROM detections WHERE id IN ({placeholders})"
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(query, sanitized_ids)
                conn.commit()
                return True
        except Exception as e:
            print(f"Error deleting detections: {e}")
            return False

    # --- Admin Notification, Vehicle Tagging, Watchlist & Analytics (ALPR MCP v2) ---

    def get_admin_telegram_ids(self):
        """Returns deduplicated numeric Telegram user IDs for all ADMIN accounts."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT telegram_id FROM authorized_emails "
                    "WHERE role = 'ADMIN' AND telegram_id IS NOT NULL AND TRIM(telegram_id) != ''"
                )
                ids = []
                for row in cursor.fetchall():
                    tid = str(row[0]).strip()
                    if tid.isdigit() and tid not in ids:
                        ids.append(tid)
                return ids
        except Exception as e:
            print(f"Error fetching admin Telegram IDs: {e}")
            return []

    def upsert_vehicle_tag(
        self,
        plate_number: str,
        category: str,
        notes: str = "",
        alert_on_sighting=None,
        tagged_by: str = "",
    ):
        """Creates or updates a tag/watchlist entry for a license plate."""
        clean_plate = "".join((plate_number or "").strip().upper().split())
        clean_cat = (category or "").strip().upper()
        if not clean_plate or clean_cat not in VALID_TAG_CATEGORIES:
            return None

        if alert_on_sighting is None:
            alert_flag = 1 if clean_cat in ("BANNED", "WATCHLIST") else 0
        else:
            alert_flag = 1 if bool(alert_on_sighting) else 0

        clean_notes = (notes or "").strip()[:500]
        clean_by = (tagged_by or "").strip()[:120]
        try:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO vehicle_tags (plate_number, category, notes, alert_on_sighting, tagged_by, updated_at)
                    VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(plate_number) DO UPDATE SET
                        category = excluded.category,
                        notes = excluded.notes,
                        alert_on_sighting = excluded.alert_on_sighting,
                        tagged_by = excluded.tagged_by,
                        updated_at = CURRENT_TIMESTAMP
                    """,
                    (clean_plate, clean_cat, clean_notes, alert_flag, clean_by),
                )
                conn.commit()
            return self.get_vehicle_tag(clean_plate)
        except Exception as e:
            print(f"Error upserting vehicle tag: {e}")
            return None

    def get_vehicle_tag(self, plate_number: str):
        """Returns the tag/watchlist record for a specific license plate, or None."""
        clean_plate = "".join((plate_number or "").strip().upper().split())
        if not clean_plate:
            return None
        try:
            with self._get_connection() as conn:
                conn.row_factory = sqlite3.Row
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT id, plate_number, category, notes, alert_on_sighting, tagged_by, updated_at "
                    "FROM vehicle_tags WHERE UPPER(plate_number) = ?",
                    (clean_plate,),
                )
                row = cursor.fetchone()
                return dict(row) if row else None
        except Exception as e:
            print(f"Error fetching vehicle tag: {e}")
            return None

    def list_vehicle_tags(self, plate_number: str = "", category: str = ""):
        """Lists vehicle tags/watchlist entries optionally filtered by plate substring or category."""
        clauses = []
        params = []
        if (plate_number or "").strip():
            clauses.append("UPPER(plate_number) LIKE ?")
            params.append(f"%{''.join(plate_number.strip().upper().split())}%")
        if (category or "").strip():
            clauses.append("UPPER(category) = ?")
            params.append(category.strip().upper())

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        try:
            with self._get_connection() as conn:
                conn.row_factory = sqlite3.Row
                cursor = conn.cursor()
                cursor.execute(
                    f"""
                    SELECT id, plate_number, category, notes, alert_on_sighting, tagged_by, updated_at
                    FROM vehicle_tags
                    {where_sql}
                    ORDER BY alert_on_sighting DESC, updated_at DESC, plate_number ASC
                    """,
                    tuple(params),
                )
                return [dict(r) for r in cursor.fetchall()]
        except Exception as e:
            print(f"Error listing vehicle tags: {e}")
            return []

    def delete_vehicle_tag(self, plate_number: str) -> bool:
        """Removes a tag/watchlist record for a license plate."""
        clean_plate = "".join((plate_number or "").strip().upper().split())
        if not clean_plate:
            return False
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("DELETE FROM vehicle_tags WHERE UPPER(plate_number) = ?", (clean_plate,))
                conn.commit()
                return cursor.rowcount > 0
        except Exception as e:
            print(f"Error deleting vehicle tag: {e}")
            return False

    def search_vehicles(
        self,
        plate_number: str = "",
        make: str = "",
        model: str = "",
        color: str = "",
        body_type: str = "",
        date_from: str = "",
        date_to: str = "",
        limit: int = 15,
    ):
        """Multi-filter search across detections joined with any active vehicle tags."""
        clauses = []
        params = []
        if (plate_number or "").strip():
            clauses.append("UPPER(d.plate_number) LIKE ?")
            params.append(f"%{plate_number.strip().upper()}%")
        if (make or "").strip():
            clauses.append("LOWER(COALESCE(d.vehicle_make, '')) LIKE ?")
            params.append(f"%{make.strip().lower()}%")
        if (model or "").strip():
            clauses.append("LOWER(COALESCE(d.vehicle_model, '')) LIKE ?")
            params.append(f"%{model.strip().lower()}%")
        if (color or "").strip():
            clauses.append("LOWER(COALESCE(d.vehicle_color, '')) LIKE ?")
            params.append(f"%{color.strip().lower()}%")
        if (body_type or "").strip():
            clauses.append("LOWER(COALESCE(d.body_type, '')) LIKE ?")
            params.append(f"%{body_type.strip().lower()}%")
        if (date_from or "").strip():
            clauses.append("d.detection_date >= ?")
            params.append(date_from.strip())
        if (date_to or "").strip():
            clauses.append("d.detection_date <= ?")
            params.append(date_to.strip())

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        bounded = max(1, min(int(limit or 15), 50))
        params.append(bounded)
        try:
            with self._get_connection() as conn:
                conn.row_factory = sqlite3.Row
                cursor = conn.cursor()
                cursor.execute(
                    f"""
                    SELECT d.id, d.plate_number, d.confidence, d.vehicle_make, d.vehicle_model,
                           d.vehicle_color, d.body_type, d.year, d.detection_date, d.detection_time,
                           t.category AS tag_category, t.notes AS tag_notes, t.alert_on_sighting
                    FROM detections d
                    LEFT JOIN vehicle_tags t
                           ON UPPER(TRIM(d.plate_number)) = UPPER(TRIM(t.plate_number))
                    {where_sql}
                    ORDER BY d.detection_date DESC, d.detection_time DESC, d.id DESC
                    LIMIT ?
                    """,
                    tuple(params),
                )
                return [dict(r) for r in cursor.fetchall()]
        except Exception as e:
            print(f"Error searching vehicles: {e}")
            return []

    def get_vehicle_profile(self, plate_number: str):
        """Aggregates lifetime sighting telemetry, vehicle traits, recent visits, and tags for a plate."""
        clean_plate = "".join((plate_number or "").strip().upper().split())
        if not clean_plate:
            return None
        try:
            with self._get_connection() as conn:
                conn.row_factory = sqlite3.Row
                cursor = conn.cursor()
                cursor.execute(
                    """
                    SELECT plate_number, confidence, vehicle_make, vehicle_model, vehicle_color,
                           body_type, year, detection_date, detection_time
                    FROM detections
                    WHERE UPPER(REPLACE(TRIM(plate_number), ' ', '')) = ?
                    ORDER BY detection_date DESC, detection_time DESC, id DESC
                    """,
                    (clean_plate,),
                )
                rows = [dict(r) for r in cursor.fetchall()]
                tag = self.get_vehicle_tag(clean_plate)
                if not rows and not tag:
                    return None

                distinct_days = sorted({r["detection_date"] for r in rows if r.get("detection_date")})
                confidences = [float(r["confidence"]) for r in rows if r.get("confidence") is not None]
                avg_conf = round(sum(confidences) / len(confidences), 1) if confidences else None

                def _most_common(field):
                    counts = {}
                    for r in rows:
                        val = (r.get(field) or "").strip()
                        if val and val.lower() not in ("unknown", "none"):
                            counts[val] = counts.get(val, 0) + 1
                    return max(counts, key=counts.get) if counts else "Unknown"

                first_row = rows[-1] if rows else None
                last_row = rows[0] if rows else None
                return {
                    "plate_number": clean_plate,
                    "total_sightings": len(rows),
                    "distinct_days": len(distinct_days),
                    "first_seen": f"{first_row['detection_date']} {first_row['detection_time']}" if first_row else None,
                    "last_seen": f"{last_row['detection_date']} {last_row['detection_time']}" if last_row else None,
                    "avg_confidence": avg_conf,
                    "vehicle_make": _most_common("vehicle_make"),
                    "vehicle_model": _most_common("vehicle_model"),
                    "vehicle_color": _most_common("vehicle_color"),
                    "body_type": _most_common("body_type"),
                    "year": _most_common("year"),
                    "recent_sightings": rows[:5],
                    "tag": tag,
                }
        except Exception as e:
            print(f"Error building vehicle profile: {e}")
            return None

    def get_repeat_visitors(self, days: int = 30, min_sightings: int = 2, limit: int = 15):
        """Identifies plates detected >= min_sightings times within the last `days` days."""
        bounded_days = max(1, min(int(days or 30), 365))
        bounded_min = max(1, min(int(min_sightings or 2), 100))
        bounded_limit = max(1, min(int(limit or 15), 50))
        cutoff_date = (datetime.now() - timedelta(days=bounded_days)).strftime("%Y-%m-%d")
        try:
            with self._get_connection() as conn:
                conn.row_factory = sqlite3.Row
                cursor = conn.cursor()
                cursor.execute(
                    """
                    SELECT UPPER(TRIM(d.plate_number)) AS plate_number,
                           COUNT(*) AS sighting_count,
                           COUNT(DISTINCT d.detection_date) AS distinct_days,
                           MIN(d.detection_date || ' ' || COALESCE(d.detection_time, '')) AS first_seen,
                           MAX(d.detection_date || ' ' || COALESCE(d.detection_time, '')) AS last_seen,
                           MAX(COALESCE(d.vehicle_color, '')) AS vehicle_color,
                           MAX(COALESCE(d.vehicle_make, '')) AS vehicle_make,
                           MAX(COALESCE(d.vehicle_model, '')) AS vehicle_model,
                           t.category AS tag_category,
                           t.notes AS tag_notes,
                           COALESCE(t.alert_on_sighting, 0) AS alert_on_sighting
                    FROM detections d
                    LEFT JOIN vehicle_tags t
                           ON UPPER(TRIM(d.plate_number)) = UPPER(TRIM(t.plate_number))
                    WHERE d.detection_date >= ?
                    GROUP BY UPPER(TRIM(d.plate_number))
                    HAVING COUNT(*) >= ?
                    ORDER BY sighting_count DESC, distinct_days DESC, last_seen DESC
                    LIMIT ?
                    """,
                    (cutoff_date, bounded_min, bounded_limit),
                )
                return [dict(r) for r in cursor.fetchall()]
        except Exception as e:
            print(f"Error querying repeat visitors: {e}")
            return []

if __name__ == "__main__":
    # Quick Test
    db = DBManager()
    id = db.insert_detection(
        plate_number="TEST123", 
        confidence=95.5, 
        vehicle_make="Tesla", 
        vehicle_model="Model 3", 
        vehicle_color="Red"
    )
    print(f"Inserted test record with ID: {id}")
    recent = db.get_recent_detections(1)
    print(f"Recent detection: {recent}")
