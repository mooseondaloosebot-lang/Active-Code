#!/usr/bin/env python3
"""
Generate a CRM-ready note for a Zoom meeting.

Given a meeting ID, this script:
  - Fetches the Zoom cloud recording metadata (to get the share URL)
  - Reads the transcript produced by zoom_download_and_transcribe.py
  - Calls OpenRouter (gpt-4.1-mini) to create a short note with:
      * Zoom recording link
      * 3–5 main talking points
      * 3–5 follow-up items
  - Writes the note to a Markdown file next to the transcript.

Usage:
  python3 zoom_meeting_note.py MEETING_ID

Prereqs:
  - zoom_download_and_transcribe.py has already been run for this meeting
  - OPENROUTER_API_KEY and ZOOM_* creds are in secrets/local.env
"""
import os
import sys
import json
import urllib.request
import urllib.error
import urllib.parse

SECRETS_PATH = "/home/mooseondaloosebot/.openclaw/workspace/secrets/local.env"
WORKSPACE = "/home/mooseondaloosebot/.openclaw/workspace"
DOWNLOAD_DIR = os.path.expanduser("~/Downloads")


def load_env():
    vals = {}
    if not os.path.isfile(SECRETS_PATH):
        raise RuntimeError(f"Missing secrets file: {SECRETS_PATH}")
    with open(SECRETS_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            vals[k.strip()] = v.strip()
    return vals


def get_zoom_access_token(env):
    required = ["ZOOM_ACCOUNT_ID", "ZOOM_CLIENT_ID", "ZOOM_CLIENT_SECRET"]
    for k in required:
        if k not in env:
            raise RuntimeError(f"Missing {k} in {SECRETS_PATH}")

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


def get_meeting_recordings(access_token: str, meeting_id: str) -> dict:
    base_url = f"https://api.zoom.us/v2/meetings/{meeting_id}/recordings"
    headers = {"Authorization": f"Bearer {access_token}"}
    req = urllib.request.Request(base_url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def extract_share_url(rec_json: dict) -> str:
    # Zoom may include a share_url at top level; fall back to recording_files
    if "share_url" in rec_json:
        return rec_json["share_url"]
    files = rec_json.get("recording_files", [])
    for f in files:
        url = f.get("play_url") or f.get("download_url")
        if url:
            return url
    return "N/A"


def load_transcript(meeting_id: str) -> tuple[str, str]:
    """Return (transcript_path, transcript_text) for the given meeting ID."""
    # This matches zoom_download_and_transcribe.py output naming
    transcript_path = os.path.join(
        DOWNLOAD_DIR, f"zoom_{meeting_id}_audio.m4a.transcript.txt"
    )
    if not os.path.isfile(transcript_path):
        raise RuntimeError(
            f"Transcript not found: {transcript_path}. "
            f"Run zoom_download_and_transcribe.py {meeting_id} first."
        )
    with open(transcript_path, "r", encoding="utf-8") as f:
        text = f.read()
    return transcript_path, text


def call_openrouter(env: dict, prompt: str) -> str:
    api_key = env.get("OPENROUTER_API_KEY")
    if not api_key:
        raise RuntimeError("Missing OPENROUTER_API_KEY in secrets/local.env")

    payload = {
        "model": "openai/gpt-4.1-mini",
        "messages": [
            {
                "role": "system",
                "content": "You are an expert B2B meeting summarizer. You write concise CRM-ready notes.",
            },
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.2,
        "max_tokens": 600,
    }

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
        "HTTP-Referer": "https://openclaw.ai",
        "X-Title": "massimo-zoom-meeting-note",
    }

    req = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )

    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"].strip()


def main():
    if len(sys.argv) < 2:
        print("Usage: python3 zoom_meeting_note.py MEETING_ID", file=sys.stderr)
        sys.exit(1)

    meeting_id = sys.argv[1]

    try:
        env = load_env()
    except Exception as e:
        print(f"Error loading env: {e}", file=sys.stderr)
        sys.exit(1)

    # Get Zoom link
    try:
        token = get_zoom_access_token(env)
        rec_json = get_meeting_recordings(token, meeting_id)
        zoom_link = extract_share_url(rec_json)
    except Exception as e:
        print(f"Error talking to Zoom: {e}", file=sys.stderr)
        zoom_link = "N/A"

    # Load transcript
    try:
        transcript_path, transcript = load_transcript(meeting_id)
    except Exception as e:
        print(f"Error loading transcript: {e}", file=sys.stderr)
        sys.exit(1)

    # Truncate transcript to keep cost sane
    max_chars = 24000
    if len(transcript) > max_chars:
        transcript = transcript[:max_chars] + "\n[Transcript truncated]"

    prompt = f"""You are creating a short CRM note for a Zoom meeting.

Zoom recording link: {zoom_link}

Transcript:
""" + transcript + """

Produce output in Markdown with exactly this structure:

Zoom recording: <ZOOM_LINK>

## Main talking points (3–5 bullets)
- ...

## Follow-ups / Next steps (3–5 bullets)
- ...

Guidelines:
- Replace <ZOOM_LINK> with the actual link.
- Make bullets short, concrete, and business-focused.
- For follow-ups, phrase as tasks with owner when possible (default owner: Massimo).
- Do NOT include the full transcript.
"""

    print(f"Generating meeting note for meeting {meeting_id} ...")
    try:
        note_md = call_openrouter(env, prompt)
    except Exception as e:
        print(f"Error calling OpenRouter: {e}", file=sys.stderr)
        sys.exit(1)

    out_path = transcript_path + ".note.md"
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(note_md)

    print(f"Done. CRM note written to: {out_path}")


if __name__ == "__main__":
    main()
