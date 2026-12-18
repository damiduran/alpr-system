import hmac
import os
import sqlite3
from datetime import timedelta
import requests
from flask import Flask, request, jsonify, session, send_file, redirect, url_for
from alpr_data.db_manager import DBManager, VALID_ROLES, VALID_TAG_CATEGORIES, normalize_tag_category
from alpr_data.backup_manager import R2BackupManager, is_r2_configured, get_r2_status
from PIL import Image

app = Flask(__name__, static_folder='static', static_url_path='')
app.secret_key = os.getenv('FLASK_SECRET_KEY', 'dev_key_for_alpr_dashboard_123')
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=7)
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'


@app.after_request
def add_mobile_auth_headers(response):
    """Ensure Google Identity Services OAuth popups work reliably on mobile & desktop browsers."""
    content_type = response.headers.get('Content-Type', '')
    if 'text/html' in content_type:
        response.headers.setdefault('Cross-Origin-Opener-Policy', 'same-origin-allow-popups')
    return response

# Initialize DBManager
db = DBManager()

# Define absolute paths to ensure consistent file resolution across modules
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOWNLOAD_DIR = os.path.join(BASE_DIR, 'data', 'downloads')


def get_google_client_id() -> str:
    return os.getenv('GOOGLE_CLIENT_ID', '').strip()


def get_allowed_role_for_email(email: str):
    """
    Determines the dashboard role ('COMMITTEE', 'MANAGER', or 'ADMIN') for a verified Google email
    by checking the SQLite authorized_emails table (falling back to environment variables if needed).
    """
    normalized = (email or '').strip().lower()
    if not normalized:
        return None

    db_role = db.get_email_role(normalized)
    if db_role:
        return db_role.strip().upper()

    # Fallback check against runtime environment variables (if changed after DB init)
    admin_raw = os.getenv('ALLOWED_ADMIN_EMAILS', os.getenv('ALLOWED_EMAILS', ''))
    if normalized in [e.strip().lower() for e in admin_raw.split(',') if e.strip()]:
        db.upsert_authorized_email(normalized, 'ADMIN')
        return 'ADMIN'

    manager_raw = os.getenv('ALLOWED_MANAGER_EMAILS', '')
    if normalized in [e.strip().lower() for e in manager_raw.split(',') if e.strip()]:
        db.upsert_authorized_email(normalized, 'MANAGER')
        return 'MANAGER'

    committee_raw = os.getenv('ALLOWED_COMMITTEE_EMAILS', os.getenv('ALLOWED_VIEWER_EMAILS', ''))
    if normalized in [e.strip().lower() for e in committee_raw.split(',') if e.strip()]:
        db.upsert_authorized_email(normalized, 'COMMITTEE')
        return 'COMMITTEE'

    return None


def verify_google_id_token(token: str, client_id: str) -> dict:
    """
    Verifies a Google Identity Services ID token via Google's tokeninfo endpoint.
    Raises ValueError on invalid token/audience, or RuntimeError on network failure.
    """
    try:
        res = requests.get(
            "https://oauth2.googleapis.com/tokeninfo",
            params={"id_token": token},
            timeout=10.0
        )
    except Exception as e:
        raise RuntimeError(f"Failed to reach Google token verification service: {e}")

    if res.status_code != 200:
        raise ValueError("Invalid Google credential token.")

    token_info = res.json()
    if token_info.get("aud") != client_id:
        raise ValueError("Token audience mismatch.")

    if token_info.get("email_verified") not in ("true", True):
        raise ValueError("Google account email is not verified.")

    return token_info

# Helper decorator for login check
def login_required(f):
    from functools import wraps
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify({"error": "Unauthorized. Please log in."}), 401
        return f(*args, **kwargs)
    return decorated_function

# Helper decorator for manager or admin check (Tier 2 & Tier 3: can delete sightings)
def manager_or_admin_required(f):
    from functools import wraps
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify({"error": "Unauthorized. Please log in."}), 401
        if (session.get('role') or '').upper() not in ('MANAGER', 'ADMIN'):
            return jsonify({"error": "Forbidden. Manager or Admin access required."}), 403
        return f(*args, **kwargs)
    return decorated_function

