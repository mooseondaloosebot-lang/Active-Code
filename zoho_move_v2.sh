#!/usr/bin/env bash
set -euo pipefail

ENV_FILE="/home/mooseondaloosebot/.openclaw/workspace/secrets/local.env"
LOG_FILE="/home/mooseondaloosebot/.openclaw/workspace/zoho-move.log"
SEEN_FILE="/home/mooseondaloosebot/.openclaw/workspace/zoho-seen-ids.txt"
SENDER_COUNT_FILE="/home/mooseondaloosebot/.openclaw/workspace/zoho-sender-counts.tsv"

source "$ENV_FILE"

: "${ZOHO_CLIENT_ID:?missing}"
: "${ZOHO_CLIENT_SECRET:?missing}"
: "${ZOHO_REFRESH_TOKEN:?missing}"
: "${ZOHO_ACCOUNT_ID:?missing}"
: "${ZOHO_FOLDER_INBOX:?missing}"
: "${ZOHO_FOLDER_URGENT:?missing}"
: "${ZOHO_FOLDER_RESPOND:?missing}"
: "${ZOHO_FOLDER_REVIEW:?missing}"
: "${ZOHO_FOLDER_RECEIPTS:?missing}"
: "${ZOHO_FOLDER_NEWS:?missing}"

ZOHO_REGION="${ZOHO_REGION:-com}"
MAIL_BASE="https://mail.zoho.${ZOHO_REGION}"
ACCOUNTS_BASE="https://accounts.zoho.${ZOHO_REGION}"
DRY_RUN="${DRY_RUN:-1}"   # 1 = no move, 0 = move for real
LIMIT="${LIMIT:-12}"      # lower API volume by default

timestamp() { date '+%Y-%m-%d %H:%M:%S'; }
mkdir -p "$(dirname "$SEEN_FILE")"
touch "$SEEN_FILE" "$SENDER_COUNT_FILE"

echo "$(timestamp) refreshing token..." | tee -a "$LOG_FILE"
TOKEN_JSON=$(curl -sS -X POST "${ACCOUNTS_BASE}/oauth/v2/token" \
  -d "refresh_token=${ZOHO_REFRESH_TOKEN}" \
  -d "client_id=${ZOHO_CLIENT_ID}" \
  -d "client_secret=${ZOHO_CLIENT_SECRET}" \
  -d "grant_type=refresh_token")

ZOHO_ACCESS_TOKEN=$(echo "$TOKEN_JSON" | jq -r '.access_token')
if [[ -z "${ZOHO_ACCESS_TOKEN}" || "${ZOHO_ACCESS_TOKEN}" == "null" ]]; then
  echo "$(timestamp) token refresh failed: $TOKEN_JSON" | tee -a "$LOG_FILE"
  exit 1
fi

AUTH="Authorization: Zoho-oauthtoken ${ZOHO_ACCESS_TOKEN}"

echo "$(timestamp) fetching inbox messages (limit=${LIMIT})..." | tee -a "$LOG_FILE"
MSGS_JSON=$(curl -sS \
  "${MAIL_BASE}/api/accounts/${ZOHO_ACCOUNT_ID}/messages/view?folderId=${ZOHO_FOLDER_INBOX}&limit=${LIMIT}" \
  -H "$AUTH")

