#!/usr/bin/env python3
"""
Attach a Zoom meeting note to the matching Zoho CRM Event as a Note.

Flow for a given Zoom MEETING_ID:
  - Use Zoom API to get meeting recording metadata (start_time, duration).
  - Compute a time window around the Zoom meeting.
  - Fetch Zoho CRM Events in that window.
  - (For now) match by start time only, since your calendar is cleanly aligned.
  - Read the .note.md file generated for this meeting.
  - Create a Note on the matched Event with the note content.

Usage:
  python3 zoom_to_zoho_note.py MEETING_ID

Safety:
  - Only ADD Notes. Never edit or delete.
"""
import os
import sys
import json
import datetime as dt
import urllib.request
import urllib.parse
import urllib.error

SECRETS_PATH = "/home/mooseondaloosebot/.openclaw/workspace/secrets/local.env"
DOWNLOAD_DIR = os.path.expanduser("~/Downloads")


def load_env():
    vals = {}
    with open(SECRETS_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            vals[k.strip()] = v.strip()
    return vals


# --- Zoom helpers ---

def get_zoom_access_token(env):
    url = "https://zoom.us/oauth/token"
    params = {
        "grant_type": "account_credentials",
        "account_id": env["ZOOM_ACCOUNT_ID"],
    }
    data = urllib.parse.urlencode(params).encode("utf-8")

    import base64

    auth_str = f"{env['ZOOM_CLIENT_ID']}:{env['ZOOM_CLIENT_SECRET']}".encode("utf-8")
    auth_b64 = base64.b64encode(auth_str).decode("utf-8")

    headers = {
        "Authorization": f"Basic {auth_b64}",
        "Content-Type": "application/x-www-form-urlencoded",
    }

    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
        return payload["access_token"]


def encode_zoom_id(meeting_id: str) -> str:
    """Zoom expects meeting UUIDs to be double-URL-encoded.

    Numerical meeting IDs are unaffected by urlencoding, so a single call here
    covers both cases.
    """
    return urllib.parse.quote(meeting_id, safe="")


def get_zoom_meeting_recording(env, meeting_id: str) -> dict:
    token = get_zoom_access_token(env)
    encoded_id = encode_zoom_id(meeting_id)
    base_url = f"https://api.zoom.us/v2/meetings/{encoded_id}/recordings"
    headers = {"Authorization": f"Bearer {token}"}
    req = urllib.request.Request(base_url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def get_zoom_participant_emails(env, meeting_id: str) -> set[str]:
    """Return the set of participant email addresses (lowercased) for a meeting."""
    emails: set[str] = set()
    token = get_zoom_access_token(env)
    encoded_id = encode_zoom_id(meeting_id)
    base = f"https://api.zoom.us/v2/past_meetings/{encoded_id}/participants"
    next_token = None

    while True:
        params = {"page_size": "100"}
        if next_token:
            params["next_page_token"] = next_token
        url = base + "?" + urllib.parse.urlencode(params)
        headers = {"Authorization": f"Bearer {token}"}
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8")
            print("Warning: could not fetch Zoom participants:", body, file=sys.stderr)
            break

        for participant in payload.get("participants", []) or []:
            email = participant.get("user_email") or participant.get("email")
            if email:
                emails.add(email.strip().lower())

        next_token = payload.get("next_page_token")
        if not next_token:
            break

    return emails


# --- Zoho CRM helpers ---

def get_zoho_access_token(env):
    params = {
        "grant_type": "refresh_token",
        "client_id": env["ZOHO_CRM_CLIENT_ID"],
        "client_secret": env["ZOHO_CRM_CLIENT_SECRET"],
        "refresh_token": env["ZOHO_CRM_REFRESH_TOKEN"],
    }
    data = urllib.parse.urlencode(params).encode("utf-8")
    req = urllib.request.Request(
        "https://accounts.zoho.com/oauth/v2/token", data=data, method="POST"
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
        return payload["access_token"]


def list_events_in_window(env, start_iso: str, end_iso: str):
    """List Events whose Start_DateTime falls between start_iso and end_iso.

    To avoid fighting Zoho's criteria syntax, we fetch a page of Events
    and filter them locally by Start_DateTime.
    """
    base = env.get("ZOHO_CRM_BASE_URL", "https://www.zohoapis.com")
    access_token = get_zoho_access_token(env)
    headers = {"Authorization": f"Zoho-oauthtoken {access_token}"}

    fields = "Subject,Start_DateTime,End_DateTime,Start_Date,End_Date,Who_Id,What_Id"
    params = {
        "per_page": "200",
        "fields": fields,
    }

    url = base + "/crm/v4/Events?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8")
        print("Error listing Events:", body, file=sys.stderr)
        return []

    records = data.get("data", [])
    if not records:
        return []

    # Filter locally by Start_DateTime
    from datetime import datetime
    results = []
    try:
        window_start = datetime.fromisoformat(start_iso)
        window_end = datetime.fromisoformat(end_iso)
    except Exception:
        # If parsing fails, just return all records
        return records

    for r in records:
        s = r.get("Start_DateTime") or r.get("Start_Date")
        if not s:
            continue
        try:
            es = datetime.fromisoformat(s)
        except Exception:
            continue
        if window_start <= es <= window_end:
            results.append(r)

    return results


def create_note_on_event(env, event_id: str, title: str, content: str):
    """Create a Note on the given Event. ADD only, no edits/deletes."""
    base = env.get("ZOHO_CRM_BASE_URL", "https://www.zohoapis.com")
    access_token = get_zoho_access_token(env)
    headers = {
        "Authorization": f"Zoho-oauthtoken {access_token}",
        "Content-Type": "application/json",
    }

    payload = {
        "data": [
            {
                "Note_Title": title,
                "Note_Content": content,
                "Parent_Id": event_id,
                "se_module": "Events",
            }
        ]
    }

    url = base + "/crm/v4/Notes"
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST"
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = resp.read().decode("utf-8")
        print("Note create response:", body)


def get_contact_details(env, contact_id: str, cache: dict[str, dict | None]) -> dict | None:
    if not contact_id:
        return None
    if contact_id in cache:
        return cache[contact_id]

    base = env.get("ZOHO_CRM_BASE_URL", "https://www.zohoapis.com")
    access_token = get_zoho_access_token(env)
    headers = {"Authorization": f"Zoho-oauthtoken {access_token}"}
    url = f"{base}/crm/v4/Contacts/{contact_id}?fields=Full_Name,First_Name,Last_Name,Email,Secondary_Email"

    try:
        req = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8")
        print(f"Warning: could not fetch contact {contact_id}: {body}", file=sys.stderr)
        cache[contact_id] = None
        return None

    data = payload.get("data", [])
    if not data:
        cache[contact_id] = None
        return None

    rec = data[0]
    email = rec.get("Email") or rec.get("Secondary_Email")
    if email:
        email = email.strip().lower()
    name = rec.get("Full_Name") or " ".join(filter(None, [rec.get("First_Name"), rec.get("Last_Name")])).strip() or None
    cache[contact_id] = {"email": email, "name": name}
    return cache[contact_id]


def iso_from_zoom_time(zoom_time_str: str) -> dt.datetime:
    """Zoom gives start_time like '2026-02-23T21:30:31Z'. Convert to aware datetime in local tz.

    For now, treat 'Z' as UTC and convert to America/Toronto (-05:00 or -04:00).
    """
    # Parse as UTC
    if zoom_time_str.endswith("Z"):
        zoom_time_str = zoom_time_str[:-1] + "+00:00"
    dt_utc = dt.datetime.fromisoformat(zoom_time_str)
    # Convert to local timezone (Toronto). On this machine, system tz is America/Toronto.
    # We'll use astimezone() without specifying tz, relying on system local tz.
    return dt_utc.astimezone()


def main():
    if len(sys.argv) < 2:
        print("Usage: python3 zoom_to_zoho_note.py MEETING_ID", file=sys.stderr)
        sys.exit(1)

    meeting_id = sys.argv[1]

    env = load_env()

    # --- Load Zoom meeting recording metadata ---
    try:
        rec_json = get_zoom_meeting_recording(env, meeting_id)
    except Exception as e:
        print(f"Error fetching Zoom recording: {e}", file=sys.stderr)
        sys.exit(1)

    participant_emails = get_zoom_participant_emails(env, meeting_id)

    start_time_str = rec_json.get("start_time") or rec_json.get("start_time_utc")
    duration_min = rec_json.get("duration", 0)  # in minutes

    if not start_time_str:
        print("Zoom recording missing start_time; cannot match to CRM.", file=sys.stderr)
        sys.exit(1)

    try:
        start_dt_local = iso_from_zoom_time(start_time_str)
    except Exception as e:
        print(f"Error parsing Zoom start_time '{start_time_str}': {e}", file=sys.stderr)
        sys.exit(1)

    # Compute an end time from duration
    end_dt_local = start_dt_local + dt.timedelta(minutes=duration_min or 30)

    # Define a +/- 1 hour window around the meeting
    window_start = (start_dt_local - dt.timedelta(hours=1)).isoformat()
    window_end = (end_dt_local + dt.timedelta(hours=1)).isoformat()

    print("Zoom start local:", start_dt_local.isoformat())
    print("Zoom end   local:", end_dt_local.isoformat())
    print("Search window:", window_start, "to", window_end)

    # --- Find matching Event in Zoho CRM ---
    events = list_events_in_window(env, window_start, window_end)
    if not events:
        print("No Events found in CRM in this window; not attaching any note.")
        sys.exit(0)

    # Prefer Events whose time window overlaps the Zoom meeting; fall back to nearest start time.
    def event_dt(ev, field_name):
        value = ev.get(field_name)
        if not value:
            return None
        try:
            return dt.datetime.fromisoformat(value)
        except Exception:
            return None

    zoom_start = start_dt_local
    zoom_end_local = end_dt_local

    contact_details_cache: dict[str, dict | None] = {}
    candidate_records = []

    for ev in events:
        es = event_dt(ev, "Start_DateTime") or event_dt(ev, "Start_Date")
        ee = event_dt(ev, "End_DateTime") or event_dt(ev, "End_Date")
        if not es:
            continue
        delta = abs((es - zoom_start).total_seconds())
        overlaps = bool(ee and not (ee < zoom_start or es > zoom_end_local))

        matches_participant = False
        if participant_emails:
            who = ev.get("Who_Id") or {}
            contact_id = who.get("id")
            details = get_contact_details(env, contact_id, contact_details_cache) if contact_id else None
            contact_email = details.get("email") if details else None
            if contact_email and contact_email in participant_emails:
                matches_participant = True

        candidate_records.append(
            {
                "event": ev,
                "delta": delta,
                "overlaps": overlaps,
                "participant_match": matches_participant,
            }
        )

    if not candidate_records:
        print("Could not determine best matching Event; not attaching any note.")
        sys.exit(0)

    def pick_record(predicate):
        subset = [rec for rec in candidate_records if predicate(rec)]
        if not subset:
            return None
        return min(subset, key=lambda r: r["delta"])

    best_rec = (
        pick_record(lambda r: r["overlaps"] and r["participant_match"]) or
        pick_record(lambda r: r["participant_match"]) or
        pick_record(lambda r: r["overlaps"]) or
        pick_record(lambda r: True)
    )

    if not best_rec:
        print("Could not determine best matching Event; not attaching any note.")
        sys.exit(0)

    best_ev = best_rec["event"]

    print("Matched CRM Event:")
    print("  ID:", best_ev.get("id"))
    print("  Subject:", best_ev.get("Subject"))
    print("  Start:", best_ev.get("Start_DateTime") or best_ev.get("Start_Date"))
    print("  End:", best_ev.get("End_DateTime") or best_ev.get("End_Date"))

    contact_id = (best_ev.get("Who_Id") or {}).get("id")
    contact_details = get_contact_details(env, contact_id, contact_details_cache) if contact_id else None
    contact_name = contact_details.get("name") if contact_details else None
    matched_contact_email = contact_details.get("email") if contact_details else None

    event_id = best_ev.get("id")
    if not event_id:
        print("Matched Event has no ID; aborting.", file=sys.stderr)
        sys.exit(1)

    # --- Load the Zoom meeting note markdown ---
    note_path = os.path.join(
        DOWNLOAD_DIR, f"zoom_{meeting_id}_audio.m4a.transcript.txt.note.md"
    )
    if not os.path.isfile(note_path):
        print(
            f"Note file not found: {note_path}. Run zoom_meeting_note.py {meeting_id} first.",
            file=sys.stderr,
        )
        sys.exit(1)

    with open(note_path, "r", encoding="utf-8") as f:
        note_content = f.read()

    title = f"Zoom Meeting – {start_dt_local.date().isoformat()}"

    # --- Create Note on the Event ---
    try:
        create_note_on_event(env, event_id, title, note_content)
    except Exception as e:
        print(f"Error creating Note in Zoho CRM: {e}", file=sys.stderr)
        sys.exit(1)

    metadata = {
        "meeting_id": meeting_id,
        "event_id": event_id,
        "subject": best_ev.get("Subject"),
        "start": best_ev.get("Start_DateTime") or best_ev.get("Start_Date"),
        "end": best_ev.get("End_DateTime") or best_ev.get("End_Date"),
        "contact_name": contact_name,
        "contact_email": matched_contact_email,
    }
    meta_path = os.path.join(DOWNLOAD_DIR, f"zoom_{meeting_id}_metadata.json")
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2)
    print(f"Saved metadata to: {meta_path}")
    print("Done. Note attached to Event.")


if __name__ == "__main__":
    main()
