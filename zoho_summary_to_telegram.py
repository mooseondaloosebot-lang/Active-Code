#!/usr/bin/env python3
"""Send Zoho "1- To Respond" summary to Telegram.

- Uses same Zoho OAuth credentials as zoho_triage.sh (secrets/local.env).
- Tracks last seen message IDs in zoho-summary-state.json.
- On each run, finds new messages in folder "1- To Respond" and
  sends a compact summary to Telegram.

Required in secrets/local.env:
  ZOHO_CLIENT_ID=...
  ZOHO_CLIENT_SECRET=...
  ZOHO_REFRESH_TOKEN=...
  ZOHO_REGION=com           # or eu, in, etc (defaults to com if missing)
  TELEGRAM_BOT_TOKEN=...
  TELEGRAM_CHAT_ID=...      # numeric chat id (your user or a group)
"""

import os
import json
import sys
import textwrap
import urllib.request
import urllib.parse
import urllib.error
from datetime import datetime

WORKSPACE = "/home/mooseondaloosebot/.openclaw/workspace"
SECRETS_PATH = os.path.join(WORKSPACE, "secrets", "local.env")
STATE_PATH = os.path.join(WORKSPACE, "zoho-summary-state.json")


def load_env(path: str) -> dict:
    env: dict[str, str] = {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    except FileNotFoundError:
        print(f"[zoho_summary] ERROR: secrets file not found: {path}", file=sys.stderr)
        sys.exit(1)
    return env


def zoho_request(url: str, headers: dict, method: str = "GET", data: dict | None = None):
    if data is not None:
        encoded = urllib.parse.urlencode(data).encode("utf-8")
    else:
        encoded = None
    req = urllib.request.Request(url, data=encoded, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = resp.read().decode("utf-8")
        return json.loads(body)


def refresh_zoho_token(env: dict) -> str:
    region = env.get("ZOHO_REGION", "com")
    token_base = f"https://accounts.zoho.{region}"
    url = f"{token_base}/oauth/v2/token"
    data = {
        "refresh_token": env["ZOHO_REFRESH_TOKEN"],
        "client_id": env["ZOHO_CLIENT_ID"],
        "client_secret": env["ZOHO_CLIENT_SECRET"],
        "grant_type": "refresh_token",
    }
    encoded = urllib.parse.urlencode(data).encode("utf-8")
    req = urllib.request.Request(url, data=encoded, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
        token = payload.get("access_token")
        if not token:
            raise RuntimeError(f"Failed to refresh Zoho token: {payload}")
        return token


def get_zoho_account_id(accounts_base: str, auth_header: str) -> str:
    headers = {"Authorization": auth_header}
    data = zoho_request(f"{accounts_base}/api/accounts", headers=headers)
    # Try a few possible shapes
    account_id = None
    if isinstance(data, dict):
        # Newer APIs may have "accounts" list
        if "accounts" in data and isinstance(data["accounts"], list) and data["accounts"]:
            account_id = data["accounts"][0].get("accountId") or data["accounts"][0].get("id")
    if not account_id:
        # Fallback: search recursively for accountId/id
        def walk(obj):
            if isinstance(obj, dict):
                if "accountId" in obj or "id" in obj:
                    return obj.get("accountId") or obj.get("id")
                for v in obj.values():
                    res = walk(v)
                    if res:
                        return res
            elif isinstance(obj, list):
                for v in obj:
                    res = walk(v)
                    if res:
                        return res
            return None

        account_id = walk(data)

    if not account_id:
        raise RuntimeError(f"Could not determine Zoho accountId from: {json.dumps(data)[:500]}")
    return str(account_id)


def find_folder_id(accounts_base: str, account_id: str, auth_header: str, folder_name: str) -> str:
    headers = {"Authorization": auth_header}
    data = zoho_request(f"{accounts_base}/api/accounts/{account_id}/folders", headers=headers)

    target_lower = folder_name.lower()
    found_id = None

    def walk(obj):
        nonlocal found_id
        if found_id is not None:
            return
        if isinstance(obj, dict):
            name = obj.get("folderName") or obj.get("name")
            if isinstance(name, str) and name.lower() == target_lower:
                found_id = obj.get("folderId") or obj.get("id")
                return
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)

    walk(data)

    if not found_id:
        raise RuntimeError(f"Folder '{folder_name}' not found in Zoho folders response")
    return str(found_id)


def load_state() -> dict:
    if not os.path.isfile(STATE_PATH):
        return {"seen_ids": []}
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"seen_ids": []}


def save_state(state: dict) -> None:
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


def fetch_to_respond_messages(accounts_base: str, account_id: str, folder_id: str, auth_header: str, limit: int = 50):
    headers = {"Authorization": auth_header}
    # Basic folder view; we only need enough for summaries
    url = f"{accounts_base}/api/accounts/{account_id}/messages/view?folderId={folder_id}&limit={limit}"
    data = zoho_request(url, headers=headers)

    messages = []

    def walk(obj):
        if isinstance(obj, dict):
            # Heuristic: Zoho message objects usually have messageId/mailId and subject
            if ("messageId" in obj or "mailId" in obj) and ("subject" in obj or "fromAddress" in obj):
                msg_id = obj.get("messageId") or obj.get("mailId")
                subject = obj.get("subject", "(no subject)")
                from_addr = obj.get("fromAddress") or obj.get("sender") or obj.get("from") or "unknown"
                snippet = obj.get("snippet") or obj.get("summary") or ""
                date_str = obj.get("receivedDateInGMT") or obj.get("receivedTime") or ""
                messages.append(
                    {
                        "id": str(msg_id),
                        "subject": str(subject),
                        "from": str(from_addr),
                        "snippet": str(snippet),
                        "date": str(date_str),
                    }
                )
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)

    walk(data)
    # Deduplicate by id, preserve order as returned by API
    seen = set()
    unique = []
    for m in messages:
        mid = m["id"]
        if mid in seen:
            continue
        seen.add(mid)
        unique.append(m)
    return unique


