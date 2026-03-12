#!/usr/bin/env python3
"""Email Fathom/Zoom action items into Things (one task per action)."""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Iterable, List, Tuple
import re

import zoho_mail_reply as zm

STATE_PATH = Path("todoist_action_state.json")
THINGS_EMAIL = "add-to-things-fsys6aymlscstn2zs3jz2@things.email"
DEFAULT_ACCOUNT = "mooseondaloosebot@gmail.com"
TARGET_OWNER = "massimo"
DOWNLOAD_DIR = Path.home() / "Downloads"

FOLLOWUP_STATE_PATH = Path("fathom_followup_state.json")
FOLLOWUP_KEYWORDS = ("follow up", "follow-up", "email")

ACTION_BULLET_RE = re.compile(r"^- \[[ xX]\]\s*(.+)$")
DUE_RE = re.compile(r"\(\s*due[:\s]+([^\)]+)\)", re.IGNORECASE)
EVIDENCE_RE = re.compile(r"\(\s*evidence:\s*(.+)\)\s*$", re.IGNORECASE)


def load_state() -> dict[str, list[str]]:
    if not STATE_PATH.exists():
        return {}
    try:
        data = json.loads(STATE_PATH.read_text())
        if isinstance(data, dict):
            return {str(k): list(v) for k, v in data.get("entries", data).items()}
    except json.JSONDecodeError:
        pass
    return {}


def save_state(state: dict[str, list[str]]) -> None:
    STATE_PATH.write_text(json.dumps({"entries": state}, indent=2))


def load_followup_state() -> dict[str, dict[str, dict]]:
    if not FOLLOWUP_STATE_PATH.exists():
        return {}
    try:
        data = json.loads(FOLLOWUP_STATE_PATH.read_text())
        if isinstance(data, dict):
            return {str(k): v for k, v in data.items()}
    except json.JSONDecodeError:
        pass
    return {}


def save_followup_state(state: dict[str, dict[str, dict]]) -> None:
    FOLLOWUP_STATE_PATH.write_text(json.dumps(state, indent=2))


def section_lines(lines: List[str], header: str) -> Iterable[str]:
    inside = False
    header_lower = header.strip().lower()
    for line in lines:
        stripped = line.strip()
        if stripped.lower() == header_lower:
            inside = True
            continue
        if inside and stripped.startswith("## "):
            break
        if inside:
            yield line.rstrip("\n")


def parse_action_items(summary_path: Path) -> list[Tuple[str, str, str | None, str | None]]:
    """Return list of (owner, task, due, evidence)."""
    text = summary_path.read_text(encoding="utf-8")
    lines = text.splitlines()
    actions: list[Tuple[str, str, str | None, str | None]] = []
    for line in section_lines(lines, "## Action Items"):
        match = ACTION_BULLET_RE.match(line.strip())
        if not match:
            continue
        rest = match.group(1).strip()
        owner = None
        task = rest
        for sep in (" – ", " - "):
            if sep in rest:
                owner, task = rest.split(sep, 1)
                break
        if not owner:
            owner = TARGET_OWNER.title()
        owner_clean = owner.strip()
        task_clean = task.strip()
        if not task_clean:
            continue
        due_match = DUE_RE.search(task_clean)
        due_string = None
        if due_match:
            due_string = due_match.group(1).strip()
            start, end = due_match.span()
            task_clean = (task_clean[:start] + task_clean[end:]).strip()
        evidence = None
        ev_match = EVIDENCE_RE.search(task_clean)
        if ev_match:
            evidence = ev_match.group(1).strip().strip('"')
            task_clean = task_clean[:ev_match.start()].rstrip("-–—:;,. ")
        actions.append((owner_clean, task_clean.strip(), due_string, evidence))
    return actions


def should_push(owner: str) -> bool:
    owner_l = owner.lower().strip()
    provider_aliases = {"provider", "crm provider", "company", "blue mortgage", "bluemortgage", "massimo", "mossimo"}
    if "client" in owner_l or "prospect" in owner_l:
        return False
    return (
        owner_l.startswith(TARGET_OWNER)
        or owner_l in provider_aliases
        or "provider" in owner_l
        or "company" in owner_l
        or "mossimo" in owner_l
    )


