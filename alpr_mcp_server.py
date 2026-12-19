"""ALPR System MCP Server v2 (SSE Transport).

Exposes live Evergrand license plate lookup, multi-filter vehicle search,
lifetime vehicle profiling, repeat-visitor parking analytics, and vehicle
tagging / watchlist management tools over Model Context Protocol.
"""

import os
import sqlite3
from contextlib import closing
from mcp.server import MCPServer

from alpr_data.db_manager import DBManager, VALID_TAG_CATEGORIES, normalize_tag_category

ALPR_MCP_INSTRUCTIONS = (
    "Evergrand ALPR live vehicle intelligence & tagging server (SP101440). "
    "Use the exposed tools for plate lookups, multi-filter searches, lifetime vehicle profiles, "
    "By-Law 50 repeat-visitor analytics, and vehicle tag/watchlist management. "
    "Valid tag categories: AUTHORISED (approved for visitor parking — contractor, tradesperson, "
    "authorised visitor, or approved resident exception), RESIDENT (Evergrand resident vehicle — "
    "not permitted in visitor parking unless AUTHORISED), VISITOR_WARNING (cautioned under By-Law 50), "
    "WATCHLIST (auto-enables instant Admin & Manager Telegram alerts on future sightings), and "
    "BANNED (prohibited vehicle; auto-enables instant Telegram alerts). "
    "When calling tag_vehicle, pass the authenticated user's email as tagged_by. "
    "Staff can manage tags in plain English (no special commands required) or via the one-tap Tag "
    "button on vehicle cards in the ALPR Portal (https://alpr.evergrand.info)."
)

# Initialize the High-Level MCP Server
server = MCPServer("ALPR-System-MCP-Server", instructions=ALPR_MCP_INSTRUCTIONS)

# Resolve absolute path to the SQLite database
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.getenv("DB_PATH", os.path.join(BASE_DIR, "data", "alpr.db"))


def _get_db_connection() -> sqlite3.Connection:
    """Opens a WAL-hardened SQLite connection with busy timeout for concurrent MCP reads."""
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=30000;")
    return conn


def _get_db_manager() -> DBManager:
    return DBManager(db_path=DB_PATH)


def _format_tag_suffix(category, notes="", alert_on_sighting=0) -> str:
    if not category:
        return ""
    alert_mark = " 🚨WATCHLIST" if alert_on_sighting else ""
    note_str = f" ({notes})" if notes else ""
    return f" | Tag: [{category}{alert_mark}]{note_str}"


@server.tool(
    name="query_vehicle_rego",
    description="Search the ALPR database for sightings of a specific vehicle license plate / registration number."
)
def query_vehicle_rego(plate_number: str) -> str:
    """
    Query the ALPR SQLite database for recent detections of a given plate number.

    Args:
        plate_number: The license plate registration string to search for.
    """
    try:
        mgr = _get_db_manager()
        rows = mgr.search_vehicles(plate_number=plate_number, limit=5)
        if not rows:
            tag = mgr.get_vehicle_tag(plate_number)
            if tag:
                return (
                    f"No sightings recorded yet for '{plate_number}', "
                    f"but it has an active tag: [{tag['category']}] {tag.get('notes') or ''}".strip()
                )
            return f"No records found for license plate '{plate_number}' in the ALPR system."

        summary = [f"Found {len(rows)} recent sighting(s) for '{plate_number}':"]
        for idx, row in enumerate(rows, 1):
            make = row["vehicle_make"] or "Unknown Make"
            model = row["vehicle_model"] or "Unknown Model"
            color = row["vehicle_color"] or "Unknown Color"
            tag_sfx = _format_tag_suffix(
                row.get("tag_category"),
                row.get("tag_notes") or "",
                row.get("alert_on_sighting") or 0,
            )
            summary.append(
                f"{idx}. {row['detection_date']} at {row['detection_time']} - "
                f"{color} {make} {model}{tag_sfx}"
            )
        return "\n".join(summary)
    except Exception as e:
        return f"Error executing ALPR database query: {str(e)}"


@server.tool(
    name="list_recent_detections",
    description="Fetch a list of the most recently detected vehicles entering the property."
)
def list_recent_detections(limit: int = 5) -> str:
    """
    Retrieve the most recent license plate detections from the ALPR logs.

    Args:
        limit: The maximum number of recent detections to return. Defaults to 5.
    """
    try:
        mgr = _get_db_manager()
        rows = mgr.search_vehicles(limit=limit)
        if not rows:
            return "No detections found in the ALPR database logs."

        summary = [f"Most recent {len(rows)} detections:"]
        for idx, row in enumerate(rows, 1):
            make = row["vehicle_make"] or "Unknown Make"
            model = row["vehicle_model"] or "Unknown Model"
            color = row["vehicle_color"] or "Unknown Color"
            tag_sfx = _format_tag_suffix(
                row.get("tag_category"),
                row.get("tag_notes") or "",
                row.get("alert_on_sighting") or 0,
            )
            summary.append(
                f"{idx}. Plate: {row['plate_number']} | {row['detection_date']} at {row['detection_time']} - "
                f"{color} {make} {model}{tag_sfx}"
            )
        return "\n".join(summary)
    except Exception as e:
        return f"Error fetching recent ALPR detections: {str(e)}"