# Helper decorator for admin check (Tier 3: can manage users & permissions)
def admin_required(f):
    from functools import wraps
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify({"error": "Unauthorized. Please log in."}), 401
        if (session.get('role') or '').upper() != 'ADMIN':
            return jsonify({"error": "Forbidden. Admin access required."}), 403
        return f(*args, **kwargs)
    return decorated_function

# Serve SPA & PWA Assets
@app.route('/')
def index():
    # If the user is not logged in, we serve the SPA which defaults to the login view.
    # The client-side JS handles checking /api/auth/me to decide what screen to display.
    return send_file(os.path.join(app.static_folder, 'index.html'))


@app.route('/health', methods=['GET'])
def health_check():
    health_fn = app.config.get('AGENT_HEALTH_FN')
    if callable(health_fn):
        status = health_fn()
        code = 200 if status.get('status') == 'ok' else 503
        return jsonify(status), code
    return jsonify({"status": "ok", "agent_attached": False}), 200


@app.route('/api/telegram/webhook', methods=['POST'])
def telegram_webhook():
    """
    Fail-closed Telegram Bot webhook receiver.
    Verifies X-Telegram-Bot-Api-Secret-Token in constant time and hands the update
    off asynchronously to ALPRAgent's deduplicated worker queue.
    """
    expected_secret = (app.config.get('TELEGRAM_WEBHOOK_SECRET') or '').strip()
    if not expected_secret:
        return jsonify({"error": "Telegram webhook is not configured on this server."}), 503

    provided_secret = (request.headers.get('X-Telegram-Bot-Api-Secret-Token') or '').strip()
    if not provided_secret or not hmac.compare_digest(provided_secret, expected_secret):
        return jsonify({"error": "Unauthorized webhook secret token."}), 401

    handler = app.config.get('TELEGRAM_WEBHOOK_HANDLER')
    if not callable(handler):
        return jsonify({"error": "ALPR agent webhook handler is not attached."}), 503

    update = request.get_json(silent=True)
    if not isinstance(update, dict):
        return jsonify({"error": "Invalid JSON update payload."}), 400

    result = handler(update)
    return jsonify({"ok": True, **(result if isinstance(result, dict) else {})}), 200


@app.route('/manifest.json')
def serve_manifest():
    return send_file(
        os.path.join(app.static_folder, 'manifest.json'),
        mimetype='application/manifest+json'
    )


@app.route('/sw.js')
def serve_service_worker():
    resp = send_file(
        os.path.join(app.static_folder, 'sw.js'),
        mimetype='application/javascript'
    )
    resp.headers['Service-Worker-Allowed'] = '/'
    resp.headers['Cache-Control'] = 'no-cache'
    return resp

# --- AUTH API (Google OAuth 2.0) ---

@app.route('/api/auth/config', methods=['GET'])
def auth_config():
    return jsonify({
        "google_client_id": get_google_client_id()
    })

@app.route('/api/auth/google', methods=['POST'])
def auth_google():
    data = request.get_json() or {}
    token = (data.get('credential') or '').strip()
    if not token:
        return jsonify({"error": "Google credential token is required."}), 400

    client_id = get_google_client_id()
    if not client_id:
        return jsonify({
            "error": "Google Authentication is not configured on this server (missing GOOGLE_CLIENT_ID)."
        }), 500

    try:
        token_info = verify_google_id_token(token, client_id)
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 503
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    email = token_info.get("email", "").strip().lower()
    role = get_allowed_role_for_email(email)
    if not role:
        return jsonify({"error": f"Unauthorized email address: {email}"}), 403

    session.permanent = True
    session['user_id'] = email
    session['username'] = email
    session['role'] = role
    return jsonify({
        "message": "Login successful",
        "user": {
            "username": email,
            "role": role
        }
    })

@app.route('/api/auth/logout', methods=['POST'])
def auth_logout():
    session.clear()
    return jsonify({"message": "Logout successful"})

@app.route('/api/auth/me', methods=['GET'])
def auth_me():
    if 'user_id' in session:
        # Refresh role from DB in case an Admin promoted/demoted or revoked this user
        current_role = get_allowed_role_for_email(session['username'])
        if not current_role:
            session.clear()
            return jsonify({"authenticated": False}), 200
        session['role'] = current_role
        return jsonify({
            "authenticated": True,
            "user": {
                "username": session['username'],
                "role": session['role']
            }
        })
    return jsonify({"authenticated": False}), 200


