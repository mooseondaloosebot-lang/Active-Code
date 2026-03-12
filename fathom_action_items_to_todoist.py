#!/usr/bin/env python3
"""Parse 'fathom-lite' Zoom summary files and push Massimo-owned action items to Todoist."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Iterable, List, Tuple

from todoist_add_task import TaskPayload, create_task, load_token

STATE_PATH = Path("todoist_action_state.json")
TARGET_OWNER = "massimo"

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
    """Return list of (owner, task_text, due_string, evidence) tuples."""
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


def main() -> None:
    parser = argparse.ArgumentParser(description="Send Massimo-owned action items from summary files to Todoist")
    parser.add_argument("summaries", nargs="+", help="Path(s) to *.summary.md files")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be created without hitting Todoist")
    args = parser.parse_args()

    token = load_token()
    state = load_state()
    created: list[dict] = []

    for path_str in args.summaries:
        summary_path = Path(path_str).expanduser().resolve()
        if not summary_path.exists():
            print(f"Missing summary file: {summary_path}")
            continue
        actions = parse_action_items(summary_path)
        if not actions:
            print(f"No action items found in {summary_path.name}")
            continue
        key = str(summary_path)
        seen_hashes = set(state.get(key, []))

        for owner, task_text, due_string, evidence in actions:
            if not should_push(owner):
                continue
            digest = hashlib.sha1(f"{owner}\u241f{task_text}".encode("utf-8")).hexdigest()
            if digest in seen_hashes:
                continue
            description_parts = [f"From {summary_path.name}"]
            if evidence:
                description_parts.append(f"Evidence: {evidence}")
            payload = TaskPayload(
                content=task_text,
                description="\n".join(description_parts),
                due_string=due_string,
            )
            if args.dry_run:
                print(f"DRY RUN → would create Todoist task: {task_text} (due={due_string or 'n/a'})")
                if evidence:
                    print(f"  Evidence: {evidence}")
            else:
                task = create_task(payload, token)
                print(f"Created Todoist task: {task['content']} (id={task['id']})")
                created.append(task)
            seen_hashes.add(digest)
        state[key] = list(seen_hashes)

    if not args.dry_run:
        save_state(state)

if __name__ == "__main__":
    main()