echo "$MSGS_JSON" | jq -c '
  .. | objects
  | select(.messageId? or .mailId?)
  | {
      id: (.messageId // .mailId // ""),
      subject: (.subject // ""),
      from: (.fromAddress // .sender // .from // ""),
      snippet: (.summary // .content // .snippet // ""),
      to: (.toAddress // .to // ""),
      cc: (.ccAddress // .cc // "")
    }
' | while IFS= read -r row; do
  id=$(echo "$row" | jq -r '.id')
  subject=$(echo "$row" | jq -r '.subject')
  from=$(echo "$row" | jq -r '.from')
  snippet=$(echo "$row" | jq -r '.snippet')
  to_raw=$(echo "$row" | jq -r '.to')
  cc_raw=$(echo "$row" | jq -r '.cc')

  [[ -z "$id" ]] && continue

  if grep -Fxq "$id" "$SEEN_FILE"; then
    echo "$(timestamp) [skip-seen] id=$id" >> "$LOG_FILE"
    continue
  fi

  text="$(echo "$subject $from $snippet" | tr '[:upper:]' '[:lower:]')"
  sender_lc="$(echo "$from" | tr '[:upper:]' '[:lower:]')"

  # recipient-count heuristic from to/cc fields (best effort)
  recipients_csv="${to_raw},${cc_raw}"
  recipient_count=$(echo "$recipients_csv" | awk -F',' '{c=0; for(i=1;i<=NF;i++) if($i ~ /@/) c++; print c}')

  # default: low confidence -> Review
  target="$ZOHO_FOLDER_REVIEW"
  bucket="2- Review"
  mark_read="0"

  # Rule: auto-replies -> Review + mark as read
  if [[ "$text" =~ automatic\ reply|auto\ reply|out\ of\ office|autoreply|delivery\ status\ notification|mailer-daemon|undeliverable ]]; then
    target="$ZOHO_FOLDER_REVIEW"; bucket="2- Review"; mark_read="1"
  fi

  # Rule: direct-greeting missing + many recipients -> Review
  if (( recipient_count >= 3 )); then
    if [[ ! "$text" =~ hi\ massimo|hello\ massimo|massimo,|massimo\  ]]; then
      target="$ZOHO_FOLDER_REVIEW"; bucket="2- Review"
    fi
  fi

  # Rule: receipts/financials
  if [[ "$text" =~ receipt|invoice|payment|paid|statement|billing|refund|transaction|available\ balance ]]; then
    target="$ZOHO_FOLDER_RECEIPTS"; bucket="4- Receipts_Financials"
  fi

  # Track repeated senders (local heuristic)
  sender_key="$sender_lc"
  [[ -z "$sender_key" ]] && sender_key="unknown"
  prev_count=$(awk -F'\t' -v s="$sender_key" '$1==s {print $2}' "$SENDER_COUNT_FILE" | head -n1)
  [[ -z "$prev_count" ]] && prev_count=0
  new_count=$((prev_count + 1))
  awk -F'\t' -v s="$sender_key" '$1!=s' "$SENDER_COUNT_FILE" > "${SENDER_COUNT_FILE}.tmp" || true
  printf "%s\t%s\n" "$sender_key" "$new_count" >> "${SENDER_COUNT_FILE}.tmp"
  mv "${SENDER_COUNT_FILE}.tmp" "$SENDER_COUNT_FILE"

  # Rule: repeated unsolicited sender precedence -> Newsletters
  # If sender repeats and we have no explicit positive signal, bias hard to newsletters.
  # This intentionally overrides later "Re:" respond heuristics.
  if (( new_count >= 2 )); then
    target="$ZOHO_FOLDER_NEWS"; bucket="5- Newsletters"
    if [[ "$text" =~ unsubscribe|let\ me\ know\ if\ relevant|quick\ follow\ up|bumping\ this|just\ following\ up|cold\ outreach ]]; then
      target="$ZOHO_FOLDER_NEWS"; bucket="5- Newsletters"
    fi
  fi

  # Rule: newsletters/promotions
  if [[ "$text" =~ newsletter|weekly\ update|digest|substack|mailchimp|promotion|flash\ sale ]]; then
    target="$ZOHO_FOLDER_NEWS"; bucket="5- Newsletters"
  fi

  # Rule: urgent should be strict to avoid false positives
  if [[ "$text" =~ urgent|asap|immediate\ action|required\ today|deadline\ today|critical\ issue ]]; then
    target="$ZOHO_FOLDER_URGENT"; bucket="! - Massimo"
  fi

  # Rule: likely human thread needing response
  if [[ "$text" =~ ^re:|\bre:\b|\bfwd:\b|follow\ up|next\ steps|can\ you|could\ you|please\ confirm|\? ]]; then
    # only promote to respond if not clearly newsletter/promotional
    if [[ "$bucket" != "5- Newsletters" ]]; then
      target="$ZOHO_FOLDER_RESPOND"; bucket="1- To Respond"
    fi
  fi

  echo "$(timestamp) [$bucket] id=$id from=$from recipients=$recipient_count subject=$subject" | tee -a "$LOG_FILE"

  if [[ "$DRY_RUN" == "1" ]]; then
    echo "$id" >> "$SEEN_FILE"
    continue
  fi

  if [[ "$mark_read" == "1" ]]; then
    read_payload=$(jq -nc \
      --arg mode "markAsRead" \
      --arg mid "$id" \
      --arg folder "$ZOHO_FOLDER_INBOX" \
      '{mode:$mode,messageId:[$mid],folderId:$folder}')

    read_resp=$(curl -sS -X PUT "${MAIL_BASE}/api/accounts/${ZOHO_ACCOUNT_ID}/updatemessage" \
      -H "$AUTH" -H "Content-Type: application/json" \
      -d "$read_payload")

    echo "$(timestamp) mark-read response id=$id -> $read_resp" >> "$LOG_FILE"
  fi

  payload=$(jq -nc \
    --arg mode "moveMessage" \
    --arg mid "$id" \
    --arg fromFolder "$ZOHO_FOLDER_INBOX" \
    --arg toFolder "$target" \
    '{mode:$mode,messageId:[$mid],folderId:$fromFolder,destfolderId:$toFolder}')

  resp=$(curl -sS -X PUT "${MAIL_BASE}/api/accounts/${ZOHO_ACCOUNT_ID}/updatemessage" \
    -H "$AUTH" -H "Content-Type: application/json" \
    -d "$payload")

  echo "$(timestamp) move response id=$id -> $resp" >> "$LOG_FILE"

  if echo "$resp" | jq -e '.status.code==200' >/dev/null 2>&1; then
    echo "$id" >> "$SEEN_FILE"
  fi
done

echo "$(timestamp) done. DRY_RUN=$DRY_RUN LIMIT=$LIMIT" | tee -a "$LOG_FILE"