def needs_followup(task_text: str) -> bool:
    text = task_text.lower()
    return any(keyword in text for keyword in FOLLOWUP_KEYWORDS)


def load_meeting_metadata(meeting_id: str) -> dict:
    meta_path = DOWNLOAD_DIR / f"zoom_{meeting_id}_metadata.json"
    if not meta_path.exists():
        return {}
    try:
        return json.loads(meta_path.read_text())
    except json.JSONDecodeError:
        return {}


def derive_client_name(meeting_id: str) -> str:
    meta = load_meeting_metadata(meeting_id)
    for key in ("contact_name", "subject"):
        value = meta.get(key)
        if value:
            return value
    return meeting_id


def format_task_body(summary_path: Path, client_name: str, owner: str, task_text: str, due_string: str | None, evidence: str | None) -> str:
    lines = [
        f"Client: {client_name}",
        f"Meeting summary: {summary_path}",
        "",
        f"Task: {task_text}",
        f"Owner: {owner}",
    ]
    if due_string:
        lines.append(f"Due: {due_string}")
    if evidence:
        lines.append(f"Evidence: {evidence}")
    lines.append("")
    lines.append("(Auto-generated by Fathom Lite)")
    return "\n".join(lines)


def extract_section_text(summary_path: Path, header: str) -> str:
    content = summary_path.read_text(encoding="utf-8")
    lines = content.splitlines()
    section = [line for line in section_lines(lines, header)]
    return "\n".join(line.strip() for line in section if line.strip())


def build_followup_prompt(contact_name: str, action_text: str, summary_excerpt: str) -> str:
    summary_block = summary_excerpt or "(no meeting summary provided)"
    instructions = (
        "Compose a short follow-up email for Massimo."
        " Use a single-sentence intro followed by concise dash bullets (max 5)."
        " Emphasize the requested action and next steps, keeping the tone direct and helpful."
        " End with the lines 'Cheers,' and 'Massimo Ianniruberto'."
    )
    return textwrap.dedent(
        f"""
        {instructions}

        Recipient: {contact_name}
        Key action: {action_text}

        Meeting summary:
        {summary_block}
        """
    ).strip()


def derive_followup_topic(task_text: str) -> str:
    topic = task_text.split("(", 1)[0].strip(" -:")
    return topic or "Update"


def ensure_mail_session(env: dict[str, str], cache: dict[str, str]) -> dict[str, str]:
    if cache.get("auth_header"):
        return cache
    required = ["ZOHO_CLIENT_ID", "ZOHO_CLIENT_SECRET", "ZOHO_REFRESH_TOKEN", "ZOHO_ACCOUNT_ID"]
    missing = [key for key in required if not env.get(key)]
    if missing:
        raise RuntimeError(f"Missing Zoho secrets: {', '.join(missing)}")
    token = zm.refresh_zoho_token(env)
    cache.update(
        {
            "auth_header": f"Zoho-oauthtoken {token}",
            "base": f"https://mail.zoho.{env.get('ZOHO_REGION', 'com')}",
            "account_id": env["ZOHO_ACCOUNT_ID"],
            "from_addr": env.get("ZOHO_REPLY_ADDRESS", "mianniruberto@bluroot.ca"),
        }
    )
    return cache


def create_followup_draft(
    summary_path: Path,
    meeting_id: str,
    client_name: str,
    task_text: str,
    metadata: dict,
    env: dict[str, str],
    mail_session: dict[str, str],
    dry_run: bool,
) -> dict | None:
    contact_email = metadata.get("contact_email")
    if not contact_email:
        print(f"[follow-up] Skipping draft for {meeting_id}: missing contact email")
        return None
    contact_name = metadata.get("contact_name") or client_name
    summary_excerpt = extract_section_text(summary_path, "## Summary")
    prompt = build_followup_prompt(contact_name, task_text, summary_excerpt)
    topic = derive_followup_topic(task_text)
    subject = zm.format_followup_subject(topic)
    if dry_run:
        print(f"[follow-up] DRY RUN draft for {contact_name} <{contact_email}> :: {subject}")
        return {"subject": subject, "id": "dry-run"}
    session = ensure_mail_session(env, mail_session)
    reply_text = zm.call_openrouter(env, prompt)
    html_body = zm.text_to_html(reply_text)
    payload = {
        "fromAddress": session["from_addr"],
        "toAddress": contact_email,
        "subject": subject,
        "mode": "draft",
        "mailFormat": "html",
        "content": html_body,
    }
    resp = zm.create_draft(session["base"], session["account_id"], payload, session["auth_header"])
    draft_id = resp.get("data", {}).get("messageId", "unknown")
    print(f"[follow-up] Draft created for {contact_name} ({contact_email}) → {subject} (Zoho ID {draft_id})")
    return {"subject": subject, "id": draft_id}