# --- USER & PERMISSION MANAGEMENT API (Admin Only - Tier 3) ---

@app.route('/api/users', methods=['GET'])
@admin_required
def list_users():
    return jsonify(db.list_authorized_emails())


@app.route('/api/users', methods=['POST'])
@admin_required
def upsert_user():
    data = request.get_json() or {}
    email = (data.get('email') or '').strip().lower()
    role = (data.get('role') or '').strip().upper()
    telegram_id = data.get('telegram_id')

    if not email or '@' not in email:
        return jsonify({"error": "A valid Google email address is required."}), 400
    if role not in VALID_ROLES:
        return jsonify({"error": "Role must be 'COMMITTEE', 'MANAGER', or 'ADMIN'."}), 400

    if telegram_id is not None:
        telegram_id = str(telegram_id).strip()
        if telegram_id and not telegram_id.isdigit():
            return jsonify({"error": "Telegram User ID must contain only digits (e.g. 1234567890)."}), 400

    # Prevent an admin from accidentally demoting their own logged-in account
    if email == session.get('username', '').lower() and role != 'ADMIN':
        return jsonify({"error": "You cannot demote your own active Admin account."}), 400

    if db.upsert_authorized_email(email, role, telegram_id=telegram_id):
        return jsonify({
            "message": f"Saved {email} ({role})",
            "users": db.list_authorized_emails()
        })
    return jsonify({"error": "Failed to save user permission."}), 500


@app.route('/api/users', methods=['DELETE'])
@admin_required
def delete_user():
    data = request.get_json() or {}
    email = (data.get('email') or '').strip().lower()
    if not email:
        return jsonify({"error": "Email address is required."}), 400

    if email == session.get('username', '').lower():
        return jsonify({"error": "You cannot remove your own active Admin account."}), 400

    if db.remove_authorized_email(email):
        return jsonify({
            "message": f"Removed access for {email}",
            "users": db.list_authorized_emails()
        })
    return jsonify({"error": "User not found or could not be removed."}), 404


# --- CROSS-AGENT IDENTITY SYNC API (Phase 2.11: EVIE -> ALPR Fail-Closed Bearer Auth) ---
# Uses unified Evergrand canonical roles directly (COMMITTEE / MANAGER / ADMIN) — zero role mapping.


def _verify_identity_sync_bearer():
    """Fail-closed constant-time Bearer token check for cross-agent identity sync."""
    expected = os.getenv("EVERGRAND_IDENTITY_SYNC_TOKEN", "").strip()
    if not expected:
        return jsonify({"error": "Identity sync is not configured on this server (missing EVERGRAND_IDENTITY_SYNC_TOKEN)."}), 503

    auth_header = (request.headers.get("Authorization") or "").strip()
    if not auth_header.startswith("Bearer "):
        return jsonify({"error": "Unauthorized. Missing Bearer token."}), 401

    provided = auth_header[7:].strip()
    if not provided or not hmac.compare_digest(provided, expected):
        return jsonify({"error": "Unauthorized. Invalid identity sync token."}), 401
    return None


