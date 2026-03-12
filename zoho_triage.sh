#!/usr/bin/env bash
set -euo pipefail

ENV_FILE="/home/mooseondaloosebot/.openclaw/workspace/secrets/local.env"
OUT_DIR="/home/mooseondaloosebot/.openclaw/workspace/zoho-drafts"

source "$ENV_FILE"

: "${ZOHO_CLIENT_ID:?missing}"
: "${ZOHO_CLIENT_SECRET:?missing}"
: "${ZOHO_REFRESH_TOKEN:?missing}"

ZOHO_REGION="${ZOHO_REGION:-com}"
ACCOUNTS_BASE="https://mail.zoho.${ZOHO_REGION}"
TOKEN_BASE="https://accounts.zoho.${ZOHO_REGION}"

mkdir -p "$OUT_DIR"

echo "Refreshing access token..."
TOKEN_JSON=$(curl -sS -X POST "${TOKEN_BASE}/oauth/v2/token" \
  -d "refresh_token=${ZOHO_REFRESH_TOKEN}" \
  -d "client_id=${ZOHO_CLIENT_ID}" \
  -d "client_secret=${ZOHO_CLIENT_SECRET}" \
  -d "grant_type=refresh_token")

ZOHO_ACCESS_TOKEN=$(echo "$TOKEN_JSON" | jq -r '.access_token')
if [[ -z "$ZOHO_ACCESS_TOKEN" || "$ZOHO_ACCESS_TOKEN" == "null" ]]; then
  echo "Failed to refresh token:"
  echo "$TOKEN_JSON"
  exit 1
fi

AUTH_HEADER="Authorization: Zoho-oauthtoken ${ZOHO_ACCESS_TOKEN}"

echo "Getting accounts..."
ACCOUNTS_JSON=$(curl -sS "${ACCOUNTS_BASE}/api/accounts" -H "$AUTH_HEADER")
ACCOUNT_ID=$(echo "$ACCOUNTS_JSON" | jq -r '.. | .accountId? // empty' | head -n1)

if [[ -z "$ACCOUNT_ID" ]]; then
  echo "Could not find accountId. Raw response:"
  echo "$ACCOUNTS_JSON" | head -c 1000
  exit 1
fi

echo "Using accountId: $ACCOUNT_ID"

echo "Getting folders..."
FOLDERS_JSON=$(curl -sS "${ACCOUNTS_BASE}/api/accounts/${ACCOUNT_ID}/folders" -H "$AUTH_HEADER")
INBOX_ID=$(echo "$FOLDERS_JSON" | jq -r '
  .. | objects
  | select((.folderName? // .name? // "") | ascii_downcase | test("inbox"))
  | (.folderId? // .id? // empty)
' | head -n1)

if [[ -z "$INBOX_ID" ]]; then
  echo "Could not find Inbox folderId. Raw response:"
  echo "$FOLDERS_JSON" | head -c 1200
  exit 1
fi

echo "Inbox folderId: $INBOX_ID"

echo "Fetching recent inbox messages..."
MSGS_JSON=$(curl -sS \
  "${ACCOUNTS_BASE}/api/accounts/${ACCOUNT_ID}/messages/view?folderId=${INBOX_ID}&limit=15" \
  -H "$AUTH_HEADER")

# Pull common fields defensively
echo "$MSGS_JSON" | jq -c '
  .. | objects
  | select(.messageId? or .mailId? or .subject?)
  | {
      id: (.messageId // .mailId // ""),
      subject: (.subject // "(no subject)"),
      from: (.fromAddress // .sender // .from // "unknown")
    }
' | head -n 15 | while IFS= read -r row; do
  id=$(echo "$row" | jq -r '.id')
  subj=$(echo "$row" | jq -r '.subject')
  from=$(echo "$row" | jq -r '.from')

  subj_lc=$(echo "$subj" | tr '[:upper:]' '[:lower:]')
  from_lc=$(echo "$from" | tr '[:upper:]' '[:lower:]')

  category="Low-Signal"
  if [[ "$from_lc" =~ client|customer|partner ]] || [[ "$subj_lc" =~ urgent|asap|meeting|integration|proposal ]]; then
    category="High-Value"
  elif [[ "$subj_lc" =~ \? ]] || [[ "$subj_lc" =~ follow[[:space:]-]?up|next[[:space:]]steps|availability ]]; then
    category="Needs-Reply"
  fi

  echo "[$category] $from :: $subj"

  if [[ "$category" == "Needs-Reply" || "$category" == "High-Value" ]]; then
    safe_id="${id:-noid}"
    draft_file="${OUT_DIR}/${safe_id}.txt"
    cat > "$draft_file" <<DRAFT
To: $from
Subject: Re: $subj

Hi,

Thanks for your email — noted.

I'm reviewing this and will follow up with next steps shortly.

Best,
Massimo
DRAFT
    echo "  -> Draft file created: $draft_file"
  fi
done

echo "Done. Review drafts in: $OUT_DIR"