def summarize_message(msg: dict) -> str:
    """Make a one-sentence, high-level summary from subject + snippet."""
    subject = msg.get("subject", "(no subject)").strip()
    snippet = msg.get("snippet", "").strip()

    combined = subject
    if snippet and snippet.lower() not in {"", "null"}:
        combined = f"{subject} — {snippet}"

    combined = " ".join(combined.split())
    if len(combined) > 200:
        combined = combined[:197] + "..."

    return combined


def infer_next_action(msg: dict) -> str:
    """Recommend a next action based on simple keyword heuristics."""
    text = " ".join(
        str(msg.get(field, "")) for field in ("subject", "snippet")
    ).lower()

    keyword_map = [
        ("invoice", "Check the invoice details and confirm pay/hold stance."),
        ("payment", "Check the payment status and respond with next steps."),
        ("quote", "Review pricing/quote and reply with approval or questions."),
        ("meeting", "Confirm the meeting details or propose an alternative."),
        ("calendar", "Investigate the calendar issue and update the sender."),
        ("schedule", "Confirm schedule alignment or suggest times."),
        ("dashboard", "Clarify requirements and queue the dashboard update."),
        ("report", "Review the requested report and share or delegate."),
        ("graph", "Clarify data requirements and assign build work."),
        ("intro", "Decide if the intro is relevant and reply accordingly."),
        ("connect", "Acknowledge and decide whether to engage further."),
        ("bug", "Log the issue and let them know when it will be fixed."),
        ("error", "Troubleshoot the reported error and follow up."),
        ("contract", "Review the contract terms and reply or forward for legal."),
        ("agreement", "Review the agreement details and respond with next steps."),
        ("proposal", "Evaluate the proposal and reply with decision or questions."),
        ("access", "Grant or deny the requested access and confirm."),
        ("login", "Help resolve the login issue and confirm once fixed."),
    ]

    for keyword, action in keyword_map:
        if keyword in text:
            return action

    if "?" in text:
        return "Answer the question or delegate to the right owner."

    return "Review quickly and respond or delegate if relevant."