@app.route('/api/internal/identity-sync', methods=['GET', 'POST'])
def internal_identity_sync():
    """
    Authenticated internal endpoint allowing EVIE's Admin User Registry to provision,
    update, bulk-reconcile, or revoke ALPR web & Telegram user access in real time.
    """
    auth_err = _verify_identity_sync_bearer()
    if auth_err is not None:
        return auth_err

    if request.method == 'GET':
        return jsonify({
            "status": "ok",
            "users": db.list_authorized_emails()
        })

    data = request.get_json(silent=True) or {}
    action = (data.get("action") or "upsert").strip().lower()

    if action == "upsert":
        email = (data.get("email") or "").strip().lower()
        role = (data.get("role") or "").strip().upper()
        telegram_id = data.get("telegram_id")

        if not email or "@" not in email:
            return jsonify({"error": "A valid email address is required."}), 400
        if role not in VALID_ROLES:
            return jsonify({"error": "Invalid role. Expected 'COMMITTEE', 'MANAGER', or 'ADMIN'."}), 400
        if telegram_id is not None:
            telegram_id = str(telegram_id).strip()
            if telegram_id and not telegram_id.isdigit():
                return jsonify({"error": "Telegram User ID must contain digits only."}), 400

        if not db.upsert_authorized_email(email, role, telegram_id=telegram_id):
            return jsonify({"error": "Failed to sync user into ALPR database."}), 500
        return jsonify({
            "status": "synced",
            "action": "upsert",
            "email": email,
            "role": role,
            "telegram_id": telegram_id,
        })

    if action == "delete":
        email = (data.get("email") or "").strip().lower()
        if not email or "@" not in email:
            return jsonify({"error": "A valid email address is required."}), 400

        # Protect bootstrap primary admin emails from accidental remote deletion
        protected_admins = [
            e.strip().lower()
            for e in os.getenv("ALLOWED_ADMIN_EMAILS", os.getenv("ALLOWED_EMAILS", "")).split(",")
            if e.strip()
        ]
        if email in protected_admins:
            return jsonify({"error": "Cannot remotely delete a protected bootstrap Admin account."}), 400

        removed = db.remove_authorized_email(email)
        return jsonify({
            "status": "deleted" if removed else "not_found",
            "action": "delete",
            "email": email,
            "removed": removed,
        })

    if action == "bulk_sync":
        users_list = data.get("users")
        if not isinstance(users_list, list):
            return jsonify({"error": "Field 'users' must be a list of user objects."}), 400

        synced = []
        skipped = []
        for item in users_list:
            if not isinstance(item, dict):
                skipped.append({"reason": "invalid_entry"})
                continue
            email = (item.get("email") or "").strip().lower()
            role = (item.get("role") or "").strip().upper()
            tg_val = item.get("telegram_id")
            if tg_val is not None:
                tg_val = str(tg_val).strip()
                if tg_val and not tg_val.isdigit():
                    skipped.append({"email": email, "reason": "invalid_telegram_id"})
                    continue
            if not email or "@" not in email or role not in VALID_ROLES:
                skipped.append({"email": email, "reason": "invalid_email_or_role"})
                continue
            if db.upsert_authorized_email(email, role, telegram_id=tg_val):
                synced.append({"email": email, "role": role, "telegram_id": tg_val or ""})
            else:
                skipped.append({"email": email, "reason": "db_error"})

        return jsonify({
            "status": "ok",
            "action": "bulk_sync",
            "synced_count": len(synced),
            "skipped_count": len(skipped),
            "synced": synced,
            "skipped": skipped,
            "total_alpr_users": len(db.list_authorized_emails()),
        })

    return jsonify({"error": f"Unsupported sync action: '{action}'. Expected 'upsert', 'delete', or 'bulk_sync'."}), 400

# --- VEHICLE TAGS & WATCHLIST API (ALPR v2) ---

@app.route('/api/tags', methods=['GET'])
@login_required
def list_tags_api():
    plate = request.args.get('plate', '').strip()
    category = request.args.get('category', '').strip()
    return jsonify(db.list_vehicle_tags(plate_number=plate, category=category))


@app.route('/api/tags', methods=['POST'])
@manager_or_admin_required
def upsert_tag_api():
    data = request.get_json(silent=True) or {}
    plate = (data.get('plate_number') or '').strip().upper()
    category = normalize_tag_category(data.get('category') or '')
    notes = (data.get('notes') or '').strip()
    alert_on_sighting = data.get('alert_on_sighting')
    if not plate:
        return jsonify({"error": "plate_number is required."}), 400
    if category not in VALID_TAG_CATEGORIES:
        return jsonify({"error": f"category must be one of {', '.join(VALID_TAG_CATEGORIES)}."}), 400
    saved = db.upsert_vehicle_tag(
        plate_number=plate,
        category=category,
        notes=notes,
        alert_on_sighting=alert_on_sighting,
        tagged_by=session.get('username', ''),
    )
    if not saved:
        return jsonify({"error": "Failed to save vehicle tag."}), 500
    return jsonify({"status": "ok", "tag": saved})


@app.route('/api/tags', methods=['DELETE'])
@manager_or_admin_required
def delete_tag_api():
    data = request.get_json(silent=True) or {}
    plate = (request.args.get('plate_number') or data.get('plate_number') or '').strip().upper()
    if not plate:
        return jsonify({"error": "plate_number is required."}), 400
    if db.delete_vehicle_tag(plate):
        return jsonify({"status": "deleted", "plate_number": plate})
    return jsonify({"error": "Tag not found."}), 404


# --- AUTOMATED CLOUDFLARE R2 BACKUP API (Admin Only) ---

