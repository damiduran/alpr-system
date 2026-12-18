import os
import time
import csv
import hashlib
import hmac
import threading
import pytz
from collections import deque
from queue import Queue
from datetime import datetime
from alpr_messaging.telegram_bot import TelegramBot
from alpr_perception.factory import get_alpr_provider
from alpr_data.db_manager import DBManager
from alpr_data.backup_manager import R2BackupManager, is_r2_configured, get_r2_status

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DOWNLOAD_DIR = os.path.join(BASE_DIR, 'data', 'downloads')


def derive_webhook_secret(bot_token: str = "") -> str:
    """
    Returns TELEGRAM_WEBHOOK_SECRET if explicitly configured, otherwise derives a
    deterministic 48-char hex secret from TELEGRAM_TOKEN (valid for Telegram's
    X-Telegram-Bot-Api-Secret-Token header across restarts).
    """
    explicit = os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip()
    if explicit:
        return explicit
    token = (bot_token or os.getenv("TELEGRAM_TOKEN", "")).strip()
    if not token or token == "None":
        return ""
    return hmac.new(token.encode("utf-8"), b"alpr-telegram-webhook-v1", hashlib.sha256).hexdigest()[:48]


def run_web_server(port, health_provider=None, webhook_handler=None, webhook_secret=None):
    print(f"--- [SYSTEM] Starting Unified ASGI Server (Flask + MCP) on port {port} ---", flush=True)
    import uvicorn
    from starlette.applications import Starlette
    from starlette.middleware.wsgi import WSGIMiddleware
    from alpr_web.app import app as flask_app
    from alpr_mcp_server import server as mcp_server

    if health_provider is not None:
        flask_app.config['AGENT_HEALTH_FN'] = health_provider
    if webhook_handler is not None:
        flask_app.config['TELEGRAM_WEBHOOK_HANDLER'] = webhook_handler
    if webhook_secret:
        flask_app.config['TELEGRAM_WEBHOOK_SECRET'] = webhook_secret
    
    # Create the root Starlette application
    asgi_app = Starlette()
    
    # Mount the MCP server's SSE application at /mcp
    # Pass host="0.0.0.0" to prevent DNS rebinding check failures (HTTP 421) under cloud ingress load balancers
    asgi_app.mount("/mcp", mcp_server.sse_app(host="0.0.0.0"))
    
    # Mount the Flask WSGI application at the root /
    asgi_app.mount("/", WSGIMiddleware(flask_app))
    
    # Run the server using uvicorn on host 0.0.0.0
    uvicorn.run(asgi_app, host='0.0.0.0', port=port, log_level="info")


def load_env():
    print("--- [SYSTEM] Initializing environment... ---")
    if os.path.exists('.env'):
        with open('.env') as f:
            for line in f:
                if '=' in line:
                    k, v = line.strip().split('=', 1)
                    os.environ[k] = v
    else:
        print("--- [SYSTEM] No .env file found. Using platform environment variables. ---")

