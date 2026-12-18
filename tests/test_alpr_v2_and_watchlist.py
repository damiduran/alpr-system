"""Automated tests for ALPR MCP v2 analytics, vehicle tagging, REST /api/tags RBAC, and Watchlist Telegram alerts."""

import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

from alpr_data.db_manager import DBManager
import alpr_mcp_server
import alpr_web.app as web_app
from main import ALPRAgent


class TestALPRv2AnalyticsAndWatchlist(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmp_dir.name) / "test_alpr_v2.db")
        self.orig_mcp_db = alpr_mcp_server.DB_PATH
        self.orig_web_db = web_app.db

        self.db = DBManager(db_path=self.db_path)
        alpr_mcp_server.DB_PATH = self.db_path
        web_app.db = self.db
        web_app.app.config["TESTING"] = True
        self.client = web_app.app.test_client()

        today = datetime.now().strftime("%Y-%m-%d")
        yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
        two_days_ago = (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d")

        # Seed detections: ABC123 appears 3 times across 3 days (repeat visitor), XYZ999 appears once
        self.db.insert_detection(
            plate_number="ABC123", confidence=94.0, vehicle_make="Toyota", vehicle_model="Corolla",
            vehicle_color="White", body_type="Hatchback", year="2022",
            detection_date=two_days_ago, detection_time="09:15:00",
        )
        self.db.insert_detection(
            plate_number="ABC123", confidence=96.0, vehicle_make="Toyota", vehicle_model="Corolla",
            vehicle_color="White", body_type="Hatchback", year="2022",
            detection_date=yesterday, detection_time="18:30:00",
        )
        self.db.insert_detection(
            plate_number="ABC123", confidence=95.0, vehicle_make="Toyota", vehicle_model="Corolla",
            vehicle_color="White", body_type="Hatchback", year="2022",
            detection_date=today, detection_time="08:05:00",
        )
        self.db.insert_detection(
            plate_number="XYZ999", confidence=91.0, vehicle_make="Tesla", vehicle_model="Model 3",
            vehicle_color="Black", body_type="Sedan", year="2024",
            detection_date=today, detection_time="11:00:00",
        )

    def tearDown(self):
        alpr_mcp_server.DB_PATH = self.orig_mcp_db
        web_app.db = self.orig_web_db
        self.tmp_dir.cleanup()

    def test_mcp_v2_search_profile_repeat_visitors_and_tags(self):
        # 1. Multi-filter search by color + make
        search_out = alpr_mcp_server.search_vehicles(make="Tesla", color="Black")
        self.assertIn("XYZ999", search_out)
        self.assertNotIn("ABC123", search_out)

        # 2. Tag ABC123 as VISITOR_WARNING and XYZ999 as BANNED (auto-watchlist)
        tag_res = alpr_mcp_server.tag_vehicle(
            plate_number="ABC123",
            category="VISITOR_WARNING",
            notes="Overstayed visitor bay B2 twice",
            tagged_by="admin@evergrand.info",
        )
        self.assertIn("ABC123", tag_res)
        self.assertIn("VISITOR_WARNING", tag_res)

        ban_res = alpr_mcp_server.tag_vehicle(
            plate_number="XYZ999",
            category="BANNED",
            notes="Unauthorized basement tailgating",
            tagged_by="damiduran@gmail.com",
        )
        self.assertIn("Watchlist Alerts ENABLED", ban_res)

        # 3. Vehicle profile aggregates sightings, distinct days, confidence, and tag
        prof = alpr_mcp_server.get_vehicle_profile("ABC123")
        self.assertIn("Total Sightings: 3 across 3 distinct day(s)", prof)
        self.assertIn("Average Confidence: 95.0%", prof)
        self.assertIn("VISITOR_WARNING", prof)

        # 4. Repeat visitors returns ABC123 (3 sightings) and excludes XYZ999 (1 sighting)
        rep = alpr_mcp_server.get_repeat_visitors(days=14, min_sightings=2)
        self.assertIn("ABC123", rep)
        self.assertIn("3 sighting(s)", rep)
        self.assertNotIn("XYZ999", rep)

        # 5. Get vehicle tags with category filter
        tags_out = alpr_mcp_server.get_vehicle_tags(category="BANNED")
        self.assertIn("XYZ999", tags_out)
        self.assertNotIn("ABC123", tags_out)

        # 6. Invalid category rejected cleanly
        bad_cat = alpr_mcp_server.tag_vehicle("ABC123", "INVALID_TAG")
        self.assertIn("Invalid category", bad_cat)

        # 7. Remove vehicle tag via MCP v2 tool
        rm_ok = alpr_mcp_server.remove_vehicle_tag("XYZ999")
        self.assertIn("Removed tag", rm_ok)
        self.assertIsNone(self.db.get_vehicle_tag("XYZ999"))
        rm_missing = alpr_mcp_server.remove_vehicle_tag("NOPE99")
        self.assertIn("No active tag", rm_missing)

    def test_watchlist_alert_notifies_admins_only_for_alert_tags(self):
        self.db.upsert_authorized_email("damiduran@gmail.com", "ADMIN", telegram_id="8685332424")
        self.db.upsert_vehicle_tag("BAD777", "BANNED", notes="Repeat tailgater")
        self.db.upsert_vehicle_tag("RES101", "RESIDENT", notes="Unit 402 resident")

        agent = ALPRAgent.__new__(ALPRAgent)
        agent.db = self.db
        agent.authorized_users = [8685332424]
        agent.bot = MagicMock()

        # BANNED plate triggers Admin Telegram alert
        sent_banned = agent.check_and_notify_watchlist(
            {"plate": "BAD777", "color": "Red", "make": "Ford", "model": "Ranger"},
            "2026-11-29",
            "20:15:00",
        )
        self.assertEqual(sent_banned, 1)
        agent.bot.send_message.assert_called_once()
        alert_body = agent.bot.send_message.call_args.args[1]
        self.assertIn("WATCHLIST ALERT", alert_body)
        self.assertIn("BAD777", alert_body)

        # RESIDENT plate does NOT trigger watchlist alert
        agent.bot.reset_mock()
        sent_res = agent.check_and_notify_watchlist(
            {"plate": "RES101", "color": "Silver", "make": "Mazda", "model": "3"},
            "2026-11-29",
            "20:16:00",
        )
        self.assertEqual(sent_res, 0)
        agent.bot.send_message.assert_not_called()

    def test_rest_tags_api_rbac(self):
        # COMMITTEE can GET /api/tags, blocked (403) on POST/DELETE
        with self.client.session_transaction() as sess:
            sess["user_id"] = "comm1@gmail.com"
            sess["username"] = "comm1@gmail.com"
            sess["role"] = "COMMITTEE"
        self.assertEqual(self.client.get("/api/tags").status_code, 200)
        self.assertEqual(
            self.client.post("/api/tags", json={"plate_number": "TEST1", "category": "WATCHLIST"}).status_code,
            403,
        )

        # MANAGER can POST and DELETE /api/tags
        with self.client.session_transaction() as sess:
            sess["user_id"] = "admin@evergrand.info"
            sess["username"] = "admin@evergrand.info"
            sess["role"] = "MANAGER"
        res_post = self.client.post(
            "/api/tags",
            json={"plate_number": "ABC123", "category": "WATCHLIST", "notes": "Check visitor permit"},
        )
        self.assertEqual(res_post.status_code, 200)
        self.assertEqual(res_post.get_json()["tag"]["alert_on_sighting"], 1)

        # GET /api/detections must include enriched tag metadata even when columns filter is used
        res_det = self.client.get("/api/detections?columns=plate_number,detection_date")
        self.assertEqual(res_det.status_code, 200)
        det_rows = res_det.get_json()
        abc_rows = [r for r in det_rows if r.get("plate_number") == "ABC123"]
        xyz_rows = [r for r in det_rows if r.get("plate_number") == "XYZ999"]
        self.assertTrue(len(abc_rows) >= 1)
        self.assertEqual(abc_rows[0]["tag_category"], "WATCHLIST")
        self.assertEqual(abc_rows[0]["tag_notes"], "Check visitor permit")
        self.assertEqual(abc_rows[0]["alert_on_sighting"], 1)
        self.assertIsNone(xyz_rows[0]["tag_category"])

        res_del = self.client.delete("/api/tags?plate_number=ABC123")
        self.assertEqual(res_del.status_code, 200)

    def test_authorised_tag_alias_and_legacy_contractor_migration(self):
        import sqlite3

        legacy_db_path = str(Path(self.tmp_dir.name) / "legacy_contractor.db")
        with sqlite3.connect(legacy_db_path) as conn:
            conn.execute("""
                CREATE TABLE vehicle_tags (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    plate_number TEXT UNIQUE NOT NULL,
                    category TEXT NOT NULL CHECK(category IN ('RESIDENT', 'CONTRACTOR', 'VISITOR_WARNING', 'BANNED', 'WATCHLIST')),
                    notes TEXT DEFAULT '',
                    alert_on_sighting INTEGER DEFAULT 0,
                    tagged_by TEXT DEFAULT '',
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
            """)
            conn.execute(
                "INSERT INTO vehicle_tags (plate_number, category, notes) VALUES (?, ?, ?)",
                ("CON123", "CONTRACTOR", "Legacy contractor entry"),
            )
            conn.commit()

        migrated = DBManager(db_path=legacy_db_path)
        tag = migrated.get_vehicle_tag("CON123")
        self.assertIsNotNone(tag)
        self.assertEqual(tag["category"], "AUTHORISED")

        # US spelling alias AUTHORIZED normalizes to AUTHORISED
        saved = migrated.upsert_vehicle_tag("AUTH99", "AUTHORIZED", notes="BM-approved visitor")
        self.assertIsNotNone(saved)
        self.assertEqual(saved["category"], "AUTHORISED")
        self.assertEqual(saved["alert_on_sighting"], 0)


if __name__ == "__main__":
    unittest.main()