def send_telegram_message(bot_token: str, chat_id: str, text: str) -> None:
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    data = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    encoded = urllib.parse.urlencode(data).encode("utf-8")
    req = urllib.request.Request(url, data=encoded, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            _ = resp.read()
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"Telegram API error {e.code}: {body}") from e


def main() -> None:
    env = load_env(SECRETS_PATH)

    required = ["ZOHO_CLIENT_ID", "ZOHO_CLIENT_SECRET", "ZOHO_REFRESH_TOKEN", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"]
    missing = [k for k in required if k not in env or not env[k]]
    if missing:
        print(f"[zoho_summary] ERROR: missing in secrets/local.env: {', '.join(missing)}", file=sys.stderr)
        sys.exit(1)

    bot_token = env["TELEGRAM_BOT_TOKEN"]
    chat_id = env["TELEGRAM_CHAT_ID"]

    region = env.get("ZOHO_REGION", "com")
    accounts_base = f"https://mail.zoho.{region}"

    try:
        access_token = refresh_zoho_token(env)
    except Exception as e:
        print(f"[zoho_summary] ERROR refreshing Zoho token: {e}", file=sys.stderr)
        sys.exit(1)

    auth_header = f"Zoho-oauthtoken {access_token}"

    try:
        account_id = get_zoho_account_id(accounts_base, auth_header)
    except Exception as e:
        print(f"[zoho_summary] ERROR getting account id: {e}", file=sys.stderr)
        sys.exit(1)

    try:
        folder_id = find_folder_id(accounts_base, account_id, auth_header, "1- To Respond")
    except Exception as e:
        print(f"[zoho_summary] ERROR finding folder '1- To Respond': {e}", file=sys.stderr)
        sys.exit(1)

    state = load_state()
    seen_ids = set(state.get("seen_ids", []))

    try:
        messages = fetch_to_respond_messages(accounts_base, account_id, folder_id, auth_header)
    except Exception as e:
        print(f"[zoho_summary] ERROR fetching messages: {e}", file=sys.stderr)
        sys.exit(1)

    # Filter to only new messages since last run
    new_msgs = [m for m in messages if m["id"] not in seen_ids]

    if not new_msgs:
        print("[zoho_summary] No new '1- To Respond' emails since last run.")
        return

    # Update state with all seen ids (so we don't re-announce)
    for m in new_msgs:
        seen_ids.add(m["id"])
    state["seen_ids"] = sorted(seen_ids)
    save_state(state)

    # Build Telegram message (chunked to respect Telegram's 4096-char limit)
    ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    header_base = f"Zoho 'To Respond' summary ({ts}):"

    entries = []
    for idx, msg in enumerate(new_msgs, start=1):
        sender = msg.get("from", "unknown").strip()
        summary = summarize_message(msg)
        next_action = infer_next_action(msg)
        entry_lines = [
            f"{idx}) <b>{sender}</b>",
            f"    • ID: {msg['id']}",
            f"    • Ask: {summary}",
            f"    • Next: {next_action}",
        ]
        entries.append("\n".join(entry_lines))

    max_len = 3800  # leave headroom for header + part labels
    header_margin = len(header_base) + 32
    chunks: list[list[str]] = []
    current: list[str] = []
    current_len = 0

    for entry in entries:
        entry_len = len(entry) + 1  # newline
        if current and current_len + entry_len > max_len - header_margin:
            chunks.append(current)
            current = []
            current_len = 0
        current.append(entry)
        current_len += entry_len

    if current:
        chunks.append(current)

    if not chunks:
        chunks = [[]]

    total_chunks = len(chunks)

    try:
        for idx, chunk_entries in enumerate(chunks, start=1):
            header = (
                header_base
                if total_chunks == 1
                else f"{header_base} (Part {idx}/{total_chunks})"
            )
            lines = [header]
            if chunk_entries:
                lines.append("")
                lines.extend(chunk_entries)
            text = "\n".join(lines)
            send_telegram_message(bot_token, chat_id, text)
        print(f"[zoho_summary] Sent summary for {len(new_msgs)} emails in {total_chunks} message(s).")
    except Exception as e:
        print(f"[zoho_summary] ERROR sending Telegram message: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
