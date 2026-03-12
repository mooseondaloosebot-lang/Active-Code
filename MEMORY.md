# MEMORY.md

## User preferences
- When Massimo provides profile/contact details (e.g., email), persist them to memory files immediately.
- Massimo is a tinkerer, not a coder; prefer step-by-step instructions and low-code approaches.
- For Zoho Mail automation, prefer inbox-zero triage via folder moves first (before reply drafting), with clear folder rules and cron-based operation.
- Zoho triage rule: if greeting does not address Massimo (e.g., "Hi Massimo") and thread has multiple recipients, route to `2- Review`.
- Zoho triage rule: automatic replies should be marked read when possible; otherwise route to `2- Review`.
- Zoho triage improvement target: for uncertain messages, check prior reply history; if no history, bias toward spam/newsletter handling.
- Zoho triage rule: repeated sender emails with no replies from Massimo should be classified as `5- Newsletters` (especially with patterns like "unsubscribe" or salesy outreach such as "let me know if relevant").
- Cost preference: keep agent context windows as small as practical (minimal context handoff to sub-agents/scheduled runs) to reduce token spend.
- Zoho "To Respond" summaries should include the key ask plus a recommended next action for each email, not just quoted snippets.
- Exec/shell access is already configured via the node host; avoid redoing the pairing/allowlist steps unless the environment changes.

## Workspace layout
- All custom scripts Moose has written for Massimo live in the workspace root: `/home/mooseondaloosebot/.openclaw/workspace/`
- Key scripts found there (as of 2026-03-12):
  - `zoho_summary_to_telegram.py` — summarizes Zoho "1- To Respond" emails and sends to Telegram
  - `telegram_draft_bot.py` — Telegram draft bot
  - `zoho_classify.py` — Zoho email classifier
  - `zoho_triage.sh` — Zoho triage shell script
  - `zoho_move_ai.sh` / `zoho_move_v2.sh` — Zoho folder-move scripts
  - `zoom_cron.py` / `zoom_summarize.py` / `process_zoom_meeting.py` / `zoom_meeting_note.py` — Zoom meeting processing
  - `run_zoho_ai_hourly.sh` — hourly Zoho AI runner
- Secrets (API keys, tokens) live in `secrets/local.env`
- State files: `zoho-summary-state.json`, `telegram-draft-state.json`, `zoho-summary.log`, `zoho-move.log`, `zoom_cron.log`
- System crontab (`crontab -l`) drives scheduled execution of these scripts
- When looking for "code I wrote", search the workspace root first (`/home/mooseondaloosebot/.openclaw/workspace/`)
- All cron jobs should be anchored to TZ=America/Toronto (Toronto time) as the global default. This includes DST handling, so crons run according to America/Toronto and DST transitions.

## Known details
- Massimo's provided email: `mooseondaloosebot@gmail.com` (given 2026-02-17).
- Email drafting style: short, direct, bullet-heavy, close with 'Cheers,' and signature 'Massimo Ianniruberto' if Zoho doesn’t auto-insert; subject lines prefixed with 'Follow up - <topic>'; note Zoho drafts in linked Things tasks.
- Cost guardrail: keep assistant (Codex) usage under $10/day unless Massimo explicitly approves more.
- Model preference: reserve Codex for hardcore coding only; route other AI requests through OpenRouter by default.
- Token discipline: Massimo explicitly asked to minimize OpenRouter token usage without impacting performance. Keep replies concise, batch tool calls, avoid verbose planning text.

## Deployment / Source Control
- GitHub repo (source of truth): `git@github.com:mooseondaloosebot-lang/Active-Code.git`
- GitHub username: `mooseondaloosebot-lang`
- Working repo: `/home/mooseondaloosebot/.openclaw/workspace`
- Auth: SSH
- Branch: `main`
- Workflow: check `git status` → code changes → `git add .` → `git commit -m "<msg>"` → `git push`
- Never commit: `.env`, `secrets/*`, logs, state json, `__pycache__`, runtime memory artifacts
- Preferred flow: laptop edits → GitHub → server pull (avoid treating live server as long-term source of truth)
- Deployment/source-control guidance added to AGENTS.md and BOOTSTRAP.md (2026-03-12)

## Executive summary

- Objective: lean, credit-efficient deployment and source control workflow; GitHub as canonical codebase; SSH-based push; minimal OpenRouter usage.
- Actions taken today:
  - Updated AGENTS.md and BOOTSTRAP.md with deployment/source-control guidance.
  - Appended deployment notes to memory; created memory/2026-03-12.md detailing changes.
  - Stored a compact decision log and aligned with the one-shot onboarding bootstrap scripts.
- Current posture:
  - Mono-repo bootstrap ready for push to mooseondaloosebot-lang/main via SSH
  - Onboarding script available for one-shot bootstrap
  - Ongoing emphasis on small token usage and minimal model usage in tooling
- Next steps:
  - Optionally generate executive summaries occasionally for quick review
  - Continue compacting prompts and consolidating tool usage to save tokens

