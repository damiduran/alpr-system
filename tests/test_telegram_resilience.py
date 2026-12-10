import io
import os
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from unittest.mock import MagicMock, patch

import requests

from alpr_messaging.telegram_bot import TelegramBot
from alpr_perception.plate_recognizer import PlateRecognizerClient
from alpr_perception.rekor_client import RekorClient
from alpr_web.app import app as flask_app
from main import ALPRAgent


class TestTelegramAndPollerResilience(unittest.TestCase):
    SECRET_TOKEN = "999999:SUPER_SECRET_BOT_TOKEN_XYZ"

    def test_get_updates_enforces_timeout_and_redacts_token_on_error(self):
        bot = TelegramBot(token=self.SECRET_TOKEN)

        with patch("alpr_messaging.telegram_bot.requests.get") as mock_get:
            mock_resp = MagicMock()
            mock_resp.raise_for_status.side_effect = requests.exceptions.HTTPError(
                f"502 Server Error for url: https://api.telegram.org/bot{self.SECRET_TOKEN}/getUpdates"
            )
            mock_get.return_value = mock_resp

            buf = io.StringIO()
            with redirect_stdout(buf):
                updates = bot.get_updates()

            self.assertEqual(updates, [])
            _, kwargs = mock_get.call_args
            self.assertEqual(kwargs["timeout"], (bot.CONNECT_TIMEOUT, bot.POLL_READ_TIMEOUT))
            log_output = buf.getvalue()
            self.assertNotIn(self.SECRET_TOKEN, log_output)
            self.assertIn("<REDACTED>", log_output)

    def test_get_updates_handles_read_timeout_gracefully(self):
        bot = TelegramBot(token=self.SECRET_TOKEN)

        with patch("alpr_messaging.telegram_bot.requests.get", side_effect=requests.exceptions.ReadTimeout("timed out")) as mock_get:
            updates = bot.get_updates()

        self.assertEqual(updates, [])
        _, kwargs = mock_get.call_args
        self.assertIsNotNone(kwargs["timeout"])

    def test_send_message_enforces_timeout_and_redacts_error(self):
        bot = TelegramBot(token=self.SECRET_TOKEN)

        with patch("alpr_messaging.telegram_bot.requests.post") as mock_post:
            mock_post.side_effect = requests.exceptions.ConnectionError(
                f"Connection reset for https://api.telegram.org/bot{self.SECRET_TOKEN}/sendMessage"
            )
            with self.assertRaises(RuntimeError) as ctx:
                bot.send_message(12345, "hello")

            self.assertNotIn(self.SECRET_TOKEN, str(ctx.exception))
            self.assertIn("<REDACTED>", str(ctx.exception))
            _, kwargs = mock_post.call_args
            self.assertEqual(kwargs["timeout"], (bot.CONNECT_TIMEOUT, bot.API_READ_TIMEOUT))

    def test_download_file_enforces_timeouts_and_handles_failure(self):
        bot = TelegramBot(token=self.SECRET_TOKEN)

        with patch("alpr_messaging.telegram_bot.requests.get", side_effect=requests.exceptions.ReadTimeout("stalled")) as mock_get:
            with tempfile.TemporaryDirectory() as tmpdir:
                out = bot.download_file("file_123", os.path.join(tmpdir, "img.jpg"))

        self.assertIsNone(out)
        _, kwargs = mock_get.call_args
        self.assertEqual(kwargs["timeout"], (bot.CONNECT_TIMEOUT, bot.API_READ_TIMEOUT))

    def test_perception_clients_enforce_http_timeouts(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            img_path = os.path.join(tmpdir, "car.jpg")
            with open(img_path, "wb") as f:
                f.write(b"\xff\xd8\xff\xd9")

            pr_client = PlateRecognizerClient(api_token="pr_test", regions="au")
            with patch("alpr_perception.plate_recognizer.requests.post") as mock_pr:
                mock_resp = MagicMock()
                mock_resp.json.return_value = {"results": []}
                mock_pr.return_value = mock_resp
                pr_client.recognize_file(img_path)
                _, kwargs = mock_pr.call_args
                self.assertEqual(kwargs["timeout"], (10, 30))

            rk_client = RekorClient(secret_key="rk_test")
            with patch("alpr_perception.rekor_client.requests.post") as mock_rk:
                mock_resp = MagicMock()
                mock_resp.json.return_value = {"results": []}
                mock_rk.return_value = mock_resp
                rk_client.recognize_file(img_path)
                _, kwargs = mock_rk.call_args
                self.assertEqual(kwargs["timeout"], (10, 30))

    def test_watchdog_and_health_endpoint_report_degraded_on_stall(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "alpr.db")
            with patch.dict(os.environ, {"DB_PATH": db_path, "AUTHORIZED_USERS": "8685332424"}):
                agent = ALPRAgent()

            alive_thread = MagicMock()
            alive_thread.is_alive.return_value = True
            agent._poller_thread = alive_thread
            agent._worker_thread = alive_thread
            agent.last_poll_heartbeat = time.monotonic()

            flask_app.config["AGENT_HEALTH_FN"] = agent.get_health_status
            try:
                client = flask_app.test_client()
                ok_res = client.get("/health")
                self.assertEqual(ok_res.status_code, 200)
                self.assertEqual(ok_res.get_json()["status"], "ok")

                # Simulate poller stall beyond warn threshold
                agent.last_poll_heartbeat = time.monotonic() - (agent.poller_stall_warn_seconds + 30)
                deg_res = client.get("/health")
                self.assertEqual(deg_res.status_code, 503)
                self.assertEqual(deg_res.get_json()["status"], "degraded")

                wd = agent.check_watchdog(allow_exit=False)
                self.assertTrue(wd["stalled"])
            finally:
                flask_app.config.pop("AGENT_HEALTH_FN", None)

    def test_process_update_handles_download_failure_and_image_document(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "alpr.db")
            with patch.dict(os.environ, {"DB_PATH": db_path, "AUTHORIZED_USERS": "8685332424"}):
                agent = ALPRAgent()

            agent.bot = MagicMock()
            agent.perception = MagicMock()
            agent.bot.download_file.return_value = None

            update = {
                "update_id": 1001,
                "message": {
                    "date": 1796881699,
                    "chat": {"id": 8685332424},
                    "document": {
                        "file_id": "doc_img_123",
                        "mime_type": "image/jpeg",
                    },
                },
            }

            with patch("main.DOWNLOAD_DIR", tmpdir):
                agent.process_update(update)

            agent.perception.recognize_file.assert_not_called()
            sent_texts = [call.args[1] for call in agent.bot.send_message.call_args_list]
            self.assertTrue(any("Image received" in t for t in sent_texts))
            self.assertTrue(any("Could not download image" in t for t in sent_texts))


if __name__ == "__main__":
    unittest.main()
