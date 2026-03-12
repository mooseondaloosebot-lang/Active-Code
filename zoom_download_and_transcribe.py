#!/usr/bin/env python3
"""
Download the audio-only file for a Zoom cloud recording and run the existing
Whisper transcription pipeline on it.

Usage:
  python3 zoom_download_and_transcribe.py MEETING_ID
"""

import os
import sys
import json
import urllib.request
import urllib.parse
import urllib.error
import subprocess

SECRETS_PATH = "/home/mooseondaloosebot/.openclaw/workspace/secrets/local.env"
WORKSPACE = "/home/mooseondaloosebot/.openclaw/workspace"
DOWNLOAD_DIR = os.path.expanduser("~/Downloads")


def load_zoom_creds():
    creds = {}
    with open(SECRETS_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            creds[k.strip()] = v.strip()

    for key in ("ZOOM_ACCOUNT_ID", "ZOOM_CLIENT_ID", "ZOOM_CLIENT_SECRET"):
        if key not in creds:
            raise RuntimeError(f"Missing {key} in {SECRETS_PATH}")

    return creds


def get_zoom_access_token(creds):
    url = "https://zoom.us/oauth/token"

    params = {
        "grant_type": "account_credentials",
        "account_id": creds["ZOOM_ACCOUNT_ID"],
    }

    data = urllib.parse.urlencode(params).encode("utf-8")

    import base64
    auth = f"{creds['ZOOM_CLIENT_ID']}:{creds['ZOOM_CLIENT_SECRET']}".encode()
    auth_b64 = base64.b64encode(auth).decode()

    headers = {
        "Authorization": f"Basic {auth_b64}",
        "Content-Type": "application/x-www-form-urlencoded",
    }

    req = urllib.request.Request(url, data=data, headers=headers, method="POST")

    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode())
        return payload["access_token"]


def get_meeting_recordings(access_token, meeting_id):
    encoded_id = urllib.parse.quote(meeting_id, safe="")
    url = f"https://api.zoom.us/v2/meetings/{encoded_id}/recordings"

    headers = {"Authorization": f"Bearer {access_token}"}

    req = urllib.request.Request(url, headers=headers, method="GET")

    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def pick_audio_file(recording_json):
    files = recording_json.get("recording_files", [])

    if not files:
        return None

    for f in files:
        if f.get("file_type") == "M4A" and f.get("recording_type") == "audio_only":
            return f

    for f in files:
        if f.get("file_type") == "M4A":
            return f

    return None


def download_audio(download_url, access_token, dest_path):
    sep = "&" if "?" in download_url else "?"
    url = f"{download_url}{sep}access_token={access_token}"

    print(f"Downloading audio to {dest_path} ...")

    req = urllib.request.Request(url, method="GET")

    with urllib.request.urlopen(req, timeout=120) as resp, open(dest_path, "wb") as out:
        while True:
            chunk = resp.read(8192)
            if not chunk:
                break
            out.write(chunk)

    print("Download complete.")


def main():

    if len(sys.argv) < 2:
        print("Usage: python3 zoom_download_and_transcribe.py MEETING_ID", file=sys.stderr)
        sys.exit(1)

    meeting_id = sys.argv[1]

    # FIX: sanitize Zoom UUID for filesystem
    safe_meeting_id = meeting_id.replace("/", "_").replace("+", "-").replace("=", "")

    try:
        creds = load_zoom_creds()
        token = get_zoom_access_token(creds)
        recording = get_meeting_recordings(token, meeting_id)

    except Exception as e:
        print(f"Error talking to Zoom: {e}", file=sys.stderr)
        sys.exit(1)

    audio_file = pick_audio_file(recording)

    if not audio_file:
        print("No audio M4A file found for meeting", meeting_id, file=sys.stderr)
        sys.exit(1)

    download_url = audio_file.get("download_url")

    if not download_url:
        print("Audio file missing download_url", file=sys.stderr)
        sys.exit(1)

    os.makedirs(DOWNLOAD_DIR, exist_ok=True)

    dest_path = os.path.join(DOWNLOAD_DIR, f"zoom_{safe_meeting_id}_audio.m4a")

    try:
        download_audio(download_url, token, dest_path)

    except Exception as e:
        print(f"Error downloading audio: {e}", file=sys.stderr)
        sys.exit(1)

    script_path = os.path.join(WORKSPACE, "zoom_transcribe.sh")

    if not os.path.isfile(script_path):
        print(f"Transcription script not found: {script_path}", file=sys.stderr)
        sys.exit(1)

    print(f"Running Whisper transcription on {dest_path} ...")

    result = subprocess.run(["bash", script_path, dest_path])

    if result.returncode != 0:
        print(f"Transcription script exited with code {result.returncode}", file=sys.stderr)
        sys.exit(1)

    print("All done. Check the .transcript.txt file next to the audio.")


if __name__ == "__main__":
    main()
