import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from alpr_data.db_manager import DBManager
import alpr_mcp_server


class TestSQLiteWALHardening(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmp_dir.name) / "alpr_wal_test.db")
        self.orig_mcp_db_path = alpr_mcp_server.DB_PATH

    def tearDown(self):
        alpr_mcp_server.DB_PATH = self.orig_mcp_db_path
        self.tmp_dir.cleanup()

    def test_db_manager_enables_wal_and_busy_timeout(self):
        manager = DBManager(db_path=self.db_path)
        with closing(manager._get_connection()) as conn:
            journal_mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
            busy_timeout = conn.execute("PRAGMA busy_timeout;").fetchone()[0]
            self.assertEqual(journal_mode.lower(), "wal")
            self.assertEqual(busy_timeout, 30000)

    def test_mcp_server_connection_enables_wal_and_busy_timeout(self):
        DBManager(db_path=self.db_path)
        alpr_mcp_server.DB_PATH = self.db_path
        with closing(alpr_mcp_server._get_db_connection()) as conn:
            journal_mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
            busy_timeout = conn.execute("PRAGMA busy_timeout;").fetchone()[0]
            self.assertEqual(journal_mode.lower(), "wal")
            self.assertEqual(busy_timeout, 30000)


if __name__ == "__main__":
    unittest.main()
