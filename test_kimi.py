#!/usr/bin/env python3
"""
Test script to debug Kimi API authentication.
Reads KIMI_API_KEY directly from secrets/local.env instead of env vars,
so we don't have to fight shell export issues.
"""
import os
import json
import urllib.request
import urllib.error

SECRETS_PATH = os.path.expanduser("/home/mooseondaloosebot/.openclaw/workspace/secrets/local.env")


def load_kimi_key():
    try:
        with open(SECRETS_PATH, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("KIMI_API_KEY="):
                    return line.split("=", 1)[1].strip()
    except FileNotFoundError:
        return None
    return None


def test_kimi_api():
    api_key = load_kimi_key()

    print(f"Secrets file: {SECRETS_PATH}")
    print(f"KIMI_API_KEY found in file: {'Yes' if api_key else 'No'}")
    if api_key:
        print(f"Key prefix: {api_key[:10]}...")
        print(f"Key length: {len(api_key)}")
        print(f"Key suffix: ...{api_key[-10:]}")
    else:
        print("ERROR: No KIMI_API_KEY= line found in secrets/local.env")
        return

    payload = {
        "model": "moonshot-v1-8k",
        "messages": [
            {"role": "user", "content": "Say 'API test successful' and nothing else."}
        ],
        "max_tokens": 20
    }

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}"
    }

    print("\nSending test request to Moonshot API...")

    try:
        req = urllib.request.Request(
            "https://api.moonshot.cn/v1/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )

        with urllib.request.urlopen(req, timeout=30) as response:
            data = json.loads(response.read().decode("utf-8"))
            content = data["choices"][0]["message"]["content"]
            print(f"✓ SUCCESS! Response: {content}")
            return True

    except urllib.error.HTTPError as e:
        error_body = e.read().decode("utf-8")
        print(f"✗ HTTP Error {e.code}: {error_body}")

        if e.code == 401:
            print("\n--- Troubleshooting 401 Error ---")
            print("1. Double-check you copied the ENTIRE key from Moonshot console")
            print("2. Make sure there are no extra spaces before/after the key")
            print("3. The key should start with 'sk-' and be ~50+ characters")
            print("4. Try generating a NEW key (old one may be expired/revoked)")
            print("5. Verify you're using the right account/organization")

    except Exception as e:
        print(f"✗ Error: {type(e).__name__}: {e}")

    return False


if __name__ == "__main__":
    test_kimi_api()
