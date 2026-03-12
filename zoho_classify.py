#!/usr/bin/env python3
"""
AI Email Classifier for Zoho Triage
Uses OpenRouter via HTTP API to classify emails into folders.
Reads OPENROUTER_API_KEY directly from secrets/local.env.
"""
import os
import json
import argparse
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


def classify_email(email_data: dict, api_key: str = None) -> dict:
    """Classify an email using OpenRouter API via HTTP. Returns folder/confidence/reason."""
    api_key = api_key or load_openrouter_key()
    if not api_key:
        return {
            "folder": "2- Review",
            "confidence": "low",
            "reason": "No API key found in secrets/local.env (OPENROUTER_API_KEY=...)",
        }

    subject = email_data.get("subject", "")
    sender = email_data.get("from", "")
    snippet = email_data.get("snippet", "")
    to = email_data.get("to", "")
    cc = email_data.get("cc", "")

    recipients = [r.strip() for r in f"{to},{cc}".split(",") if "@" in r.strip()]
    recipient_count = len(recipients)

    prompt = f"""You are an email triage assistant. Analyze this email and classify it into ONE of these folders:

FOLDERS (in priority order):
1. `! - Massimo` = Urgent/important, needs attention within hours. Direct client issues, critical system alerts, deadlines today.
2. `1- To Respond` = Clear human thread expecting a response from Massimo. Replies to Massimo's emails, questions directed at him, ongoing conversations.
3. `2- Review` = Uncertain, needs human judgment. Ambiguous cases, things that don't fit other categories.
4. `4- Receipts_Financials` = Financial documents. Receipts, invoices, payment confirmations, billing statements, transaction alerts.
5. `5- Newsletters` = Bulk/promotional/low-priority. Marketing emails, newsletters, cold outreach, automated notifications, repeated unsolicited emails.

CLASSIFICATION RULES (follow strictly):
- Auto-replies (out of office, delivery status, mailer-daemon) → `2- Review` (mark as read if possible)
- Missing personal greeting + many recipients (3+ people) → `2- Review`
- Receipts/financial keywords (receipt, invoice, payment, paid, statement, billing, refund, transaction) → `4- Receipts_Financials`
- Repeated sender with no reply history + sales outreach language → `5- Newsletters`
- Newsletters/promotions keywords (newsletter, digest, substack, promotion, flash sale) → `5- Newsletters`
- Urgent keywords (urgent, asap, immediate action, required today, deadline today, critical) → `! - Massimo`
- Replies/threads with question marks or "can you"/"could you" → `1- To Respond` (unless clearly newsletter)
- Cold outreach/sales emails with "let me know if relevant", "quick follow up", "bumping this" → `5- Newsletters`
- Support tickets assigned to Massimo → `1- To Respond`
- System alerts about payments failing, balance low → `1- To Respond` (not newsletters)

EMAIL TO CLASSIFY:
- From: {sender}
- Subject: {subject}
- Recipients (To/CC count): {recipient_count}
- Snippet: {snippet}

Respond ONLY with a JSON object in this exact format:
{{"folder": "FOLDER_NAME", "confidence": "high|medium|low", "reason": "brief explanation"}}

Valid folder names: "! - Massimo", "1- To Respond", "2- Review", "4- Receipts_Financials", "5- Newsletters"
"""

    payload = {
        "model": "openai/gpt-4.1-mini",
        "messages": [
            {"role": "system", "content": "You are an expert email triage assistant. Classify emails accurately and concisely."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.1,
        "max_tokens": 150,
    }

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
        "HTTP-Referer": "https://openclaw.ai",  # required by OpenRouter terms
        "X-Title": "massimo-zoho-triage",
    }

    try:
        req = urllib.request.Request(
            "https://openrouter.ai/api/v1/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )

        with urllib.request.urlopen(req, timeout=30) as response:
            data = json.loads(response.read().decode("utf-8"))
            content = data["choices"][0]["message"]["content"].strip()

        if "```json" in content:
            content = content.split("```json", 1)[1].split("```", 1)[0].strip()
        elif "```" in content:
            content = content.split("```", 1)[1].split("```", 1)[0].strip()

        result = json.loads(content)

        valid_folders = ["! - Massimo", "1- To Respond", "2- Review", "4- Receipts_Financials", "5- Newsletters"]
        if result.get("folder") not in valid_folders:
            result["folder"] = "2- Review"
            result["confidence"] = "low"
            result["reason"] = "Model returned invalid folder, defaulting to Review"

        return result

    except urllib.error.HTTPError as e:
        error_body = e.read().decode("utf-8")
        return {
            "folder": "2- Review",
            "confidence": "low",
            "reason": f"API error {e.code}: {error_body[:100]}",
        }
    except Exception as e:
        return {
            "folder": "2- Review",
            "confidence": "low",
            "reason": f"Classification error: {str(e)[:100]}",
        }


def main():
    parser = argparse.ArgumentParser(description="Classify email using AI")
    parser.add_argument("--from", dest="sender", required=True, help="Sender email")
    parser.add_argument("--subject", required=True, help="Email subject")
    parser.add_argument("--snippet", default="", help="Email snippet/preview")
    parser.add_argument("--to", default="", help="To recipients")
    parser.add_argument("--cc", default="", help="CC recipients")
    parser.add_argument("--json", action="store_true", help="Output as JSON")

    args = parser.parse_args()

    email_data = {
        "from": args.sender,
        "subject": args.subject,
        "snippet": args.snippet,
        "to": args.to,
        "cc": args.cc,
    }

    result = classify_email(email_data)

    if args.json:
        print(json.dumps(result))
    else:
        print(result["folder"])


if __name__ == "__main__":
    main()
