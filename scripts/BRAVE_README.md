Brave Search Script (with optional features)

This directory now includes:
- brave_search.py: Core Brave search API client with optional caching and non-JSON fallback.
- run_brave_search.sh: Launcher that loads BRAVE_API_KEY from secrets if not in env and runs brave_search.py.
- brave_cache.json (hidden in secrets) for local results caching.

How to use:
- Ensure BRAVE_API_KEY is in /home/mooseondaloosebot/.openclaw/workspace/secrets/local.env
  BRAVE_API_KEY=your_key_here
- Run a quick test: /home/mooseondaloosebot/.openclaw/workspace/scripts/run_brave_search.sh "OpenClaw"
- If Brave returns non-JSON, brave_search.py will print RAW_BRAVE_RESPONSE: followed by the body for debugging.

Notes:
- The script caches results for 5 minutes by default; adjust CACHE_TTL in brave_search.py if you want longer/shorter lifetimes.
- You can disable caching by setting CACHE_TTL to 0 if you want every request to hit the Brave API.
