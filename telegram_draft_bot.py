#!/usr/bin/env python3
"""Telegram command bridge for Zoho reply drafting.

Usage: run periodically (e.g., cron) to poll Telegram updates.
Supported commands (DM the bot from the configured chat_id):
  /draft <message_id> [topic]
  /confirm [topic override]
  /cancel
  /status
"""
from __future__ import annotations

import json
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional

import zoho_mail_reply as zm

WORKSPACE = Path("/home/mooseondaloosebot/.openclaw/workspace")
SECRETS_PATH = WORKSPACE / "secrets" / "local.env"
STATE_PATH = WORKSPACE / "telegram-draft-state.json"
TELEGRAM_API_BASE = "https://api.telegram.org"


def load_state() -> Dict[str, Any]:
    if not STATE_PATH.exists():
        return {"last_update_id": 0}
    try:
        return json.loads(STATE_PATH.read_text())
    except json.JSONDecodeError:
        return {"last_update_id": 0}


def save_state(state: Dict[str, Any]) -> None:
    STATE_PATH.write_text(json.dumps(state, indent=2))


class TelegramDraftBot:
    def __init__(self) -> None:
        self.env = zm.load_env(SECRETS_PATH)
        required = [
            "ZOHO_ACCOUNT_ID",
            "ZOHO_FOLDER_RESPOND",
            "ZOHO_CLIENT_ID",
            "ZOHO_CLIENT_SECRET",
            "ZOHO_REFRESH_TOKEN",
            "TELEGRAM_BOT_TOKEN",
            "TELEGRAM_CHAT_ID",
        ]
        missing = [key for key in required if not self.env.get(key)]
        if missing:
            raise RuntimeError(f"Missing config values in secrets/local.env: {', '.join(missing)}")
        self.account_id = self.env["ZOHO_ACCOUNT_ID"]
        self.folder_id = self.env["ZOHO_FOLDER_RESPOND"]
        self.region = self.env.get("ZOHO_REGION", "com")
        self.mail_base = f"https://mail.zoho.{self.region}"
        self.bot_token = self.env["TELEGRAM_BOT_TOKEN"]
        self.chat_id = str(self.env["TELEGRAM_CHAT_ID"])
        self.state = load_state()
        self.pending: Dict[str, Any] = self.state.get("pending", {})
        self.auth_header: Optional[str] = None

    # Telegram helpers -------------------------------------------------
    def send_message(self, text: str) -> None:
        data = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        encoded = urllib.parse.urlencode(data).encode("utf-8")
        url = f"{TELEGRAM_API_BASE}/bot{self.bot_token}/sendMessage"
        req = urllib.request.Request(url, data=encoded, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=30):
                pass
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="ignore")
            print(f"[telegram-draft] Telegram send error {exc.code}: {body}", file=sys.stderr)

    def fetch_updates(self) -> list[dict]:
        params = {"timeout": 0}
        last = self.state.get("last_update_id", 0)
        if last:
            params["offset"] = last + 1
        url = f"{TELEGRAM_API_BASE}/bot{self.bot_token}/getUpdates?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        if not payload.get("ok"):
            raise RuntimeError(f"Telegram getUpdates error: {payload}")
        return payload.get("result", [])

    # Zoho helpers -----------------------------------------------------
    def refresh_auth(self) -> None:
        token = zm.refresh_zoho_token(self.env)
        self.auth_header = f"Zoho-oauthtoken {token}"

    def fetch_message_details(self, message_id: str) -> dict:
        if not self.auth_header:
            self.refresh_auth()
        assert self.auth_header is not None
        details = zm.get_message_details(self.mail_base, self.account_id, self.folder_id, message_id, self.auth_header)
        return details.get("data", details)

    # Command handlers -------------------------------------------------
    def handle_updates(self) -> None:
        updates = []
        try:
            updates = self.fetch_updates()
        except Exception as exc:
            print(f"[telegram-draft] Failed to fetch updates: {exc}", file=sys.stderr)
            return
        for update in updates:
            update_id = update.get("update_id")
            if update_id is not None:
                self.state["last_update_id"] = update_id
            message = update.get("message") or update.get("edited_message")
            if not message:
                continue
            chat = message.get("chat", {})
            if str(chat.get("id")) != self.chat_id:
                continue  # ignore other chats
            text = (message.get("text") or "").strip()
            if not text:
                continue
            if text.startswith("/draft"):
                self.cmd_draft(text)
            elif text.startswith("/confirm"):
                self.cmd_confirm(text)
            elif text.startswith("/cancel"):
                self.cmd_cancel()
            elif text.startswith("/status"):
                self.cmd_status()
            else:
                self.send_message("Commands: /draft <message_id> [topic], /confirm [topic], /cancel, /status")

    def cmd_draft(self, text: str) -> None:
        parts = text.split(maxsplit=2)
        if len(parts) < 2:
            self.send_message("Usage: /draft <message_id> [topic]")
            return
        message_id = parts[1].strip()
        if not message_id.isdigit():
            self.send_message("Message ID must be numeric (Zoho messageId).")
            return
        topic_override = parts[2].strip() if len(parts) > 2 else None
        try:
            details = self.fetch_message_details(message_id)
        except Exception as exc:
            self.send_message(f"Couldn't find Zoho message {message_id}: {exc}")
            return
        subject = details.get("subject", "(no subject)")
        sender = details.get("fromAddress") or details.get("sender") or "unknown"
        summary = details.get("summary") or details.get("snippet") or ""
        default_topic = topic_override or zm.clean_subject_topic(subject)
        self.pending = {
            "message_id": message_id,
            "subject": subject,
            "from": sender,
            "summary": summary,
            "topic": default_topic,
        }
        self.state["pending"] = self.pending
        preview_lines = [
            f"Draft request for <b>{sender}</b>",
            f"Subject: {subject}",
            f"Message ID: {message_id}",
        ]
        if summary:
            preview_lines.append(f"Snippet: {summary[:200]}")
        preview_lines.append("Reply /confirm [topic] to generate the draft or /cancel to abort.")
        self.send_message("\n".join(preview_lines))

    def cmd_confirm(self, text: str) -> None:
        if not self.pending:
            self.send_message("No pending draft. Use /draft <message_id> first.")
            return
        parts = text.split(maxsplit=1)
        topic_override = parts[1].strip() if len(parts) > 1 else None
        topic = topic_override or self.pending.get("topic") or zm.clean_subject_topic(self.pending.get("subject", ""))
        message_id = self.pending["message_id"]
        cmd = [str(WORKSPACE / "zoho_mail_reply.py"), message_id]
        if topic:
            cmd.extend(["--topic", topic])
        try:
            result = subprocess.run(cmd, cwd=WORKSPACE, capture_output=True, text=True, check=False)
        except Exception as exc:
            self.send_message(f"Failed to run zoho_mail_reply: {exc}")
            return
        if result.returncode != 0:
            self.send_message(f"Draft failed (exit {result.returncode}):\n{result.stderr.strip()}\n{result.stdout.strip()}")
            return
        self.send_message(f"Draft created for message {message_id}.\n{result.stdout.strip()}")
        self.pending = {}
        self.state.pop("pending", None)

    def cmd_cancel(self) -> None:
        if not self.pending:
            self.send_message("No pending draft to cancel.")
            return
        self.pending = {}
        self.state.pop("pending", None)
        self.send_message("Pending draft cancelled.")

    def cmd_status(self) -> None:
        if not self.pending:
            self.send_message("No pending draft.")
            return
        lines = [
            "Pending draft:",
            f"Message ID: {self.pending.get('message_id')}",
            f"From: {self.pending.get('from')}",
            f"Subject: {self.pending.get('subject')}",
            f"Topic: {self.pending.get('topic')}",
            "Confirm with /confirm [topic] or cancel with /cancel.",
        ]
        self.send_message("\n".join(lines))

    def run(self) -> None:
        self.handle_updates()
        save_state(self.state)


if __name__ == "__main__":
    try:
        bot = TelegramDraftBot()
    except Exception as exc:
        print(f"[telegram-draft] init error: {exc}", file=sys.stderr)
        sys.exit(1)
    bot.run()
