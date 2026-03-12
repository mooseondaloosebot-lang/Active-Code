#!/usr/bin/env python3
"""
Cron entry point for Fathom Lite.

For each unprocessed Zoom cloud recording (for specific users) in the last 1 day:
  - Download + transcribe audio
  - Generate CRM-style note markdown
  - Attach the note to the matching Zoho CRM Event

Currently configured user:
  - "massimo" → /users/me/recordings

State is tracked in zoom_processed.json so meetings are only processed once per user.

Usage (via cron):
  python3 zoom_cron.py
"""
import os
import json
import datetime as dt
import urllib.request
import urllib.parse
import urllib.error
import shlex

SECRETS_PATH = "/home/mooseondaloosebot/.openclaw/workspace/secrets/local.env"
WORKSPACE = "/home/mooseondaloosebot/.openclaw/workspace"
STATE_PATH = os.path.join(WORKSPACE, "zoom_processed.json")
LOOKBACK_DAYS = int(os.environ.get("ZOOM_LOOKBACK_DAYS", "3"))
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


def list_zoom_recordings_for_user(token, days: int, user_id: str | None):
    """List recordings for a specific Zoom user over the last N days.

    If user_id is None, uses /users/me/recordings.
    """
    to_date = dt.date.today()
    from_date = to_date - dt.timedelta(days=days)

    if user_id:
        base_url = f"https://api.zoom.us/v2/users/{user_id}/recordings"
    else:
        base_url = "https://api.zoom.us/v2/users/me/recordings"

    params = {
        "from": from_date.isoformat(),
        "to": to_date.isoformat(),
        "page_size": 30,
    }
    url = base_url + "?" + urllib.parse.urlencode(params)

    headers = {"Authorization": f"Bearer {token}"}
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return data.get("meetings", [])


def load_state():
    """Load processed state; support legacy list format and new per-user dict."""
    if not os.path.isfile(STATE_PATH):
        return {"processed": {}}
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            state = json.load(f)
    except Exception:
        return {"processed": {}}

    processed = state.get("processed", {})
    # Migrate legacy list format to dict under "massimo"
    if isinstance(processed, list):
        processed = {"massimo": processed}
    elif not isinstance(processed, dict):
        processed = {}

    state["processed"] = processed
    return state


def save_state(state):
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


def process_meetings_for_user(env, token, user_label: str, user_id: str | None, state):
    """Process recordings for one logical user."""
    processed_map = state.setdefault("processed", {})
    processed_list = processed_map.get(user_label, [])
    processed = set(str(x) for x in processed_list)

    try:
        meetings = list_zoom_recordings_for_user(token, days=LOOKBACK_DAYS, user_id=user_id)
    except Exception as e:
        print(f"[zoom_cron] Error listing Zoom recordings for {user_label}: {e}")
        return

    if not meetings:
        print(f"[zoom_cron] No Zoom recordings found in last day for {user_label}.")
        return

    for m in meetings:
        meeting_uuid = m.get("uuid") or str(m.get("id") or "")
        if not meeting_uuid or meeting_uuid in processed:
            continue
        # Skip trivial recordings (e.g., you killed the recording immediately)
        # Only process meetings longer than 1 minute
        if m.get("duration", 0) <= 1:
            continue

        start_time = m.get("start_time")
        print(f"[zoom_cron] Processing meeting {meeting_uuid} for {user_label} (start={start_time}) ...")

        env_host = os.environ.copy()
        env_host["FATHOM_HOST"] = user_label
        os.environ["FATHOM_HOST"] = user_label

        transcript_path = os.path.join(DOWNLOAD_DIR, f"zoom_{meeting_uuid}_audio.m4a.transcript.txt")
        summary_path = transcript_path + ".summary.md"
        share_url = m.get("share_url") or f"https://zoom.us/rec/share/{meeting_uuid}"
        transcript_arg = shlex.quote(transcript_path)
        summary_arg = shlex.quote(summary_path)
        share_arg = shlex.quote(share_url)
        meeting_arg = shlex.quote(meeting_uuid)

        # 1) Download + transcribe
        cmd1 = f"python3 '{os.path.join(WORKSPACE, 'zoom_download_and_transcribe.py')}' {meeting_arg}"
        # 2) Generate note markdown
        cmd2 = f"python3 '{os.path.join(WORKSPACE, 'zoom_meeting_note.py')}' {meeting_arg}"
        # 3) Attach note to Zoho Event
        cmd3 = f"python3 '{os.path.join(WORKSPACE, 'zoom_to_zoho_note.py')}' {meeting_arg}"
        # 4) Produce summary markdown
        cmd4 = f"python3 '{os.path.join(WORKSPACE, 'zoom_summarize.py')}' {transcript_arg} {share_arg}"
        # 5) Push Massimo-owned action items to Todoist
        cmd5 = f"python3 '{os.path.join(WORKSPACE, 'fathom_action_items_to_todoist.py')}' {summary_arg}"

        for cmd in (cmd1, cmd2, cmd3, cmd4, cmd5):
            print(f"[zoom_cron] Running: {cmd}")
            rc = os.system(cmd)
            if rc != 0:
                print(f"[zoom_cron] Command failed (rc={rc}) for {user_label}, stopping for this meeting.")
                break
        else:
            # All three commands succeeded
            processed.add(meeting_uuid)
            processed_map[user_label] = sorted(processed)
            state["processed"] = processed_map
            save_state(state)
            print(f"[zoom_cron] Done meeting {meeting_uuid} for {user_label}.")


def main():
    env = load_env()
    state = load_state()

    # Single Zoom access token is sufficient for both users
    try:
        token = get_zoom_access_token(env)
    except Exception as e:
        print(f"[zoom_cron] Error getting Zoom access token: {e}")
        return

    # Process Massimo only
    process_meetings_for_user(env, token, user_label="massimo", user_id=None, state=state)


if __name__ == "__main__":
    main()
