#!/usr/bin/env python3
"""Lightweight helper to create Todoist tasks via the /api/v1/tasks endpoint."""
from __future__ import annotations

import argparse
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.error import HTTPError
from urllib.request import Request, urlopen

DEFAULT_SECRETS = Path('secrets/local.env')

def load_token(secrets_path: Path = DEFAULT_SECRETS) -> str:
    if not secrets_path.exists():
        raise FileNotFoundError(f"Secrets file not found: {secrets_path}")
    token: Optional[str] = None
    for line in secrets_path.read_text().splitlines():
        if line.startswith('TODOIST_API_TOKEN='):
            token = line.split('=', 1)[1].strip()
            break
    if not token:
        raise RuntimeError('TODOIST_API_TOKEN not set in secrets/local.env')
    return token

@dataclass
class TaskPayload:
    content: str
    description: Optional[str] = None
    project_id: Optional[str] = None
    due_string: Optional[str] = None
    priority: Optional[int] = None

    def to_json(self) -> bytes:
        payload: dict[str, object] = {'content': self.content}
        if self.description:
            payload['description'] = self.description
        if self.project_id:
            payload['project_id'] = self.project_id
        if self.due_string:
            payload['deadline'] = {'string': self.due_string}
        if self.priority:
            payload['priority'] = self.priority
        return json.dumps(payload).encode('utf-8')

def create_task(payload: TaskPayload, token: str) -> dict:
    req = Request(
        'https://api.todoist.com/api/v1/tasks',
        data=payload.to_json(),
        headers={
            'Authorization': f'Bearer {token}',
            'Content-Type': 'application/json',
        },
    )
    with urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode('utf-8'))

def main() -> None:
    parser = argparse.ArgumentParser(description='Create a Todoist task via API v1.')
    parser.add_argument('content', help='Task title/content')
    parser.add_argument('--description', help='Optional task description')
    parser.add_argument('--project-id', help='Optional Todoist project ID')
    parser.add_argument('--due-string', help='Natural language due string ("tomorrow 9am")')
    parser.add_argument('--priority', type=int, choices=range(1, 5), help='Priority (1-4)')
    parser.add_argument('--secrets-path', type=Path, default=DEFAULT_SECRETS, help='Path to secrets file')
    args = parser.parse_args()

    token = load_token(args.secrets_path)
    payload = TaskPayload(
        content=args.content,
        description=args.description,
        project_id=args.project_id,
        due_string=args.due_string,
        priority=args.priority,
    )
    try:
        task = create_task(payload, token)
    except HTTPError as e:
        body = e.read().decode('utf-8')
        raise SystemExit(f'Request failed ({e.code}): {body}')

    print(json.dumps(task, indent=2))

if __name__ == '__main__':
    main()
