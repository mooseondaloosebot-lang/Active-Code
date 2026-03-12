#!/usr/bin/env bash
set -euo pipefail

# Zoho Email Triage with AI Classification
# Usage: AI_MODE=regex|ai|compare ./zoho_move_ai.sh

ENV_FILE="/home/mooseondaloosebot/.openclaw/workspace/secrets/local.env"
LOG_FILE="/home/mooseondaloosebot/.openclaw/workspace/zoho-move.log"
SEEN_FILE="/home/mooseondaloosebot/.openclaw/workspace/zoho-seen-ids.txt"
SENDER_COUNT_FILE="/home/mooseondaloosebot/.openclaw/workspace/zoho-sender-counts.tsv"
CLASSIFY_SCRIPT="/home/mooseondaloosebot/.openclaw/workspace/zoho_classify.py"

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

# Mode: regex | ai | compare
AI_MODE="${AI_MODE:-compare}"  # default to compare mode for testing
DRY_RUN="${DRY_RUN:-1}"        # 1 = no move, 0 = move for real
LIMIT="${LIMIT:-12}"

# Folder name to ID mapping
declare -A FOLDER_MAP=(
    ["! - Massimo"]="$ZOHO_FOLDER_URGENT"
    ["1- To Respond"]="$ZOHO_FOLDER_RESPOND"
    ["2- Review"]="$ZOHO_FOLDER_REVIEW"
    ["4- Receipts_Financials"]="$ZOHO_FOLDER_RECEIPTS"
    ["5- Newsletters"]="$ZOHO_FOLDER_NEWS"
)

timestamp() { date '+%Y-%m-%d %H:%M:%S'; }
mkdir -p "$(dirname "$SEEN_FILE")"
touch "$SEEN_FILE" "$SENDER_COUNT_FILE"

# Regex-based classification (original logic)
classify_regex() {
    local text="$1"
    local sender="$2"
    local recipient_count="$3"
    local sender_lc="${sender,,}"
    
    # Track repeated senders
    local prev_count=$(awk -F'\t' -v s="$sender_lc" '$1==s {print $2}' "$SENDER_COUNT_FILE" | head -n1)
    [[ -z "$prev_count" ]] && prev_count=0
    local new_count=$((prev_count + 1))
    awk -F'\t' -v s="$sender_lc" '$1!=s' "$SENDER_COUNT_FILE" > "${SENDER_COUNT_FILE}.tmp" || true
    printf "%s\t%s\n" "$sender_lc" "$new_count" >> "${SENDER_COUNT_FILE}.tmp"
    mv "${SENDER_COUNT_FILE}.tmp" "$SENDER_COUNT_FILE"
    
    # Default
    local bucket="2- Review"
    local mark_read="0"
    
    # Auto-replies -> Review + mark as read
    if [[ "$text" =~ automatic\ reply|auto\ reply|out\ of\ office|autoreply|delivery\ status\ notification|mailer-daemon|undeliverable ]]; then
        bucket="2- Review"; mark_read="1"
    fi
    
    # Missing greeting + many recipients -> Review
    if (( recipient_count >= 3 )); then
        if [[ ! "$text" =~ hi\ massimo|hello\ massimo|massimo,|massimo\  ]]; then
            bucket="2- Review"
        fi
    fi
    
    # Receipts/financials
    if [[ "$text" =~ receipt|invoice|payment|paid|statement|billing|refund|transaction|available\ balance ]]; then
        bucket="4- Receipts_Financials"
    fi
    
    # Repeated unsolicited sender -> Newsletters
    if (( new_count >= 2 )); then
        bucket="5- Newsletters"
        if [[ "$text" =~ unsubscribe|let\ me\ know\ if\ relevant|quick\ follow\ up|bumping\ this|just\ following\ up|cold\ outreach ]]; then
            bucket="5- Newsletters"
        fi
    fi
    
    # Newsletters/promotions
    if [[ "$text" =~ newsletter|weekly\ update|digest|substack|mailchimp|promotion|flash\ sale ]]; then
        bucket="5- Newsletters"
    fi
    
    # Urgent
    if [[ "$text" =~ urgent|asap|immediate\ action|required\ today|deadline\ today|critical\ issue ]]; then
        bucket="! - Massimo"
    fi
    
    # Likely human thread needing response
    if [[ "$text" =~ ^re:|\bre:\b|\bfwd:\b|follow\ up|next\ steps|can\ you|could\ you|please\ confirm|\? ]]; then
        if [[ "$bucket" != "5- Newsletters" ]]; then
            bucket="1- To Respond"
        fi
    fi
    
    echo "{\"folder\":\"$bucket\",\"mark_read\":$mark_read}"
}

