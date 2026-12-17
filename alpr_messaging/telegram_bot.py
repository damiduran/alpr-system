import requests
import time
import os

class TelegramBot:
    """
    Messaging Module: A simple Telegram bot using polling via requests.
    This acts as the agent's 'Ears' and 'Eyes'.
    """
    CONNECT_TIMEOUT = 10
    POLL_TIMEOUT = 30
    POLL_READ_TIMEOUT = 45
    API_READ_TIMEOUT = 20
    FILE_READ_TIMEOUT = 60

    def __init__(self, token=None):
        self.token = token or os.getenv('TELEGRAM_TOKEN')
        if not self.token or self.token == 'None':
            raise ValueError("TELEGRAM_TOKEN is missing or invalid. Check your environment variables.")
        self.base_url = f"https://api.telegram.org/bot{self.token}"
        self.offset = 0

    def _sanitize_error(self, exc) -> str:
        msg = str(exc)
        if self.token:
            msg = msg.replace(self.token, "<REDACTED>")
        return msg

    def get_updates(self):
        url = f"{self.base_url}/getUpdates"
        params = {'offset': self.offset, 'timeout': self.POLL_TIMEOUT}
        try:
            response = requests.get(
                url,
                params=params,
                timeout=(self.CONNECT_TIMEOUT, self.POLL_READ_TIMEOUT),
            )
            response.raise_for_status()
            data = response.json()
            if data.get("ok"):
                return data.get("result", [])
            return []
        except requests.exceptions.Timeout:
            print("Error getting updates: Telegram long-poll request timed out; retrying.", flush=True)
            return []
        except Exception as e:
            print(f"Error getting updates: {self._sanitize_error(e)}", flush=True)
            return []

    def send_message(self, chat_id, text):
        url = f"{self.base_url}/sendMessage"
        payload = {'chat_id': chat_id, 'text': text}
        try:
            res = requests.post(
                url,
                json=payload,
                timeout=(self.CONNECT_TIMEOUT, self.API_READ_TIMEOUT),
            )
            res.raise_for_status()
            return res.json()
        except Exception as e:
            sanitized = self._sanitize_error(e)
            print(f"Error sending message to {chat_id}: {sanitized}", flush=True)
            raise RuntimeError(sanitized) from None

    def send_document(self, chat_id, document_path):
        url = f"{self.base_url}/sendDocument"
        try:
            with open(document_path, 'rb') as doc:
                files = {'document': doc}
                data = {'chat_id': chat_id}
                res = requests.post(
                    url,
                    data=data,
                    files=files,
                    timeout=(self.CONNECT_TIMEOUT, self.FILE_READ_TIMEOUT),
                )
                res.raise_for_status()
                print(f"Telegram sendDocument status: {res.status_code}", flush=True)
                return res.json()
        except Exception as e:
            print(f"send_document exception: {self._sanitize_error(e)}", flush=True)
            return None

    def download_file(self, file_id, destination):
        try:
            # 1. Get file path
            url = f"{self.base_url}/getFile"
            meta_res = requests.get(
                url,
                params={'file_id': file_id},
                timeout=(self.CONNECT_TIMEOUT, self.API_READ_TIMEOUT),
            )
            meta_res.raise_for_status()
            res = meta_res.json()
            if not res.get("ok"):
                return None

            file_path = res["result"]["file_path"]
            # 2. Download the file
            download_url = f"https://api.telegram.org/file/bot{self.token}/{file_path}"
            file_res = requests.get(
                download_url,
                timeout=(self.CONNECT_TIMEOUT, self.FILE_READ_TIMEOUT),
            )
            file_res.raise_for_status()

            with open(destination, 'wb') as f:
                f.write(file_res.content)
            return destination
        except Exception as e:
            print(f"download_file exception for {file_id}: {self._sanitize_error(e)}", flush=True)
            return None

    def set_webhook(self, webhook_url: str, secret_token: str = "", drop_pending_updates: bool = False) -> bool:
        """Registers an HTTPS webhook endpoint with Telegram Bot API (timeout-enforced & token-redacted)."""
        url = f"{self.base_url}/setWebhook"
        payload = {
            "url": webhook_url,
            "allowed_updates": ["message"],
            "drop_pending_updates": bool(drop_pending_updates),
        }
        if secret_token:
            payload["secret_token"] = secret_token
        try:
            res = requests.post(
                url,
                json=payload,
                timeout=(self.CONNECT_TIMEOUT, self.API_READ_TIMEOUT),
            )
            res.raise_for_status()
            data = res.json()
            if data.get("ok"):
                print(f"--- [TELEGRAM] Webhook registered successfully: {webhook_url} ---", flush=True)
                return True
            print(f"--- [TELEGRAM-ERROR] setWebhook rejected: {data.get('description', 'unknown error')} ---", flush=True)
            return False
        except Exception as e:
            print(f"--- [TELEGRAM-ERROR] setWebhook failed: {self._sanitize_error(e)} ---", flush=True)
            return False

    def get_webhook_info(self):
        """Fetches current Telegram webhook registration metadata."""
        url = f"{self.base_url}/getWebhookInfo"
        try:
            res = requests.get(
                url,
                timeout=(self.CONNECT_TIMEOUT, self.API_READ_TIMEOUT),
            )
            res.raise_for_status()
            data = res.json()
            if data.get("ok"):
                return data.get("result", {})
            return None
        except Exception as e:
            print(f"--- [TELEGRAM-ERROR] getWebhookInfo failed: {self._sanitize_error(e)} ---", flush=True)
            return None