@server.tool(
    name="search_vehicles",
    description=(
        "Multi-filter ALPR search across detections by plate substring, vehicle make, model, "
        "color, body type, and/or YYYY-MM-DD date range."
    ),
)
def search_vehicles(
    plate_number: str = "",
    make: str = "",
    model: str = "",
    color: str = "",
    body_type: str = "",
    date_from: str = "",
    date_to: str = "",
    limit: int = 15,
) -> str:
    """Search ALPR sightings using any combination of vehicle traits and date range."""
    try:
        mgr = _get_db_manager()
        rows = mgr.search_vehicles(
            plate_number=plate_number,
            make=make,
            model=model,
            color=color,
            body_type=body_type,
            date_from=date_from,
            date_to=date_to,
            limit=limit,
        )
        if not rows:
            return "No ALPR detections matched the specified search filters."

        lines = [f"Found {len(rows)} matching ALPR detection(s):"]
        for idx, r in enumerate(rows, 1):
            desc = " ".join(
                p for p in (r.get("vehicle_color"), r.get("vehicle_make"), r.get("vehicle_model"), r.get("body_type"))
                if p
            ) or "Unknown Vehicle"
            tag_sfx = _format_tag_suffix(
                r.get("tag_category"),
                r.get("tag_notes") or "",
                r.get("alert_on_sighting") or 0,
            )
            lines.append(
                f"{idx}. Plate: {r['plate_number']} | {r['detection_date']} {r['detection_time']} | {desc}{tag_sfx}"
            )
        return "\n".join(lines)
    except Exception as e:
        return f"Error searching ALPR vehicles: {str(e)}"


@server.tool(
    name="get_vehicle_profile",
    description=(
        "Get a full lifetime ALPR profile for a license plate: total sightings, distinct days visited, "
        "first/last seen timestamps, vehicle make/model/color/body type/year, average confidence, and any enforcement tags."
    ),
)
def get_vehicle_profile(plate_number: str) -> str:
    """Return a comprehensive lifetime profile and tag summary for a license plate."""
    try:
        mgr = _get_db_manager()
        profile = mgr.get_vehicle_profile(plate_number)
        if not profile:
            return f"No ALPR profile or tags found for license plate '{plate_number}'."

        tag = profile.get("tag")
        tag_line = (
            f"[{tag['category']}{' • 🚨WATCHLIST ALERT' if tag.get('alert_on_sighting') else ''}] "
            f"{tag.get('notes') or '(no notes)'}"
            if tag
            else "None (Untagged)"
        )
        lines = [
            f"Vehicle Profile: {profile['plate_number']}",
            f"- Vehicle: {profile['vehicle_color']} {profile['vehicle_make']} {profile['vehicle_model']} "
            f"({profile['body_type']}, Year: {profile['year']})",
            f"- Total Sightings: {profile['total_sightings']} across {profile['distinct_days']} distinct day(s)",
            f"- First Seen: {profile['first_seen'] or 'Never'}",
            f"- Last Seen: {profile['last_seen'] or 'Never'}",
            f"- Average Confidence: {profile['avg_confidence']}%" if profile["avg_confidence"] is not None else "- Average Confidence: N/A",
            f"- Tag / Watchlist Status: {tag_line}",
        ]
        if profile["recent_sightings"]:
            lines.append("- Recent Sightings:")
            for s in profile["recent_sightings"]:
                lines.append(f"  • {s['detection_date']} at {s['detection_time']} (conf: {s.get('confidence')}%)")
        return "\n".join(lines)
    except Exception as e:
        return f"Error retrieving vehicle profile: {str(e)}"


@server.tool(
    name="get_repeat_visitors",
    description=(
        "Identify repeat-visitor license plates detected multiple times within a rolling window "
        "(e.g., last 7, 14, or 30 days) for visitor-parking compliance and By-Law cross-referencing."
    ),
)
def get_repeat_visitors(days: int = 30, min_sightings: int = 2, limit: int = 15) -> str:
    """Return plates sighted >= min_sightings times within the last `days` days."""
    try:
        mgr = _get_db_manager()
        rows = mgr.get_repeat_visitors(days=days, min_sightings=min_sightings, limit=limit)
        if not rows:
            return f"No vehicles were detected {min_sightings}+ times in the last {days} day(s)."

        lines = [f"Repeat Visitors (last {days} day(s), >= {min_sightings} sightings):"]
        for idx, r in enumerate(rows, 1):
            desc = " ".join(
                p for p in (r.get("vehicle_color"), r.get("vehicle_make"), r.get("vehicle_model"))
                if p
            ) or "Unknown Vehicle"
            tag_sfx = _format_tag_suffix(
                r.get("tag_category"),
                r.get("tag_notes") or "",
                r.get("alert_on_sighting") or 0,
            )
            lines.append(
                f"{idx}. Plate: {r['plate_number']} | {r['sighting_count']} sighting(s) across "
                f"{r['distinct_days']} distinct day(s) | First: {r['first_seen']} | Last: {r['last_seen']} | "
                f"{desc}{tag_sfx}"
            )
        return "\n".join(lines)
    except Exception as e:
        return f"Error querying repeat visitors: {str(e)}"


