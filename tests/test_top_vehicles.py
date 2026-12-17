"""Automated tests for ALPR Most Frequent Vehicles (12h visit grouping, min_visits=2, By-Law 50 review)."""

import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
import pytz

from alpr_data.db_manager import DBManager
import alpr_web.app as web_app

SYDNEY_TZ = pytz.timezone("Australia/Sydney")


class TestTopVehiclesAnalytics(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmp_dir.name) / "test_top_vehicles.db")
        self.orig_web_db = web_app.db

        self.db = DBManager(db_path=self.db_path)
        web_app.db = self.db
        web_app.app.config["TESTING"] = True
        self.client = web_app.app.test_client()

        now = datetime.now(SYDNEY_TZ)

        def day_str(days_ago: int) -> str:
            return (now - timedelta(days=days_ago)).strftime("%Y-%m-%d")

        # 1. SINGLE1: Seen at 11:00 and 14:00 same day (3h apart -> 1 visit, 2 sightings)
        #    Must be EXCLUDED under default min_visits=2.
        self.db.insert_detection(
            plate_number="SINGLE1", confidence=95.0, vehicle_make="Subaru", vehicle_model="Impreza",
            vehicle_color="Blue", detection_date=day_str(1), detection_time="11:00:00",
        )
        self.db.insert_detection(
            plate_number="SINGLE1", confidence=96.0, vehicle_make="Subaru", vehicle_model="Impreza",
            vehicle_color="Blue", detection_date=day_str(1), detection_time="14:00:00",
        )

        # 2. OVER12: Continuous >12h stay on same day (08:00, 14:00, 21:00 -> 2 visits, 3 sightings, 1 day)
        #    Must be FEATURED (visit_count=2), NOT flagged for By-Law 50 review (<3 visits in 7d).
        self.db.insert_detection(
            plate_number="OVER12", confidence=94.0, vehicle_make="Honda", vehicle_model="Civic",
            vehicle_color="Black", detection_date=day_str(2), detection_time="08:00:00",
        )
        self.db.insert_detection(
            plate_number="OVER12", confidence=94.0, vehicle_make="Honda", vehicle_model="Civic",
            vehicle_color="Black", detection_date=day_str(2), detection_time="14:00:00",
        )
        self.db.insert_detection(
            plate_number="OVER12", confidence=94.0, vehicle_make="Honda", vehicle_model="Civic",
            vehicle_color="Black", detection_date=day_str(2), detection_time="21:00:00",
        )

        # 3. BURST7: Untagged, 3 visits within 7 days (days -5, -3, -1), plus spaced plate + Unknown fallback
        #    Must be FEATURED and FLAGGED for By-Law 50 Review (max_visits_in_7d=3, untagged).
        self.db.insert_detection(
            plate_number="burst 7", confidence=95.0, vehicle_make="Toyota", vehicle_model="RAV4",
            vehicle_color="Silver", detection_date=day_str(5), detection_time="09:00:00",
            image_path="/app/data/downloads/burst7_old.jpg",
        )
        self.db.insert_detection(
            plate_number="BURST7", confidence=95.0, vehicle_make="Toyota", vehicle_model="RAV4",
            vehicle_color="Silver", detection_date=day_str(3), detection_time="10:00:00",
        )
        self.db.insert_detection(
            plate_number="BURST7", confidence=92.0, vehicle_make="Unknown", vehicle_model="Unknown",
            vehicle_color="Unknown", detection_date=day_str(1), detection_time="18:45:00",
            image_path="/app/data/downloads/burst7_latest.jpg",
        )

        # 3b. WATCH7: Already tagged WATCHLIST with 3 visits in 7 days -> tag takes precedence (bylaw_50_review=False)
        for d_ago in (6, 4, 2):
            self.db.insert_detection(
                plate_number="WATCH7", confidence=95.0, vehicle_make="Kia", vehicle_model="Cerato",
                vehicle_color="White", detection_date=day_str(d_ago), detection_time="10:00:00",
            )
        self.db.upsert_vehicle_tag(
            plate_number="WATCH7",
            category="WATCHLIST",
            notes="Already under review",
            tagged_by="admin@evergrand.info",
        )

        # 4. WEEKLY30: 4 visits spaced 8 days apart (-26, -18, -10, -2)
        #    max_visits_in_7d=1 -> featured in 30d, NOT flagged for By-Law 50 Cl. 3.4(b) 7-day burst.
        for d_ago in (26, 18, 10, 2):
            self.db.insert_detection(
                plate_number="WEEKLY30", confidence=93.0, vehicle_make="Mazda", vehicle_model="CX-5",
                vehicle_color="Red", detection_date=day_str(d_ago), detection_time="12:00:00",
            )

        # 5. SPARSE: 2 visits 120 days apart (-170 and -50)
        #    In 60d -> only 1 visit (excluded). In ALL -> 2 visits, NOT flagged for By-Law 50 Review.
        for d_ago in (170, 50):
            self.db.insert_detection(
                plate_number="SPARSE", confidence=91.0, vehicle_make="Ford", vehicle_model="Ranger",
                vehicle_color="White", detection_date=day_str(d_ago), detection_time="15:30:00",
            )

    def tearDown(self):
        web_app.db = self.orig_web_db
        self.tmp_dir.cleanup()

    def _login_as(self, role="COMMITTEE"):
        with self.client.session_transaction() as sess:
            sess["user_id"] = f"{role.lower()}@evergrand.info"
            sess["username"] = f"{role.lower()}@evergrand.info"
            sess["role"] = role

    def test_12h_visit_grouping_min_visits_and_bylaw_50_review(self):
        # 7 days: BURST7 (3 visits, untagged -> flagged), WATCH7 (3 visits, WATCHLIST -> suppressed), OVER12 (2 visits -> not flagged).
        # SINGLE1 (11:00 & 14:00 = 1 visit) and WEEKLY30 (only 1 visit in last 7d) are excluded!
        res_7 = self.db.get_top_vehicles(days=7, limit=10)
        self.assertEqual(res_7["min_visits"], 2)
        self.assertEqual(res_7["visit_window_hours"], 12)
        self.assertEqual(res_7["featured_vehicles"], 3)
        self.assertEqual([v["plate_number"] for v in res_7["vehicles"]], ["BURST7", "WATCH7", "OVER12"])

        burst = res_7["vehicles"][0]
        self.assertEqual(burst["visit_count"], 3)
        self.assertEqual(burst["sighting_count"], 3)
        self.assertEqual(burst["max_visits_in_7d"], 3)
        self.assertTrue(burst["bylaw_50_review"])
        self.assertIn("7-day", burst["bylaw_50_reason"])
        self.assertEqual(burst["vehicle_make"], "Toyota")
        self.assertEqual(burst["vehicle_model"], "RAV4")
        self.assertEqual(burst["vehicle_color"], "Silver")
        self.assertIsNone(burst["tag_category"])
        self.assertTrue(burst["latest_image_path"].endswith("burst7_latest.jpg"))

        watch = res_7["vehicles"][1]
        self.assertEqual(watch["tag_category"], "WATCHLIST")
        self.assertFalse(watch["bylaw_50_review"])

        over12 = res_7["vehicles"][2]
        self.assertEqual(over12["visit_count"], 2)
        self.assertEqual(over12["sighting_count"], 3)
        self.assertEqual(over12["distinct_days"], 1)
        self.assertFalse(over12["bylaw_50_review"])

        # 15 days: BURST7 (3), WATCH7 (3), OVER12 (2), WEEKLY30 (2)
        res_15 = self.db.get_top_vehicles(days=15, limit=10)
        self.assertEqual([v["plate_number"] for v in res_15["vehicles"]], ["BURST7", "WATCH7", "OVER12", "WEEKLY30"])

        # 30 days: WEEKLY30 (4 visits spaced 8d apart -> NOT flagged by 7d burst rule)
        res_30 = self.db.get_top_vehicles(days=30, limit=10)
        self.assertEqual([v["plate_number"] for v in res_30["vehicles"]], ["WEEKLY30", "BURST7", "WATCH7", "OVER12"])
        weekly_30 = res_30["vehicles"][0]
        self.assertEqual(weekly_30["visit_count"], 4)
        self.assertEqual(weekly_30["max_visits_in_7d"], 1)
        self.assertFalse(weekly_30["bylaw_50_review"])

        # 60 days: SPARSE only has 1 visit in last 60d -> excluded
        res_60 = self.db.get_top_vehicles(days=60, limit=10)
        self.assertNotIn("SPARSE", [v["plate_number"] for v in res_60["vehicles"]])

        # ALL: SPARSE now has 2 visits 120d apart -> featured, NOT flagged
        res_all = self.db.get_top_vehicles(days=None, limit=10)
        all_by_plate = {v["plate_number"]: v for v in res_all["vehicles"]}
        self.assertIn("SPARSE", all_by_plate)
        self.assertEqual(all_by_plate["SPARSE"]["visit_count"], 2)
        self.assertFalse(all_by_plate["SPARSE"]["bylaw_50_review"])
        self.assertNotIn("SINGLE1", all_by_plate)

    def test_search_by_plate_normalizes_spaces_and_case(self):
        matches = self.db.search_by_plate("BURST7")
        self.assertEqual(len(matches), 3)
        self.assertEqual(matches[0]["detection_time"], "18:45:00")

    def test_api_auth_validation_and_payload(self):
        self.assertEqual(self.client.get("/api/analytics/top-vehicles?window=7d").status_code, 401)

        self._login_as("COMMITTEE")
        self.assertEqual(self.client.get("/api/analytics/top-vehicles?window=20d").status_code, 400)
        self.assertEqual(self.client.get("/api/analytics/top-vehicles?window=30d&limit=abc").status_code, 400)
        self.assertEqual(self.client.get("/api/analytics/top-vehicles?window=30d&min_visits=bad").status_code, 400)

        res_7 = self.client.get("/api/analytics/top-vehicles?window=7d")
        self.assertEqual(res_7.status_code, 200)
        data_7 = res_7.get_json()
        self.assertEqual(data_7["window"], "7d")
        self.assertEqual(data_7["min_visits"], 2)
        self.assertEqual(data_7["visit_window_hours"], 12)
        self.assertEqual(data_7["featured_vehicles"], 3)
        top = data_7["vehicles"][0]
        self.assertEqual(top["plate_number"], "BURST7")
        self.assertEqual(top["visit_count"], 3)
        self.assertTrue(top["bylaw_50_review"])
        self.assertEqual(top["latest_file_id"], "burst7_latest")
        self.assertNotIn("latest_image_path", top)

        # min_visits=1 override includes SINGLE1
        res_min1 = self.client.get("/api/analytics/top-vehicles?window=7d&min_visits=1")
        self.assertEqual(res_min1.status_code, 200)
        plates_min1 = [v["plate_number"] for v in res_min1.get_json()["vehicles"]]
        self.assertIn("SINGLE1", plates_min1)


if __name__ == "__main__":
    unittest.main()