def send_email(account: str, to_addr: str, subject: str, body: str, dry_run: bool = False) -> None:
    if dry_run:
        print(f"DRY RUN → {subject}\n{body}")
        return
    proc = subprocess.run(
        [
            "gog",
            "gmail",
            "send",
            "--account",
            account,
            "--to",
            to_addr,
            "--subject",
            subject,
            "--body-file",
            "-",
        ],
        input=body,
        text=True,
        capture_output=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"gog gmail send failed: {proc.stderr.strip()}")


def process_summary(path_str: str, account: str, to_addr: str, dry_run: bool, state: dict[str, list[str]], env: dict[str, str], follow_state: dict[str, dict[str, dict]]):
    summary_path = Path(path_str).expanduser().resolve()
    if not summary_path.exists():
        print(f"Missing summary file: {summary_path}")
        return
    actions = [a for a in parse_action_items(summary_path) if should_push(a[0])]
    if not actions:
        print(f"No Massimo-owned action items in {summary_path.name}")
        return

    key = str(summary_path)
    seen_hashes = set(state.get(key, []))

    meeting_id = summary_path.name.split("_audio", 1)[0].replace("zoom_", "")
    client_name = derive_client_name(meeting_id)
    metadata = load_meeting_metadata(meeting_id)
    mail_session: dict[str, str] = {}
    follow_entries = follow_state.setdefault(key, {})

    sent_any = False
    for owner, task_text, due_string, evidence in actions:
        digest = hashlib.sha1(f"{owner}␟{task_text}".encode("utf-8")).hexdigest()
        if digest in seen_hashes:
            continue

        follow_info = None
        if needs_followup(task_text):
            follow_info = follow_entries.get(digest)
            if not follow_info:
                try:
                    follow_info = create_followup_draft(
                        summary_path,
                        meeting_id,
                        client_name,
                        task_text,
                        metadata,
                        env,
                        mail_session,
                        dry_run,
                    )
                    if follow_info and not dry_run:
                        follow_entries[digest] = follow_info
                except Exception as exc:
                    print(f"[follow-up] Failed to create draft for '{task_text}': {exc}")
                    follow_info = None

        body = format_task_body(summary_path, client_name, owner, task_text, due_string, evidence)
        if follow_info:
            body += f"\nFollow-up draft ready: {follow_info['subject']} (Zoho ID {follow_info['id']})"
        subject = f"{client_name} - {task_text}"
        send_email(account, to_addr, subject, body, dry_run=dry_run)
        seen_hashes.add(digest)
        sent_any = True
        if dry_run:
            print("--")
        else:
            print(f"Sent Things reminder: {subject}")

    if sent_any and not dry_run:
        state[key] = list(seen_hashes)
    elif not sent_any:
        print(f"All action items already sent for {summary_path.name}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Send Massimo-owned action items from summary files to Things")
    parser.add_argument("summaries", nargs="+", help="Path(s) to *.summary.md files")
    parser.add_argument("--account", default=DEFAULT_ACCOUNT, help="Gmail account configured in gog")
    parser.add_argument("--to", default=THINGS_EMAIL, help="Things email address")
    parser.add_argument("--dry-run", action="store_true", help="Print instead of emailing")
    args = parser.parse_args()

    state = load_state()
    follow_state = load_followup_state()
    env = zm.load_env(zm.SECRETS_PATH)
    for summary in args.summaries:
        process_summary(summary, args.account, args.to, args.dry_run, state, env, follow_state)
    if not args.dry_run:
        save_state(state)
        save_followup_state(follow_state)

if __name__ == "__main__":
    main()
