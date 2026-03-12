#!/usr/bin/env python3
import os
import sys
import json
import urllib.parse
import urllib.request
import urllib.error
import time

BRAVE_API_KEY = None
CACHE_PATH = "/home/mooseondaloosebot/.openclaw/workspace/secrets/brave_cache.json"
CACHE_TTL = 300  # seconds


def load_secret_key_from_file(path="/home/mooseondaloosebot/.openclaw/workspace/secrets/local.env"):
    api_key = None
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip() == "BRAVE_API_KEY":
                    api_key = v.strip()
                    break
    except FileNotFoundError:
        pass
    return api_key


def get_api_key():
    # 1) Environment variable
    api_key = os.environ.get("BRAVE_API_KEY")
    if api_key:
        return api_key
    # 2) Fallback to secrets file
    return load_secret_key_from_file()


def load_cache():
    if not os.path.exists(CACHE_PATH):
        return {}
    try:
        with open(CACHE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_cache(cache: dict):
    try:
        with open(CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(cache, f, indent=2)
    except Exception:
        pass


def brave_search(query, limit=5, base_url="https://api.brave.com", endpoint="/api/search"):
    api_key = get_api_key()
    if not api_key:
        raise SystemExit("BRAVE_API_KEY not found in env or secrets file.")

    # Simple cache check
    cache = load_cache()
    now = time.time()
    key = f"{query}|{limit}"
    if key in cache:
        entry = cache[key]
        if now - entry.get("time", 0) < CACHE_TTL:
            return {"cached": True, **entry["data"]}

    q = urllib.parse.quote(query)
    url = f"{base_url}{endpoint}?q={q}&limit={limit}"
    headers = {"X-Api-Key": api_key}
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = resp.read().decode("utf-8")
            if resp.getcode() != 200:
                return {"raw": body, "status": resp.getcode()}
            try:
                data = json.loads(body)
            except json.JSONDecodeError:
                data = {"raw": body}
            # store in cache
            cache[key] = {"time": now, "data": data}
            save_cache(cache)
            return data
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")
        return {"raw": body, "status": e.code}
    except Exception as e:
        return {"error": str(e)}


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("query", nargs="?", help="search query string")
    ap.add_argument("--limit", type=int, default=5, help="number of results")
    ap.add_argument("--base", default="https://api.brave.com", help="base URL for Brave API")
    args = ap.parse_args()
    if not args.query:
        print("Usage: brave_search.py \"your query\" [--limit N]")
        return
    try:
        data = brave_search(args.query, limit=args.limit, base_url=args.base)
        print(json.dumps(data, indent=2))
    except Exception as e:
        print(f"ERROR performing Brave search: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