@app.route('/api/admin/backup/status', methods=['GET'])
@admin_required
def admin_backup_status():
    return jsonify(get_r2_status())


@app.route('/api/admin/backup', methods=['POST'])
@admin_required
def admin_trigger_backup():
    if not is_r2_configured():
        return jsonify({"error": "Cloudflare R2 backup credentials are not configured."}), 503
    try:
        data = request.get_json(silent=True) or {}
        include_images = bool(data.get("include_images", True))
        result = R2BackupManager().run_backup(
            db_path=db.db_path,
            download_dir=DOWNLOAD_DIR,
            include_images=include_images,
        )
        return jsonify(result)
    except Exception as exc:
        return jsonify({"error": f"Backup failed: {exc}"}), 500


# --- DETECTIONS & ANALYTICS API ---

TOP_VEHICLE_WINDOWS = {
    "7d": ("7d", 7),
    "7": ("7d", 7),
    "15d": ("15d", 15),
    "15": ("15d", 15),
    "30d": ("30d", 30),
    "30": ("30d", 30),
    "60d": ("60d", 60),
    "60": ("60d", 60),
    "90d": ("90d", 90),
    "90": ("90d", 90),
    "all": ("all", None),
}


@app.route('/api/analytics/top-vehicles', methods=['GET'])
@login_required
def get_top_vehicles_api():
    raw_window = (request.args.get('window', '30d') or '30d').strip().lower()
    if raw_window not in TOP_VEHICLE_WINDOWS:
        return jsonify({
            "error": "Invalid window parameter. Expected '7d', '15d', '30d', '60d', '90d', or 'all'."
        }), 400

    canonical_window, days = TOP_VEHICLE_WINDOWS[raw_window]

    raw_limit = (request.args.get('limit', '10') or '10').strip()
    try:
        limit = max(1, min(int(raw_limit), 50))
    except ValueError:
        return jsonify({"error": "Invalid limit parameter. Expected an integer between 1 and 50."}), 400

    raw_min_visits = (request.args.get('min_visits', '2') or '2').strip()
    try:
        min_visits = max(1, min(int(raw_min_visits), 50))
    except ValueError:
        return jsonify({"error": "Invalid min_visits parameter. Expected an integer between 1 and 50."}), 400

    result = db.get_top_vehicles(days=days, limit=limit, min_visits=min_visits)
    vehicles = []
    for item in result.get("vehicles", []):
        image_path = item.get("latest_image_path") or ""
        latest_file_id = os.path.basename(image_path).replace('.jpg', '') if image_path else None
        vehicles.append({
            "rank": item.get("rank"),
            "plate_number": item.get("plate_number"),
            "visit_count": item.get("visit_count"),
            "sighting_count": item.get("sighting_count"),
            "distinct_days": item.get("distinct_days"),
            "max_visits_in_7d": item.get("max_visits_in_7d"),
            "max_visits_in_30d": item.get("max_visits_in_30d"),
            "bylaw_50_review": bool(item.get("bylaw_50_review")),
            "bylaw_50_reason": item.get("bylaw_50_reason") or "",
            "first_seen": item.get("first_seen"),
            "last_seen": item.get("last_seen"),
            "vehicle_color": item.get("vehicle_color"),
            "vehicle_make": item.get("vehicle_make"),
            "vehicle_model": item.get("vehicle_model"),
            "tag_category": item.get("tag_category"),
            "tag_notes": item.get("tag_notes"),
            "alert_on_sighting": item.get("alert_on_sighting"),
            "latest_detection_id": item.get("latest_detection_id"),
            "latest_file_id": latest_file_id,
        })

    return jsonify({
        "window": canonical_window,
        "days": result.get("days"),
        "cutoff_date": result.get("cutoff_date"),
        "min_visits": result.get("min_visits", min_visits),
        "visit_window_hours": result.get("visit_window_hours", 12),
        "total_sightings": result.get("total_sightings", 0),
        "unique_vehicles": result.get("unique_vehicles", 0),
        "featured_vehicles": result.get("featured_vehicles", len(vehicles)),
        "vehicles": vehicles,
    })


