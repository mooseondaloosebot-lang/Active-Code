#!/usr/bin/env python3
"""Draft Zoho Mail replies via OpenRouter."""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import sys
import textwrap
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Dict, Optional

SECRETS_PATH = Path("secrets/local.env")
OPENROUTER_MODEL = "openai/gpt-4.1-mini"
OPENROUTER_HEADERS = {
    "HTTP-Referer": "https://openclaw.ai",
    "X-Title": "zoho-mail-reply",
}


DEFAULT_SUBJECT_PREFIX = "Follow up - "


def load_env(path: Path) -> Dict[str, str]:
    env: Dict[str, str] = {}
    if not path.exists():
        return env
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()
    return env


def refresh_zoho_token(env: Dict[str, str]) -> str:
    region = env.get("ZOHO_REGION", "com")
    url = f"https://accounts.zoho.{region}/oauth/v2/token"
    data = urllib.parse.urlencode(
        {
            "refresh_token": env["ZOHO_REFRESH_TOKEN"],
            "client_id": env["ZOHO_CLIENT_ID"],
            "client_secret": env["ZOHO_CLIENT_SECRET"],
            "grant_type": "refresh_token",
        }
    ).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    return payload["access_token"]


def api_request(url: str, auth_header: str, *, data: Optional[bytes] = None, method: Optional[str] = None, headers: Optional[Dict[str, str]] = None) -> dict:
    hdrs = {"Authorization": auth_header}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs)
    if method:
        req.method = method
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = resp.read().decode("utf-8")
    return json.loads(body)


def get_message_details(base: str, account_id: str, folder_id: str, message_id: str, auth_header: str) -> dict:
    url = f"{base}/api/accounts/{account_id}/folders/{folder_id}/messages/{message_id}/details"
    return api_request(url, auth_header)


def get_message_content(base: str, account_id: str, folder_id: str, message_id: str, auth_header: str) -> str:
    url = f"{base}/api/accounts/{account_id}/folders/{folder_id}/messages/{message_id}/content"
    data = api_request(url, auth_header)
    return data["data"].get("content", "")


def get_message_header(base: str, account_id: str, folder_id: str, message_id: str, auth_header: str) -> str:
    url = f"{base}/api/accounts/{account_id}/folders/{folder_id}/messages/{message_id}/header"
    data = api_request(url, auth_header)
    return data["data"].get("headerContent", "")


def list_messages(base: str, account_id: str, folder_id: str, auth_header: str, limit: int = 10) -> list[dict]:
    url = f"{base}/api/accounts/{account_id}/messages/view?folderId={folder_id}&limit={limit}"
    data = api_request(url, auth_header)
    return data.get("data", [])


