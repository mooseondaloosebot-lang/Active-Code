#!/usr/bin/env python3
"""
List recent Zoom cloud recordings using Server-to-Server OAuth credentials
stored in secrets/local.env.

Usage:
  python3 zoom_list_recordings.py [days]

Default is last 7 days if days not provided.
"""
import os
import sys
import json
import datetime as dt
import urllib.request
import urllib.parse
import urllib.error

SECRETS_PATH = "/home/mooseondaloosebot/.openclaw/workspace/secrets/local.env"


def load_zoom_creds():
    creds = {}
    try:
        with open(SECRETS_PATH, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" not in line:
                    continue
                k, v = line.split("=", 1)
                creds[k.strip()] = v.strip()
    except FileNotFoundError:
        pass
    required = ["ZOOM_ACCOUNT_ID", "ZOOM_CLIENT_ID", "ZOOM_CLIENT_SECRET"]
    missing = [k for k in required if k not in creds]
    if missing:
        raise RuntimeError(f"Missing Zoom creds in {SECRETS_PATH}: {', '.join(missing)}")
    return creds


def get_zoom_access_token(creds):
    """Get an access token using Zoom Server-to-Server OAuth."""
    url = "https://zoom.us/oauth/token"
    params = {
        "grant_type": "account_credentials",
        "account_id": creds["ZOOM_ACCOUNT_ID"],
    }
    data = urllib.parse.urlencode(params).encode("utf-8")

    auth_str = f"{creds['ZOOM_CLIENT_ID']}:{creds['ZOOM_CLIENT_SECRET']}".encode("utf-8")
    import base64

    auth_b64 = base64.b64encode(auth_str).decode("utf-8")

    headers = {
        "Authorization": f"Basic {auth_b64}",
        "Content-Type": "application/x-www-form-urlencoded",
    }

    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
        return payload["access_token"]


def list_recordings(access_token, days=7):
    """List cloud recordings for the current user over the last N days."""
    # Zoom expects dates in YYYY-MM-DD, and max range is 1 month
    to_date = dt.date.today()
    from_date = to_date - dt.timedelta(days=days)

    base_url = "https://api.zoom.us/v2/users/me/recordings"
    params = {
        "from": from_date.isoformat(),
        "to": to_date.isoformat(),
        "page_size": 30,
        "trash": "false",
    }
    url = base_url + "?" + urllib.parse.urlencode(params)

    headers = {
        "Authorization": f"Bearer {access_token}",
    }

    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return data


def main():
    days = 7
    if len(sys.argv) >= 2:
        try:
            days = int(sys.argv[1])
        except ValueError:
            print("Invalid days value, using default 7", file=sys.stderr)

    try:
        creds = load_zoom_creds()
        token = get_zoom_access_token(creds)
        recs = list_recordings(token, days=days)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    # Print a compact summary: start_time, topic, total size, id
    meetings = recs.get("meetings", [])
    if not meetings:
        print("No recordings found in last", days, "days")
        return

    for m in meetings:
        start_time = m.get("start_time", "?")
        topic = m.get("topic", "?")
        meeting_id = m.get("id", "?")
        duration = m.get("duration", "?")
        total_size = m.get("total_size", 0)
        print(f"{start_time} | {duration} min | {total_size/1_000_000:.1f} MB | id={meeting_id} | {topic}")

    # Also dump raw JSON if you want to inspect structure
    # print(json.dumps(recs, indent=2))


if __name__ == "__main__":
    main()