@app.route('/api/analytics/user-submissions', methods=['GET'])
@admin_required
def get_user_submissions_api():
    """ADMIN-only analytics: quantity of ALPR submissions per user across consistent rolling timeframes."""
    raw_window = (request.args.get('window', '30d') or '30d').strip().lower()
    if raw_window not in TOP_VEHICLE_WINDOWS:
        return jsonify({
            "error": "Invalid window parameter. Expected '7d', '15d', '30d', '60d', '90d', or 'all'."
        }), 400

    canonical_window, days = TOP_VEHICLE_WINDOWS[raw_window]
    result = db.get_submissions_by_user(days=days)
    return jsonify({
        "window": canonical_window,
        "days": result.get("days"),
        "cutoff_date": result.get("cutoff_date"),
        "total_submissions": result.get("total_submissions", 0),
        "attributed_submissions": result.get("attributed_submissions", 0),
        "unattributed_submissions": result.get("unattributed_submissions", 0),
        "active_submitters": result.get("active_submitters", 0),
        "users": result.get("users", []),
    })


@app.route('/api/detections', methods=['GET'])
@login_required
def get_detections():
    # Fetch filter options from query parameters
    plate_filter = request.args.get('plate', '').strip()
    is_admin = (session.get('role') or '').upper() == 'ADMIN'
    submitted_by_filter = request.args.get('submitted_by', '').strip() if is_admin else ''
    raw_window = (request.args.get('window', '') or '').strip().lower() if is_admin else ''
    days_filter = None
    if raw_window:
        if raw_window not in TOP_VEHICLE_WINDOWS:
            return jsonify({
                "error": "Invalid window parameter. Expected '7d', '15d', '30d', '60d', '90d', or 'all'."
            }), 400
        _, days_filter = TOP_VEHICLE_WINDOWS[raw_window]

    if plate_filter or submitted_by_filter or days_filter is not None:
        raw_detections = db.get_detections_filtered(
            plate_number=plate_filter,
            submitted_by=submitted_by_filter,
            days=days_filter,
        )
    else:
        raw_detections = db.get_all_detections()
        
    # Optional column filtering requested by user
    selected_columns = request.args.get('columns', '').strip()
    if selected_columns:
        columns_list = [col.strip() for col in selected_columns.split(',') if col.strip()]
    else:
        columns_list = []
        
    # Index active vehicle tags by normalized plate for O(1) enrichment across sightings
    tags_by_plate = {}
    for tag in db.list_vehicle_tags():
        norm_plate = "".join((tag.get("plate_number") or "").upper().split())
        if norm_plate:
            tags_by_plate[norm_plate] = tag

    processed = []
    for item in raw_detections:
        # Resolve vehicle photo filename
        image_path = item.get('image_path', '')
        file_id = None
        if image_path:
            file_id = os.path.basename(image_path).replace('.jpg', '')

        norm_plate = "".join((item.get('plate_number') or "").upper().split())
        tag_info = tags_by_plate.get(norm_plate)

        # Build base record
        record = {
            "id": item.get('id'),
            "plate_number": item.get('plate_number'),
            "confidence": item.get('confidence'),
            "vehicle_make": item.get('vehicle_make'),
            "vehicle_model": item.get('vehicle_model'),
            "vehicle_color": item.get('vehicle_color'),
            "body_type": item.get('body_type'),
            "orientation": item.get('orientation'),
            "year": item.get('year'),
            "detection_date": item.get('detection_date'),
            "detection_time": item.get('detection_time'),
            "file_id": file_id,
            "tag_category": tag_info.get("category") if tag_info else None,
            "tag_notes": tag_info.get("notes") if tag_info else "",
            "alert_on_sighting": tag_info.get("alert_on_sighting") if tag_info else 0,
        }
        
        # If columns_list is specified, filter keys (always keep id, file_id & tag metadata for UI actions)
        if columns_list:
            filtered_record = {
                "id": record["id"],
                "file_id": record["file_id"],
                "tag_category": record["tag_category"],
                "tag_notes": record["tag_notes"],
                "alert_on_sighting": record["alert_on_sighting"],
            }
            for col in columns_list:
                if col in record:
                    filtered_record[col] = record[col]
            processed.append(filtered_record)
        else:
            processed.append(record)
            
    return jsonify(processed)

