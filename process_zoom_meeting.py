#!/usr/bin/env python3
"""Run the full Fathom Lite pipeline for a Zoom meeting."""
from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

DOWNLOAD_DIR = Path.home() / "Downloads"


def run(cmd: list[str]) -> None:
    print("→", " ".join(cmd))
    subprocess.run(cmd, check=True)


def extract_zoom_link(note_path: Path) -> str:
    if not note_path.exists():
        return "N/A"
    for line in note_path.read_text(encoding="utf-8").splitlines():
        if line.lower().startswith("zoom recording:"):
            return line.split(":", 1)[1].strip()
    return "N/A"


def main() -> None:
    parser = argparse.ArgumentParser(description="Run download → note → CRM → summary → Things pipeline")
    parser.add_argument("meeting_id", help="Zoom meeting ID or UUID (as used by zoom_download_and_transcribe.py)")
    parser.add_argument("--skip-download", action="store_true", help="Skip download/transcribe step")
    args = parser.parse_args()

    meeting_id = args.meeting_id

    transcript_path = DOWNLOAD_DIR / f"zoom_{meeting_id}_audio.m4a.transcript.txt"
    note_path = Path(str(transcript_path) + ".note.md")
    summary_path = Path(str(transcript_path) + ".summary.md")

    if not args.skip_download:
        run(["python3", "zoom_download_and_transcribe.py", meeting_id])

    run(["python3", "zoom_meeting_note.py", meeting_id])
    run(["python3", "zoom_to_zoho_note.py", meeting_id])

    zoom_link = extract_zoom_link(note_path)
    if not transcript_path.exists():
        raise SystemExit(f"Transcript not found: {transcript_path}")

    run(["python3", "zoom_summarize.py", str(transcript_path), zoom_link])

    if not summary_path.exists():
        raise SystemExit(f"Summary file not found after summarize step: {summary_path}")

    run(["python3", "fathom_action_items_to_things.py", str(summary_path)])

    print("✔ Pipeline complete")

if __name__ == "__main__":
    main()
