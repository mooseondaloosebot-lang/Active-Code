#!/usr/bin/env bash
cd /home/mooseondaloosebot/.openclaw/workspace
LIMIT=20 AI_MODE=ai DRY_RUN=0 ./zoho_move_ai.sh >> zoho-move.log 2>&1