class ALPRAgent:
    def __init__(self):
        print("--- [AGENT] Creating ALPR Agent instance... ---")
        load_env()
        
        # Load authorized users from .env
        auth_users_str = os.getenv("AUTHORIZED_USERS", "")
        self.authorized_users = [int(uid.strip()) for uid in auth_users_str.split(",") if uid.strip()]
        if self.authorized_users:
            print(f"--- [SECURITY] Authorization active. Allowed IDs: {self.authorized_users} ---")
        else:
            print("--- [SECURITY] WARNING: No AUTHORIZED_USERS set. Bot is public! ---")

        # Note: self.bot and self.perception are initialized in run() to catch FATAL errors
        self.db = DBManager()
        self.queue = Queue()
        self.running = True
        self.last_poll_heartbeat = time.monotonic()
        self._poller_thread = None
        self._worker_thread = None
        self.poller_stall_warn_seconds = int(os.getenv("POLLER_STALL_WARN_SECONDS", "120"))
        self.poller_stall_exit_seconds = int(os.getenv("POLLER_STALL_EXIT_SECONDS", "300"))

        # Event-driven Telegram webhook mode (enabled automatically when PUBLIC_WEBHOOK_BASE_URL is set)
        self.public_webhook_base_url = os.getenv("PUBLIC_WEBHOOK_BASE_URL", "").strip().rstrip("/")
        self.use_webhook = bool(self.public_webhook_base_url)
        self.webhook_url = f"{self.public_webhook_base_url}/api/telegram/webhook" if self.use_webhook else ""
        self.webhook_secret = derive_webhook_secret() if self.use_webhook else ""
        self.webhook_registered = False
        self.last_webhook_at = None
        self._seen_update_ids = deque(maxlen=500)
        self._dedup_lock = threading.Lock()

    def enqueue_webhook_update(self, update: dict) -> dict:
        """Thread-safe deduplicated handoff from Flask webhook route to the worker queue."""
        update_id = update.get("update_id")
        if update_id is not None:
            with self._dedup_lock:
                if update_id in self._seen_update_ids:
                    return {"status": "duplicate"}
                self._seen_update_ids.append(update_id)
        self.last_webhook_at = time.monotonic()
        self.queue.put(update)
        return {"status": "queued"}

    def register_webhook(self) -> bool:
        """Registers the live HTTPS webhook endpoint with Telegram Bot API."""
        if not self.use_webhook or not self.webhook_url:
            return False
        if not self.webhook_secret:
            self.webhook_secret = derive_webhook_secret(getattr(self.bot, "token", ""))
        ok = self.bot.set_webhook(
            self.webhook_url,
            secret_token=self.webhook_secret,
            drop_pending_updates=False,
        )
        self.webhook_registered = bool(ok)
        return self.webhook_registered

    def poller(self):
        print("--- [THREADS] Polling thread active. ---", flush=True)
        while self.running:
            try:
                updates = self.bot.get_updates()
                self.last_poll_heartbeat = time.monotonic()
                for update in updates:
                    self.queue.put(update)
                    self.bot.offset = update['update_id'] + 1
            except Exception as e:
                self.last_poll_heartbeat = time.monotonic()
                print(f"--- [ERROR] Polling error: {e} ---", flush=True)
                time.sleep(4) # Extra wait on error

            # Consistent heartbeat delay
            time.sleep(1)

    def worker(self):
        print("--- [THREADS] Worker thread active. ---", flush=True)
        while self.running:
            update = self.queue.get()
            try:
                self.process_update(update)
            except Exception as e:
                print(f"--- [ERROR] Processing error: {e} ---", flush=True)
            self.queue.task_done()

    def get_health_status(self) -> dict:
        worker_alive = bool(self._worker_thread and self._worker_thread.is_alive())
        if self.use_webhook:
            healthy = self.running and worker_alive and self.webhook_registered
            seconds_since_webhook = (
                round(time.monotonic() - self.last_webhook_at, 1)
                if self.last_webhook_at is not None
                else None
            )
            return {
                "status": "ok" if healthy else "degraded",
                "agent_attached": True,
                "mode": "webhook",
                "webhook_registered": self.webhook_registered,
                "worker_alive": worker_alive,
                "seconds_since_last_webhook": seconds_since_webhook,
                "queue_size": self.queue.qsize(),
            }

        seconds_since_poll = round(time.monotonic() - self.last_poll_heartbeat, 1)
        poller_alive = bool(self._poller_thread and self._poller_thread.is_alive())
        healthy = (
            self.running
            and poller_alive
            and worker_alive
            and seconds_since_poll <= self.poller_stall_warn_seconds
        )
        return {
            "status": "ok" if healthy else "degraded",
            "agent_attached": True,
            "mode": "polling",
            "poller_alive": poller_alive,
            "worker_alive": worker_alive,
            "seconds_since_last_poll": seconds_since_poll,
            "queue_size": self.queue.qsize(),
        }

    def check_watchdog(self, allow_exit: bool = True) -> dict:
        """Monitors worker (and poller or webhook registration), restarting dead threads."""
        restarted = []
        if self._worker_thread is not None and not self._worker_thread.is_alive():
            print("--- [WATCHDOG] Worker thread stopped unexpectedly; restarting... ---", flush=True)
            self._worker_thread = threading.Thread(target=self.worker, daemon=True)
            self._worker_thread.start()
            restarted.append("worker")

        if self.use_webhook:
            if not self.webhook_registered and hasattr(self, "bot") and self.bot is not None:
                print("--- [WATCHDOG] Telegram webhook not yet registered; retrying setWebhook... ---", flush=True)
                if self.register_webhook():
                    restarted.append("webhook")
            return {"restarted": restarted, "stalled": False, "mode": "webhook"}

        if self._poller_thread is not None and not self._poller_thread.is_alive():
            print("--- [WATCHDOG] Poller thread stopped unexpectedly; restarting... ---", flush=True)
            self.last_poll_heartbeat = time.monotonic()
            self._poller_thread = threading.Thread(target=self.poller, daemon=True)
            self._poller_thread.start()
            restarted.append("poller")

        elapsed = time.monotonic() - self.last_poll_heartbeat
        stalled = False
        if elapsed > self.poller_stall_exit_seconds:
            stalled = True
            print(
                f"--- [WATCHDOG-FATAL] Poller stalled for {elapsed:.1f}s "
                f"(limit {self.poller_stall_exit_seconds}s); exiting for container restart. ---",
                flush=True,
            )
            if allow_exit:
                os._exit(1)
        elif elapsed > self.poller_stall_warn_seconds:
            stalled = True
            print(
                f"--- [WATCHDOG-WARN] Poller has not completed a cycle in {elapsed:.1f}s. ---",
                flush=True,
            )

        return {"restarted": restarted, "stalled": stalled, "elapsed_seconds": round(elapsed, 1), "mode": "polling"}

    def run(self):
        print("--- [STARTUP] ALPR Agent initiating... ---", flush=True)
        try:
            # Test initialization to catch config errors early
            self.bot = TelegramBot()
            self.perception = get_alpr_provider()
            if self.use_webhook and not self.webhook_secret:
                self.webhook_secret = derive_webhook_secret(self.bot.token)
            print("--- [STARTUP] Bot and Perception Engine ready. ---", flush=True)
        except Exception as e:
            print(f"--- [FATAL] Agent configuration error: {e} ---", flush=True)
            self.running = False
            return

        # Start Web Dashboard Server (which handles Railway health checks on /health and Telegram webhook)
        port = int(os.getenv("PORT", 8080))
        threading.Thread(
            target=run_web_server,
            args=(
                port,
                self.get_health_status,
                self.enqueue_webhook_update if self.use_webhook else None,
                self.webhook_secret if self.use_webhook else None,
            ),
            daemon=True,
        ).start()

        print("--- [STARTUP] Spinning up background threads... ---", flush=True)
        self._worker_thread = threading.Thread(target=self.worker, daemon=True)
        self._worker_thread.start()
        threading.Thread(target=self.backup_scheduler, daemon=True).start()

        if self.use_webhook:
            print(f"--- [STARTUP] Running in event-driven Telegram WEBHOOK mode ({self.webhook_url}). ---", flush=True)
            time.sleep(1)
            self.register_webhook()
        else:
            print("--- [STARTUP] Running in Telegram long-POLLING mode (PUBLIC_WEBHOOK_BASE_URL unset). ---", flush=True)
            self.last_poll_heartbeat = time.monotonic()
            self._poller_thread = threading.Thread(target=self.poller, daemon=True)
            self._poller_thread.start()

        print("--- [STARTUP] Agent is now fully operational and monitoring. ---", flush=True)
        last_watchdog_check = time.monotonic()
        while self.running:
            time.sleep(1)
            if time.monotonic() - last_watchdog_check >= 15:
                self.check_watchdog(allow_exit=True)
                last_watchdog_check = time.monotonic()

    def _is_admin_chat(self, chat_id) -> bool:
        admin_ids = self.db.get_admin_telegram_ids()
        if str(chat_id) in admin_ids:
            return True
        if not admin_ids and self.authorized_users and int(chat_id) == int(self.authorized_users[0]):
            return True
        return False

    def _format_backup_summary(self, res: dict, trigger_label: str = "Scheduled") -> str:
        kb = round(res.get("db_gz_bytes", 0) / 1024, 1)
        counts = res.get("counts") or {}
        return (
            f"☁️ ALPR R2 Backup Complete ({trigger_label})\n\n"
            f"• Bucket: {res.get('bucket')}\n"
            f"• DB Snapshot: {kb} KB ({counts.get('detections', 0)} detections, "
            f"{counts.get('authorized_emails', 0)} users, {counts.get('vehicle_tags', 0)} tags)\n"
            f"• Images: +{res.get('images_uploaded', 0)} new "
            f"({res.get('images_total_in_r2', 0)} total mirrored)\n"
            f"• Pruned Old DBs: {res.get('pruned_db_snapshots', 0)}\n"
            f"• Duration: {res.get('duration_seconds', 0)}s"
        )

    def backup_scheduler(self):
        """Runs an automated WAL-safe R2 backup once daily at BACKUP_HOUR_AEST (default 2:00 AM Sydney)."""
        if not is_r2_configured():
            print("--- [BACKUP] Cloudflare R2 credentials not set; daily backup scheduler inactive. ---")
            return
        cfg = get_r2_status()
        target_hour = cfg["schedule_hour_aest"]
        print(f"--- [BACKUP] Daily Cloudflare R2 backup scheduler active (hour={target_hour:02d}:00 AEST, bucket={cfg['bucket']}). ---")
        syd_tz = pytz.timezone("Australia/Sydney")
        last_backup_date = None

        while self.running:
            try:
                now_syd = datetime.now(syd_tz)
                today_str = now_syd.strftime("%Y-%m-%d")
                if now_syd.hour == target_hour and last_backup_date != today_str:
                    print(f"--- [BACKUP] Starting scheduled daily R2 backup for {today_str}... ---")
                    res = R2BackupManager().run_backup(db_path=self.db.db_path, download_dir=DOWNLOAD_DIR)
                    last_backup_date = today_str
                    summary = self._format_backup_summary(res, trigger_label="Daily 02:00 AEST")
                    print(f"--- [BACKUP] {summary.splitlines()[0]} (db={res['db_key']}, +{res['images_uploaded']} imgs) ---")
                    admin_ids = self.db.get_admin_telegram_ids() or ([str(self.authorized_users[0])] if self.authorized_users else [])
                    for admin_id in admin_ids:
                        try:
                            self.bot.send_message(int(admin_id), summary)
                        except Exception as tg_err:
                            print(f"--- [BACKUP-WARN] Could not notify admin {admin_id}: {tg_err} ---")
            except Exception as exc:
                print(f"--- [BACKUP-ERROR] Scheduled R2 backup failed: {exc} ---")
                admin_ids = self.db.get_admin_telegram_ids() or ([str(self.authorized_users[0])] if self.authorized_users else [])
                for admin_id in admin_ids:
                    try:
                        self.bot.send_message(int(admin_id), f"⚠️ ALPR Daily R2 Backup Failed:\n{str(exc)[:300]}")
                    except Exception:
                        pass
                # Avoid tight retry loop on persistent failure; retry next hour
                time.sleep(3600)
                continue
            time.sleep(60)

    def is_user_authorized(self, chat_id) -> bool:
        """Checks if a Telegram chat_id is authorized via SQLite authorized_emails or fallback .env AUTHORIZED_USERS."""
        if self.db.is_telegram_id_authorized(chat_id):
            return True
        if self.authorized_users and chat_id in self.authorized_users:
            return True
        return False

    def check_and_notify_watchlist(self, detection_result, det_date, det_time, uploader_chat_id=None, tag=None) -> int:
        """
        Checks if a detected license plate matches an active watchlist/banned tag and broadcasts
        high-priority Telegram alerts to all registered ADMIN and MANAGER Telegram IDs.
        Returns the number of alert messages sent.
        """
        plate = (detection_result or {}).get("plate", "")
        if not plate:
            return 0
        active_tag = tag if tag is not None else self.db.get_vehicle_tag(plate)
        if not active_tag:
            return 0
        if not active_tag.get("alert_on_sighting") and active_tag.get("category") not in ("BANNED", "WATCHLIST"):
            return 0

        recipient_ids = self.db.get_watchlist_alert_telegram_ids()
        if not recipient_ids and self.authorized_users:
            recipient_ids = [str(self.authorized_users[0])]

        veh_desc = " ".join(
            p for p in (
                detection_result.get("color"),
                detection_result.get("make"),
                detection_result.get("model"),
            )
            if p and str(p).lower() != "unknown"
        ) or "Unknown Vehicle"
        notes = active_tag.get("notes") or "No enforcement notes."
        alert_text = (
            f"🚨 WATCHLIST ALERT — {active_tag['plate_number']} [{active_tag['category']}]\n\n"
            f"• Time (AEST): {det_date} {det_time}\n"
            f"• Vehicle: {veh_desc}\n"
            f"• Notes: {notes}"
        )
        sent = 0
        for recipient_id in recipient_ids:
            try:
                self.bot.send_message(int(recipient_id), alert_text)
                sent += 1
            except Exception as exc:
                print(f"--- [WATCHLIST-ERROR] Failed alerting staff {recipient_id}: {exc} ---")
        return sent

    def process_update(self, update):
        message = update.get('message', {})
        chat_id = message.get('chat', {}).get('id')
        if not chat_id:
            return

        # Security: Check if user is authorized in DB or .env fallback
        if not self.is_user_authorized(chat_id):
            print(f"--- [SECURITY] Unauthorized access attempt from ID: {chat_id} ---")
            try:
                self.bot.send_message(
                    chat_id,
                    f"🔒 Access restricted. Please ask an Evergrand Admin to add your Telegram User ID ({chat_id}) in the ALPR Dashboard."
                )
            except Exception:
                pass
            return

        is_image_doc = (
            'document' in message
            and str(message['document'].get('mime_type', '')).lower().startswith('image/')
        )
        if 'photo' in message or is_image_doc:
            # Convert UTC timestamp from Telegram to AEST (Australia/Sydney)
            utc_date = datetime.fromtimestamp(message['date'], tz=pytz.UTC)
            aest_date = utc_date.astimezone(pytz.timezone('Australia/Sydney'))
            det_date = aest_date.strftime('%Y-%m-%d')
            det_time = aest_date.strftime('%H:%M:%S')
            if 'photo' in message:
                file_id = message['photo'][-1]['file_id']
            else:
                file_id = message['document']['file_id']
            print(f"--- [PHOTO] Received image from chat_id={chat_id} file_id={file_id} ---", flush=True)
            self.bot.send_message(chat_id, "📸 Image received. Analyzing vehicle...")
            os.makedirs(DOWNLOAD_DIR, exist_ok=True)
            local_path = os.path.join(DOWNLOAD_DIR, f"{file_id}.jpg")
            downloaded = self.bot.download_file(file_id, local_path)
            if not downloaded or not os.path.exists(local_path):
                print(f"--- [PHOTO-ERROR] Failed to download file_id={file_id} for chat_id={chat_id} ---", flush=True)
                self.bot.send_message(chat_id, "⚠️ Could not download image from Telegram. Please try sending it again.")
                return
            raw_response = self.perception.recognize_file(local_path)
            result = self.perception.parse_best_result(raw_response)
            if result:
                sender = message.get('from') or {}
                submitter_tg_id = str(sender.get('id') or chat_id).strip()
                submitter_name = " ".join(
                    p for p in (sender.get('first_name'), sender.get('last_name')) if p
                ).strip()
                if not submitter_name and sender.get('username'):
                    submitter_name = f"@{sender['username']}"
                linked_user = self.db.get_user_by_telegram_id(submitter_tg_id)
                submitter_email = linked_user['email'] if linked_user else ''

                db_id = self.db.insert_detection(
                    plate_number=result['plate'],
                    confidence=result['confidence'],
                    vehicle_make=result['make'],
                    vehicle_model=result['model'],
                    vehicle_color=result['color'],
                    body_type=result.get('body_type'),
                    orientation=result.get('orientation'),
                    year=result.get('year'),
                    detection_date=det_date,
                    detection_time=det_time,
                    image_path=local_path,
                    raw_json=raw_response,
                    submitted_by_telegram_id=submitter_tg_id,
                    submitted_by_email=submitter_email,
                    submitted_by_name=submitter_name,
                )
                print(f"--- [PHOTO] Processed image for chat_id={chat_id}: plate={result['plate']} db_id={db_id} ---", flush=True)
                if db_id:
                    tag = self.db.get_vehicle_tag(result['plate'])
                    tag_notice = ""
                    if tag:
                        tag_notice = f"\n🏷️ Tag: [{tag['category']}] {tag.get('notes') or ''}".rstrip()
                    self.bot.send_message(chat_id, f"✅ Detected: {result['plate']} (Saved){tag_notice}")
                    self.check_and_notify_watchlist(result, det_date, det_time, uploader_chat_id=chat_id, tag=tag)
                else:
                    self.bot.send_message(chat_id, f"✅ Detected: {result['plate']} (⚠️ Failed to save to DB)")
            else:
                print(f"--- [PHOTO] No plate detected for chat_id={chat_id} (error={raw_response.get('error') if isinstance(raw_response, dict) else None}) ---", flush=True)
                self.bot.send_message(chat_id, "❌ No plate detected.")
        elif 'text' in message:
            text = message['text']
            if text == '/start':
                self.bot.send_message(chat_id, "Hello! I am your ALPR Agent.")
            elif text.startswith('/search'):
                parts = text.split(' ', 1)
                if len(parts) > 1:
                    results = self.db.search_by_plate(parts[1])
                    if results:
                        response = "🔍 Results:\n" + "\n".join([f"- {r['plate_number']} on {r['detection_date']} at {r['detection_time']}" for r in results])
                        self.bot.send_message(chat_id, response)
                    else:
                        self.bot.send_message(chat_id, "No sightings found.")
            elif text == '/backup':
                if not self._is_admin_chat(chat_id):
                    self.bot.send_message(chat_id, "🚫 Access denied: `/backup` is restricted to Evergrand Admins.")
                elif not is_r2_configured():
                    self.bot.send_message(chat_id, "⚠️ Cloudflare R2 backup is not configured on this server.")
                else:
                    self.bot.send_message(chat_id, "☁️ Starting WAL-safe R2 backup (DB + new images)...")
                    try:
                        res = R2BackupManager().run_backup(db_path=self.db.db_path, download_dir=DOWNLOAD_DIR)
                        self.bot.send_message(chat_id, self._format_backup_summary(res, trigger_label="Manual"))
                    except Exception as e:
                        print(f"--- [BACKUP-ERROR] Manual backup failed: {e} ---")
                        self.bot.send_message(chat_id, f"❌ Backup failed: {str(e)[:250]}")
            elif text == '/export':
                detections = self.db.get_all_detections()
                if detections:
                    csv_path = 'detections_export.csv'
                    try:
                        with open(csv_path, 'w', newline='') as f:
                            writer = csv.DictWriter(f, fieldnames=detections[0].keys())
                            writer.writeheader()
                            writer.writerows(detections)
                        self.bot.send_message(chat_id, f"📊 Exporting {len(detections)} records...")
                        self.bot.send_document(chat_id, csv_path)
                    except Exception as e:
                        print(f"--- [ERROR] Export failed: {e} ---")
                        self.bot.send_message(chat_id, "❌ Export failed due to internal error.")
                else:
                    self.bot.send_message(chat_id, "📭 No detection data available to export.")

if __name__ == "__main__":
    agent = ALPRAgent()
    agent.run()
