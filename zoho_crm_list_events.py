#!/usr/bin/env python3
"""
List a few Zoho CRM Events (Meetings) so we can see their field structure.

Usage:
  python3 zoho_crm_list_events.py

This version does NOT filter by time yet; it just pulls the first N Events
with key fields so we can see how Zoho stores them in your org.
"""
import os
import sys
import json
import urllib.request
import urllib.parse

SECRETS_PATH = "/home/mooseondaloosebot/.openclaw/workspace/secrets/local.env"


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


def get_access_token(env):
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


def list_events(env, limit=10):
    base = env.get("ZOHO_CRM_BASE_URL", "https://www.zohoapis.com")
    access_token = get_access_token(env)

    headers = {"Authorization": f"Zoho-oauthtoken {access_token}"}

    # Ask for specific fields Zoho is likely to allow without extra params
    fields = "Subject,Start_DateTime,End_DateTime,Start_Date,End_Date,Who_Id,What_Id"
    params = {
        "per_page": str(limit),
        "fields": fields,
    }
    url = base + "/crm/v4/Events?" + urllib.parse.urlencode(params)

    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8")
        print("Error from Zoho CRM:", body, file=sys.stderr)
        sys.exit(1)

    records = data.get("data", [])
    if not records:
        print("No Events returned.")
        return

    for r in records:
        eid = r.get("id")
        subject = r.get("Subject")
        start = r.get("Start_DateTime") or r.get("Start_Date")
        end = r.get("End_DateTime") or r.get("End_Date")
        who = r.get("Who_Id")
        what = r.get("What_Id")
        print("---")
        print("Event ID:", eid)
        print("Subject:", subject)
        print("Start:", start)
        print("End:", end)
        print("Who_Id (contact):", who)
        print("What_Id (related to):", what)
        if isinstance(who, dict):
            print("Who_Id details:", who)


def main():
    env = load_env()
    list_events(env, limit=20)


if __name__ == "__main__":
    main()