@server.tool(
    name="get_vehicle_tags",
    description=(
        "List vehicle tags and watchlist entries (RESIDENT, AUTHORISED, VISITOR_WARNING, BANNED, WATCHLIST), "
        "optionally filtered by plate number or category."
    ),
)
def get_vehicle_tags(plate_number: str = "", category: str = "") -> str:
    """Return tagged/watchlisted vehicles from ALPR's SQLite ledger."""
    try:
        mgr = _get_db_manager()
        tags = mgr.list_vehicle_tags(plate_number=plate_number, category=category)
        if not tags:
            return "No vehicle tags or watchlist entries found matching the filter."

        lines = [f"Found {len(tags)} vehicle tag(s):"]
        for idx, t in enumerate(tags, 1):
            alert_badge = " 🚨WATCHLIST" if t.get("alert_on_sighting") else ""
            notes = t.get("notes") or "(no notes)"
            by_str = f" (by {t['tagged_by']})" if t.get("tagged_by") else ""
            lines.append(
                f"{idx}. {t['plate_number']} [{t['category']}{alert_badge}] — {notes}{by_str}"
            )
        return "\n".join(lines)
    except Exception as e:
        return f"Error fetching vehicle tags: {str(e)}"


@server.tool(
    name="tag_vehicle",
    description=(
        "Create or update a tag/watchlist record for a license plate in ALPR. "
        "Valid categories: AUTHORISED (approved for visitor parking), RESIDENT (resident vehicle, "
        "not permitted in visitor parking unless AUTHORISED), VISITOR_WARNING (By-Law 50 caution), "
        "WATCHLIST (auto Telegram alerts to Admin & Manager), BANNED (prohibited; auto Telegram alerts). "
        "Pass the authenticated user's email as tagged_by. Staff can also tap Tag on any vehicle card "
        "at https://alpr.evergrand.info."
    ),
)
def tag_vehicle(
    plate_number: str,
    category: str,
    notes: str = "",
    alert_on_sighting: bool = False,
    tagged_by: str = "",
) -> str:
    """Tag or watchlist a vehicle plate in ALPR's persistent SQLite ledger."""
    try:
        clean_cat = normalize_tag_category(category)
        if clean_cat not in VALID_TAG_CATEGORIES:
            return f"Invalid category '{category}'. Must be one of: {', '.join(VALID_TAG_CATEGORIES)}."

        effective_alert = True if clean_cat in ("BANNED", "WATCHLIST") else bool(alert_on_sighting)
        mgr = _get_db_manager()
        saved = mgr.upsert_vehicle_tag(
            plate_number=plate_number,
            category=clean_cat,
            notes=notes,
            alert_on_sighting=effective_alert,
            tagged_by=tagged_by,
        )
        if not saved:
            return f"Failed to save tag for plate '{plate_number}'."
        alert_str = "Real-time Telegram Watchlist Alerts ENABLED." if saved["alert_on_sighting"] else "Tag saved (no alert trigger)."
        return (
            f"Tagged plate {saved['plate_number']} as [{saved['category']}]: "
            f"{saved['notes'] or '(no notes)'}. {alert_str}"
        )
    except Exception as e:
        return f"Error tagging vehicle: {str(e)}"


@server.tool(
    name="remove_vehicle_tag",
    description=(
        "Remove an existing vehicle tag or watchlist alert from a license plate in ALPR "
        "(plain-English untagging or removing from watchlist; also available via https://alpr.evergrand.info)."
    ),
)
def remove_vehicle_tag(plate_number: str) -> str:
    """Delete a vehicle tag/watchlist entry from ALPR's SQLite ledger."""
    try:
        clean_plate = (plate_number or "").strip().upper()
        if not clean_plate:
            return "A license plate number is required to remove a tag."
        mgr = _get_db_manager()
        if mgr.delete_vehicle_tag(clean_plate):
            return f"Removed tag and any watchlist alert for plate {clean_plate}."
        return f"No active tag or watchlist entry was found for plate '{clean_plate}'."
    except Exception as e:
        return f"Error removing vehicle tag: {str(e)}"


if __name__ == "__main__":
    print("[ALPR-MCP] Starting ALPR Model Context Protocol Server v2 over SSE transport...")
    print(f"[ALPR-MCP] Targeting SQLite database at: {DB_PATH}")
    print("[ALPR-MCP] Running on http://127.0.0.1:8010")
    server.run(transport="sse", host="127.0.0.1", port=8010)
