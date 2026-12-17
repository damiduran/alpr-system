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
from main import ALPRAgent, derive_webhook_secret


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

    def test_set_webhook_enforces_timeout_and_redacts_token_on_error(self):
        bot = TelegramBot(token=self.SECRET_TOKEN)

        with patch("alpr_messaging.telegram_bot.requests.post") as mock_post:
            mock_resp = MagicMock()
            mock_resp.json.return_value = {"ok": True, "result": True}
            mock_post.return_value = mock_resp

            ok = bot.set_webhook("https://alpr.evergrand.info/api/telegram/webhook", secret_token="sec_123")
            self.assertTrue(ok)
            _, kwargs = mock_post.call_args
            self.assertEqual(kwargs["timeout"], (bot.CONNECT_TIMEOUT, bot.API_READ_TIMEOUT))
            self.assertEqual(kwargs["json"]["secret_token"], "sec_123")
            self.assertEqual(kwargs["json"]["allowed_updates"], ["message"])
            self.assertFalse(kwargs["json"]["drop_pending_updates"])

        with patch("alpr_messaging.telegram_bot.requests.post") as mock_post:
            mock_post.side_effect = requests.exceptions.ConnectionError(
                f"Failed to connect to https://api.telegram.org/bot{self.SECRET_TOKEN}/setWebhook"
            )
            buf = io.StringIO()
            with redirect_stdout(buf):
                ok = bot.set_webhook("https://alpr.evergrand.info/api/telegram/webhook", secret_token="sec_123")
            self.assertFalse(ok)
            log_output = buf.getvalue()
            self.assertNotIn(self.SECRET_TOKEN, log_output)
            self.assertIn("<REDACTED>", log_output)

    def test_webhook_endpoint_auth_dedup_and_health_mode(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "alpr_wh.db")
            with patch.dict(
                os.environ,
                {
                    "DB_PATH": db_path,
                    "AUTHORIZED_USERS": "8685332424",
                    "PUBLIC_WEBHOOK_BASE_URL": "https://alpr.evergrand.info",
                    "TELEGRAM_WEBHOOK_SECRET": "test_webhook_secret_42",
                },
            ):
                agent = ALPRAgent()

            self.assertTrue(agent.use_webhook)
            self.assertEqual(agent.webhook_url, "https://alpr.evergrand.info/api/telegram/webhook")
            self.assertEqual(agent.webhook_secret, "test_webhook_secret_42")

            alive_worker = MagicMock()
            alive_worker.is_alive.return_value = True
            agent._worker_thread = alive_worker
            agent.bot = MagicMock()
            agent.bot.set_webhook.return_value = True

            flask_app.config["AGENT_HEALTH_FN"] = agent.get_health_status
            flask_app.config["TELEGRAM_WEBHOOK_HANDLER"] = agent.enqueue_webhook_update
            flask_app.config["TELEGRAM_WEBHOOK_SECRET"] = agent.webhook_secret
            try:
                client = flask_app.test_client()

                # Before webhook registration succeeds, /health reports 503 degraded
                deg = client.get("/health")
                self.assertEqual(deg.status_code, 503)
                self.assertEqual(deg.get_json()["mode"], "webhook")
                self.assertFalse(deg.get_json()["webhook_registered"])

                # Watchdog retries webhook registration -> /health flips to 200 ok
                wd = agent.check_watchdog(allow_exit=False)
                self.assertIn("webhook", wd["restarted"])
                ok_health = client.get("/health")
                self.assertEqual(ok_health.status_code, 200)
                self.assertEqual(ok_health.get_json()["status"], "ok")
                self.assertTrue(ok_health.get_json()["webhook_registered"])

                # Missing or wrong secret token -> 401
                self.assertEqual(client.post("/api/telegram/webhook", json={"update_id": 1}).status_code, 401)
                self.assertEqual(
                    client.post(
                        "/api/telegram/webhook",
                        json={"update_id": 1},
                        headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
                    ).status_code,
                    401,
                )

                # Valid secret queues update once, deduplicates retries
                headers = {"X-Telegram-Bot-Api-Secret-Token": "test_webhook_secret_42"}
                payload = {"update_id": 7777, "message": {"chat": {"id": 8685332424}, "text": "/start"}}
                r1 = client.post("/api/telegram/webhook", json=payload, headers=headers)
                self.assertEqual(r1.status_code, 200)
                self.assertEqual(r1.get_json()["status"], "queued")
                self.assertEqual(agent.queue.qsize(), 1)

                r2 = client.post("/api/telegram/webhook", json=payload, headers=headers)
                self.assertEqual(r2.status_code, 200)
                self.assertEqual(r2.get_json()["status"], "duplicate")
                self.assertEqual(agent.queue.qsize(), 1)

                # Fail-closed 503 when secret is removed
                flask_app.config.pop("TELEGRAM_WEBHOOK_SECRET", None)
                self.assertEqual(client.post("/api/telegram/webhook", json=payload, headers=headers).status_code, 503)
            finally:
                flask_app.config.pop("AGENT_HEALTH_FN", None)
                flask_app.config.pop("TELEGRAM_WEBHOOK_HANDLER", None)
                flask_app.config.pop("TELEGRAM_WEBHOOK_SECRET", None)

    def test_derive_webhook_secret_deterministic_and_explicit(self):
        with patch.dict(os.environ, {"TELEGRAM_WEBHOOK_SECRET": ""}, clear=False):
            s1 = derive_webhook_secret(self.SECRET_TOKEN)
            s2 = derive_webhook_secret(self.SECRET_TOKEN)
            self.assertEqual(len(s1), 48)
            self.assertEqual(s1, s2)
            self.assertNotIn(self.SECRET_TOKEN, s1)
        with patch.dict(os.environ, {"TELEGRAM_WEBHOOK_SECRET": "explicit_secret_99"}, clear=False):
            self.assertEqual(derive_webhook_secret(self.SECRET_TOKEN), "explicit_secret_99")


if __name__ == "__main__":
    unittest.main()