def html_to_text(content: str) -> str:
    if not content:
        return ""
    text = re.sub(r"<\s*br\s*/?>", "\n", content, flags=re.I)
    text = re.sub(r"</p>", "\n\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"(\n\s*)+", "\n", text)
    return text.strip()


def extract_header_value(header_blob: str, name: str) -> Optional[str]:
    pattern = re.compile(rf"^{re.escape(name)}:\s*(.+)$", re.IGNORECASE | re.MULTILINE)
    match = pattern.search(header_blob)
    if not match:
        return None
    return match.group(1).strip()


def clean_subject_topic(original: str) -> str:
    base = re.sub(r"^(re|fwd):\s*", "", original or "", flags=re.IGNORECASE).strip()
    return base or "Update"


def format_followup_subject(topic: str) -> str:
    topic_clean = topic.strip() or "Update"
    return f"{DEFAULT_SUBJECT_PREFIX}{topic_clean}"


def build_prompt(details: dict, plain_text: str) -> str:
    sender = details.get("fromAddress", "")
    subject = details.get("subject", "(no subject)")
    summary = details.get("summary", "")
    received = details.get("receivedTime")
    received_str = ""
    if received:
        try:
            ts = dt.datetime.fromtimestamp(int(received) / 1000.0, tz=dt.timezone.utc)
            received_str = ts.strftime("%Y-%m-%d %H:%M UTC")
        except Exception:
            pass
    meta_lines = [
        f"Subject: {subject}",
        f"From: {sender}",
    ]
    if received_str:
        meta_lines.append(f"Received: {received_str}")
    if summary:
        meta_lines.append(f"Snippet: {summary[:200]}")
    meta = "\n".join(meta_lines)
    body = plain_text or "(original email body missing)"

    instructions = (
        "You are Massimo's email drafting assistant. Keep replies under ~180 words."
        " Use a short intro sentence followed by concise bullet points (dash-prefixed) for the body."
        " Be direct, professional, and friendly, using Canadian spelling when relevant."
        " Always end with two lines: 'Cheers,' and 'Massimo Ianniruberto'."
    )

    prompt = textwrap.dedent(
        f"""
        {instructions}

        === Email metadata ===
        {meta}

        === Original message ===
        {body}

        === Reply requirements ===
        - Start with a brief acknowledgement referencing the sender or their ask.
        - Use dash bullets for key updates or requests (ideally 3–5 bullets).
        - Answer explicit questions and propose clear next steps or asks.
        - End with exactly two lines: "Cheers," and "Massimo Ianniruberto".

        Provide only the reply text (omit "Hi [Name]" unless the name is clearly known from the thread).
        """
    ).strip()
    return prompt


def call_openrouter(env: Dict[str, str], prompt: str) -> str:
    api_key = env.get("OPENROUTER_API_KEY")
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY missing in secrets/local.env")

    payload = {
        "model": OPENROUTER_MODEL,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": "You draft emails for Massimo. Keep replies concise, clear, and actionable."},
            {"role": "user", "content": prompt},
        ],
    }

    data = json.dumps(payload).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        **OPENROUTER_HEADERS,
    }
    req = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions",
        data=data,
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    try:
        return body["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError):
        raise RuntimeError(f"Unexpected OpenRouter response: {body}")


def text_to_html(text: str) -> str:
    lines = text.strip().splitlines()
    html_parts: list[str] = []
    bullet_buffer: list[str] = []

    def flush_bullets() -> None:
        nonlocal html_parts, bullet_buffer
        if not bullet_buffer:
            return
        html_parts.append("<ul>")
        for item in bullet_buffer:
            html_parts.append(f"<li>{html.escape(item.strip())}</li>")
        html_parts.append("</ul>")
        bullet_buffer = []

    for raw_line in lines:
        stripped = raw_line.strip()
        if not stripped:
            flush_bullets()
            continue
        if stripped.startswith(("- ", "• ", "* ")):
            bullet_buffer.append(stripped[2:].strip())
            continue
        flush_bullets()
        html_parts.append(f"<p>{html.escape(stripped)}</p>")
    flush_bullets()
    return "".join(html_parts) if html_parts else "<p></p>"


def create_draft(base: str, account_id: str, payload: dict, auth_header: str) -> dict:
    url = f"{base}/api/accounts/{account_id}/messages"
    data = json.dumps(payload).encode("utf-8")
    return api_request(url, auth_header, data=data, headers={"Content-Type": "application/json"})


def main() -> None:
    parser = argparse.ArgumentParser(description="Draft Zoho Mail replies via OpenRouter")
    parser.add_argument("message_id", nargs="?", help="Zoho messageId to reply to (defaults to latest in folder)")
    parser.add_argument("--folder-id", dest="folder_id", help="Zoho folder ID", default=None)
    parser.add_argument("--topic", help="Explicit follow-up topic to use in the subject line")
    parser.add_argument("--limit", type=int, default=10, help="Number of messages to scan when auto-selecting latest")
    parser.add_argument("--dry-run", action="store_true", help="Generate reply but do not create Zoho draft")
    args = parser.parse_args()

    env = load_env(SECRETS_PATH)
    required = ["ZOHO_CLIENT_ID", "ZOHO_CLIENT_SECRET", "ZOHO_REFRESH_TOKEN", "ZOHO_ACCOUNT_ID", "OPENROUTER_API_KEY"]
    missing = [k for k in required if not env.get(k)]
    if missing:
        print(f"[zoho_mail_reply] Missing secrets: {', '.join(missing)}", file=sys.stderr)
        sys.exit(1)

    folder_id = args.folder_id or env.get("ZOHO_FOLDER_RESPOND")
    if not folder_id:
        print("[zoho_mail_reply] Folder ID required (pass --folder-id or set ZOHO_FOLDER_RESPOND)", file=sys.stderr)
        sys.exit(1)

    region = env.get("ZOHO_REGION", "com")
    base = f"https://mail.zoho.{region}"

    try:
        access_token = refresh_zoho_token(env)
    except Exception as exc:
        print(f"[zoho_mail_reply] Failed to refresh Zoho token: {exc}", file=sys.stderr)
        sys.exit(1)

    auth_header = f"Zoho-oauthtoken {access_token}"
    account_id = env["ZOHO_ACCOUNT_ID"]

    message_id = args.message_id
    if not message_id:
        messages = list_messages(base, account_id, folder_id, auth_header, limit=args.limit)
        if not messages:
            print("[zoho_mail_reply] Folder is empty; nothing to draft.")
            return
        message_id = messages[0]["messageId"]
        print(f"[zoho_mail_reply] Auto-selected latest message {message_id} (subject: {messages[0].get('subject')})")

    details = get_message_details(base, account_id, folder_id, message_id, auth_header)["data"]
    content_html = get_message_content(base, account_id, folder_id, message_id, auth_header)
    header_blob = get_message_header(base, account_id, folder_id, message_id, auth_header)

    plain_text = html_to_text(content_html)
    prompt = build_prompt(details, plain_text)
    reply_text = call_openrouter(env, prompt)

    original_subject = details.get("subject", "") or "(no subject)"
    topic = args.topic or clean_subject_topic(original_subject)
    subject = format_followup_subject(topic)

    to_address = details.get("fromAddress") or details.get("sender")
    if not to_address:
        raise RuntimeError("Could not determine sender email for reply")

    reply_from = env.get("ZOHO_REPLY_ADDRESS", "mianniruberto@bluroot.ca")

    payload = {
        "fromAddress": reply_from,
        "toAddress": to_address,
        "subject": subject,
        "mode": "draft",
        "mailFormat": "html",
        "content": text_to_html(reply_text),
    }

    message_id_header = extract_header_value(header_blob, "Message-ID")
    if message_id_header:
        payload["inReplyTo"] = message_id_header
    references = extract_header_value(header_blob, "References")
    if references:
        payload["refHeader"] = references

    if args.dry_run:
        print("[zoho_mail_reply] Dry run. Draft payload:")
        redacted = payload.copy()
        redacted["content"] = "<redacted html>"
        print(json.dumps(redacted, indent=2))
        print("\nSuggested reply:\n")
        print(reply_text)
        return

    resp = create_draft(base, account_id, payload, auth_header)
    code = resp.get("status", {}).get("code")
    if code != 200:
        print(f"[zoho_mail_reply] Draft create failed: {resp}", file=sys.stderr)
        sys.exit(1)

    draft_id = resp.get("data", {}).get("messageId")
    print(f"[zoho_mail_reply] Draft created (messageId={draft_id}) for original {message_id}.")


if __name__ == "__main__":
    main()