@app.route('/api/detections/delete', methods=['POST'])
@manager_or_admin_required
def delete_detections():
    data = request.get_json() or {}
    ids = data.get('ids', [])
    if not ids:
        return jsonify({"error": "No IDs provided"}), 400
    
    success = db.delete_detections(ids)
    if success:
        return jsonify({"message": f"Successfully deleted {len(ids)} records"})
    return jsonify({"error": "Failed to delete records"}), 500

@app.route('/api/detections/export', methods=['GET'])
@login_required
def export_detections():
    import csv
    import io
    from flask import Response
    
    ids_filter = request.args.get('ids', '').strip()
    plate_filter = request.args.get('plate', '').strip()
    is_admin = (session.get('role') or '').upper() == 'ADMIN'
    submitted_by_filter = request.args.get('submitted_by', '').strip() if is_admin else ''
    raw_window = (request.args.get('window', '') or '').strip().lower() if is_admin else ''
    days_filter = TOP_VEHICLE_WINDOWS[raw_window][1] if raw_window in TOP_VEHICLE_WINDOWS else None
    
    if ids_filter:
        try:
            id_list = [int(i.strip()) for i in ids_filter.split(',') if i.strip()]
            all_detections = db.get_all_detections()
            detections = [d for d in all_detections if d.get('id') in id_list]
        except Exception as e:
            print(f"Error parsing IDs for export: {e}")
            detections = []
    elif plate_filter or submitted_by_filter or days_filter is not None:
        detections = db.get_detections_filtered(
            plate_number=plate_filter,
            submitted_by=submitted_by_filter,
            days=days_filter,
        )
    else:
        detections = db.get_all_detections()
        
    output = io.StringIO()
    if not detections:
        # Empty export with headers
        headers = ["id", "plate_number", "confidence", "vehicle_make", "vehicle_model", "vehicle_color", "body_type", "orientation", "year", "detection_date", "detection_time", "image_path"]
        writer = csv.writer(output)
        writer.writerow(headers)
    else:
        writer = csv.DictWriter(output, fieldnames=detections[0].keys())
        writer.writeheader()
        writer.writerows(detections)
        
    response = Response(output.getvalue(), mimetype='text/csv')
    response.headers["Content-Disposition"] = "attachment; filename=alpr_detections_export.csv"
    return response

# --- MEDIA SERVICE API ---

@app.route('/api/media/full/<file_id>', methods=['GET'])
@login_required
def serve_full_image(file_id):
    # Sanitize file_id to prevent directory traversal
    file_id = os.path.basename(file_id)
    image_path = os.path.join(DOWNLOAD_DIR, f"{file_id}.jpg")
    
    if os.path.exists(image_path):
        return send_file(image_path, mimetype='image/jpeg')
    return jsonify({"error": "Image not found"}), 404

@app.route('/api/media/thumbnail/<file_id>', methods=['GET'])
@login_required
def serve_thumbnail(file_id):
    # Sanitize file_id
    file_id = os.path.basename(file_id)
    source_path = os.path.join(DOWNLOAD_DIR, f"{file_id}.jpg")
    
    if not os.path.exists(source_path):
        return jsonify({"error": "Source image not found"}), 404
        
    # Paths for thumbnails
    thumb_dir = os.path.join(DOWNLOAD_DIR, 'thumbnails')
    os.makedirs(thumb_dir, exist_ok=True)
    thumb_path = os.path.join(thumb_dir, f"{file_id}.jpg")
    
    # Generate thumbnail on-the-fly if it does not exist
    if not os.path.exists(thumb_path):
        try:
            with Image.open(source_path) as img:
                # Resize keeping aspect ratio or crop-to-square (we will crop to square 150x150 for clean layout)
                width, height = img.size
                min_dim = min(width, height)
                
                # Crop to square
                left = (width - min_dim) / 2
                top = (height - min_dim) / 2
                right = (width + min_dim) / 2
                bottom = (height + min_dim) / 2
                
                img_cropped = img.crop((left, top, right, bottom))
                img_cropped.thumbnail((150, 150), Image.Resampling.LANCZOS)
                img_cropped.save(thumb_path, "JPEG", quality=85)
        except Exception as e:
            # Fallback to source image if thumbnailing fails
            print(f"Error creating thumbnail: {e}")
            return send_file(source_path, mimetype='image/jpeg')
            
    return send_file(thumb_path, mimetype='image/jpeg')

if __name__ == '__main__':
    # Start app on port 8080
    app.run(host='0.0.0.0', port=8080, debug=True)
