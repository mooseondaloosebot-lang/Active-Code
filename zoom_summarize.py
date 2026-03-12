#!/usr/bin/env python3
"""
Summarize a Zoom transcript using OpenRouter (gpt-4.1-mini).

Usage:
  python3 zoom_summarize.py /path/to/transcript.txt "https://zoom.us/rec/..."

Outputs a Markdown file next to the transcript:
  <transcript_basename>.summary.md
"""
import os
import sys
import json
import urllib.request
import urllib.error

SECRETS_PATH = "/home/mooseondaloosebot/.openclaw/workspace/secrets/local.env"


def load_openrouter_key():
    try:
        with open(SECRETS_PATH, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("OPENROUTER_API_KEY="):
                    return line.split("=", 1)[1].strip()
    except FileNotFoundError:
        return None
    return None


def call_openrouter(prompt: str, host: str | None = None) -> str:
    api_key = load_openrouter_key()
    if not api_key:
        raise RuntimeError("No OPENROUTER_API_KEY found in secrets/local.env")

    # Choose a title based on host for easier tracing
    title = "massimo-zoom-summary"
    if host == "rohan":
        title = "rohan-zoom-summary"

    payload = {
        "model": "openai/gpt-4.1-mini",
        "messages": [
            {
                "role": "system",
                "content": "You are an expert meeting summarizer. You produce concise, structured notes and action items.",
            },
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.2,
        "max_tokens": 1600 if host == "rohan" else 800,
    }

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
        "HTTP-Referer": "https://openclaw.ai",
        "X-Title": title,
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
    if len(sys.argv) < 3:
        print("Usage: python3 zoom_summarize.py /path/to/transcript.txt 'ZOOM_LINK'", file=sys.stderr)
        sys.exit(1)

    transcript_path = sys.argv[1]
    zoom_link = sys.argv[2]

    if not os.path.isfile(transcript_path):
        print(f"Error: transcript file not found: {transcript_path}", file=sys.stderr)
        sys.exit(1)

    with open(transcript_path, "r", encoding="utf-8") as f:
        transcript = f.read()

    basename = os.path.basename(transcript_path)
    out_path = os.path.join(os.path.dirname(transcript_path), basename + ".summary.md")

    # Determine host (massimo vs rohan) from environment
    host = os.environ.get("FATHOM_HOST", "massimo").lower()

    # Truncate transcript if extremely long to keep cost sane
    max_chars = 24000
    if len(transcript) > max_chars:
        transcript = transcript[:max_chars] + "\n[Transcript truncated]"

    # Build host-specific prompt
    if host == "rohan":
        # Sandler-style, deep structured notes for Rohan's calls
        prompt = f"""GOAL
Turn the provided meeting transcript into structured notes that match the style, depth, and formatting of the example:
- Clear section headers
- Bullets with sub-bullets
- Sales discovery framing (Sandler)
- Capture specifics: tools, workflows, numbers, objections, next steps
- Keep it crisp, no fluff, no generic advice

INPUT
You are given a Zoom meeting transcript and recording link.

Zoom recording link: {zoom_link}

Transcript:
{transcript}

OUTPUT RULES
- Output ONLY the notes (no intro, no “here’s what I found”).
- Use the exact section structure below, in this order.
- Write in concise bullets. Each bullet should contain a concrete fact from the meeting.
- If something is unknown or not mentioned, write: "Not mentioned" (do NOT invent).
- Keep names as spoken; if unclear label as "Speaker 1 / Speaker 2".
- Preserve important numbers, dates, tools, pricing, time windows, and constraints.
- If conflicting info appears, include both and flag "Potential conflict".
- Include short direct quotes ONLY when they are especially useful (max 1–2 per section, <20 words each).

STYLE
- Sound like an ops-ready sales summary (Fathom-like).
- Prefer specifics over summaries.
- No paragraphs. Only bullets and sub-bullets.

SECTION TEMPLATE (must follow exactly)

[Meeting Title: infer a short title]
[Attendees: list names + roles if known]
[Date/Time: if present]

Sandler Selling System Notes

Bonding and Rapport
- ...
- ...

Up-front Contract
- ...
- ...

Pain

Surface Level Problems
- ...
- ...

Reasons For The Problems
- ...
- ...

Impact
- Organizational: ...
- Personal (buyer/user): ...
- Risk: ...

Investment
- Pricing discussed:
  - ...
- Commercial terms / constraints:
  - ...
- Discounts / promos:
  - ...

Decision-Making Process
- ...
- ...
- Timeline: ...

Present Solution
- Product/approach presented:
  - ...
- Mapping to pain (tie features to problems):
  - ...
- Integrations / technical notes:
  - ...
- Limitations / caveats stated:
  - ...

Post-Sale Follow-up
- Onboarding plan:
  - ...
- Support model:
  - ...
- Adoption risks / prevention of remorse:
  - ...

Other Useful Information
- Current stack / tools:
  - ...
- Compliance / security:
  - ...
- Stakeholder notes:
  - ...
- Open questions:
  - ...

Clear Future Commitment
- Next steps (owner + date if mentioned):
  - ...
- Customer commitments:
  - ...
- Seller commitments:
  - ...

QUALITY CHECK (silent—do not output this section)
Internally verify:
- Each section has at least 2 bullets if possible
- No hallucinations
- Key numbers and commitments are captured
- Next steps are explicit and owned
"""
    else:
        # Default Massimo-style summary
        prompt = f"""You are summarizing a Zoom meeting.

Zoom recording link: {zoom_link}

Transcript:
{transcript}

Produce output in **Markdown** with exactly these sections:

# Meeting Summary
- 3-7 bullet points summarizing the key themes and outcomes.

## Notes
- Bullet list of important details (facts, dates, numbers, constraints, ideas).

## Action Items
- Bullet list of concrete tasks in the exact format: `- [ ] Owner – task (evidence: "short quote"; include due info if mentioned)`.
- Treat anything the owner clearly offers or agrees to handle as an action item (e.g., "I'll send…", "Let me introduce…", "We’ll cover…"). Ignore vague suggestions.
- If there are no explicit assignments for anyone, write `No explicit action items were assigned.` as a plain sentence (no checkbox bullets).

## Risks / Open Questions
- Bullet list of any risks, uncertainties, or follow-ups that came up.

Do not include the raw transcript in your answer. Keep it concise and business-focused.
"""

    print(f"Summarizing transcript {transcript_path} for host={host} ...")
    summary_md = call_openrouter(prompt, host=host)

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(summary_md)

    print(f"Done. Summary written to: {out_path}")


if __name__ == "__main__":
    main()