# AI-based classification
classify_ai() {
    local from="$1"
    local subject="$2"
    local snippet="$3"
    local to="$4"
    local cc="$5"
    
    python3 "$CLASSIFY_SCRIPT" \
        --from "$from" \
        --subject "$subject" \
        --snippet "$snippet" \
        --to "$to" \
        --cc "$cc" \
        --json 2>/dev/null || echo '{"folder":"2- Review","confidence":"low","reason":"AI classifier failed"}'
}

# Get folder ID from name
get_folder_id() {
    local name="$1"
    echo "${FOLDER_MAP[$name]:-$ZOHO_FOLDER_REVIEW}"
}

echo "$(timestamp) === START (mode=$AI_MODE, dry_run=$DRY_RUN, limit=$LIMIT) ===" | tee -a "$LOG_FILE"

# Get access token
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

# Fetch messages
echo "$(timestamp) fetching inbox messages (limit=${LIMIT})..." | tee -a "$LOG_FILE"
MSGS_JSON=$(curl -sS \
  "${MAIL_BASE}/api/accounts/${ZOHO_ACCOUNT_ID}/messages/view?folderId=${ZOHO_FOLDER_INBOX}&limit=${LIMIT}" \
  -H "$AUTH")

# Process each message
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
    
    text="${subject} ${from} ${snippet}"
    text_lc="${text,,}"
    
    # Count recipients
    recipients_csv="${to_raw},${cc_raw}"
    recipient_count=$(echo "$recipients_csv" | awk -F',' '{c=0; for(i=1;i<=NF;i++) if($i ~ /@/) c++; print c}')
    
    # Classification
    regex_result=$(classify_regex "$text_lc" "$from" "$recipient_count")
    regex_bucket=$(echo "$regex_result" | jq -r '.folder')
    regex_mark_read=$(echo "$regex_result" | jq -r '.mark_read')
    
    ai_bucket=""
    ai_confidence=""
    ai_reason=""
    
    if [[ "$AI_MODE" == "ai" || "$AI_MODE" == "compare" ]]; then
        ai_json=$(classify_ai "$from" "$subject" "$snippet" "$to_raw" "$cc_raw")
        ai_bucket=$(echo "$ai_json" | jq -r '.folder')
        ai_confidence=$(echo "$ai_json" | jq -r '.confidence')
        ai_reason=$(echo "$ai_json" | jq -r '.reason')
    fi
    
    # Determine final bucket based on mode
    if [[ "$AI_MODE" == "ai" ]]; then
        final_bucket="$ai_bucket"
        mark_read="0"
    elif [[ "$AI_MODE" == "compare" ]]; then
        final_bucket="$regex_bucket"  # Use regex for actual move, log AI prediction
        mark_read="$regex_mark_read"
    else
        final_bucket="$regex_bucket"
        mark_read="$regex_mark_read"
    fi
    
    target_folder=$(get_folder_id "$final_bucket")
    
    # Log with comparison info if in compare mode
    if [[ "$AI_MODE" == "compare" ]]; then
        match="SAME"
        [[ "$regex_bucket" != "$ai_bucket" ]] && match="DIFF"
        echo "$(timestamp) [$match] regex=$regex_bucket ai=$ai_bucket (conf=$ai_confidence) id=$id from=$from subject=$subject" | tee -a "$LOG_FILE"
        echo "$(timestamp)   AI reason: $ai_reason" >> "$LOG_FILE"
    else
        echo "$(timestamp) [$final_bucket] id=$id from=$from recipients=$recipient_count subject=$subject" | tee -a "$LOG_FILE"
    fi
    
    # Skip actual moves in dry-run or compare mode
    if [[ "$DRY_RUN" == "1" || "$AI_MODE" == "compare" ]]; then
        echo "$id" >> "$SEEN_FILE"
        continue
    fi
    
    # Mark as read if needed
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
    
    # Move message
    payload=$(jq -nc \
      --arg mode "moveMessage" \
      --arg mid "$id" \
      --arg fromFolder "$ZOHO_FOLDER_INBOX" \
      --arg toFolder "$target_folder" \
      '{mode:$mode,messageId:[$mid],folderId:$fromFolder,destfolderId:$toFolder}')
    
    resp=$(curl -sS -X PUT "${MAIL_BASE}/api/accounts/${ZOHO_ACCOUNT_ID}/updatemessage" \
      -H "$AUTH" -H "Content-Type: application/json" \
      -d "$payload")
    
    echo "$(timestamp) move response id=$id -> $resp" >> "$LOG_FILE"
    
    if echo "$resp" | jq -e '.status.code==200' >/dev/null 2>&1; then
        echo "$id" >> "$SEEN_FILE"
    fi
done

echo "$(timestamp) === DONE (mode=$AI_MODE, dry_run=$DRY_RUN) ===" | tee -a "$LOG_FILE"
