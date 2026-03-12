#!/usr/bin/env bash
set -euo pipefail

# Zoom audio -> text transcript using OpenAI Whisper
# Usage:
#   ./zoom_transcribe.sh /full/path/to/audio.m4a
# Output:
#   <audio_basename>.transcript.txt in the same directory as the audio file

if [[ $# -ne 1 ]]; then
  echo "Usage: $0 /full/path/to/audio.(m4a|mp4|wav|mp3)" >&2
  exit 1
fi

AUDIO_PATH="$1"
if [[ ! -f "$AUDIO_PATH" ]]; then
  echo "Error: file not found: $AUDIO_PATH" >&2
  exit 1
fi

# Load OPENAI_API_KEY from secrets/local.env
SECRETS="/home/mooseondaloosebot/.openclaw/workspace/secrets/local.env"
if [[ -f "$SECRETS" ]]; then
  # shellcheck source=/dev/null
  source "$SECRETS"
fi

if [[ -z "${OPENAI_API_KEY:-}" ]]; then
  echo "Error: OPENAI_API_KEY not set in $SECRETS" >&2
  exit 1
fi

BASENAME="$(basename "$AUDIO_PATH")"
DIRNAME="$(dirname "$AUDIO_PATH")"
OUT_PATH="${DIRNAME}/${BASENAME}.transcript.txt"

# Helper: transcribe one file and append to OUT_PATH
WHISPER_LANGUAGE=${WHISPER_LANGUAGE:-en}

transcribe_one() {
  local file="$1"
  echo "Transcribing chunk: $file" >&2
  curl -sS \
    -H "Authorization: Bearer $OPENAI_API_KEY" \
    -H "Content-Type: multipart/form-data" \
    -F "file=@${file}" \
    -F "model=whisper-1" \
    -F "response_format=text" \
    -F "language=${WHISPER_LANGUAGE}" \
    https://api.openai.com/v1/audio/transcriptions >> "$OUT_PATH"
  echo -e "\n" >> "$OUT_PATH"
}

# Clear any existing transcript file
: > "$OUT_PATH"

# Check if we need to split (approximate size threshold 25MB)
SIZE_BYTES=$(stat -c%s "$AUDIO_PATH" 2>/dev/null || stat -f%z "$AUDIO_PATH")
THRESHOLD=$((25 * 1024 * 1024))

if (( SIZE_BYTES <= THRESHOLD )); then
  echo "File size $SIZE_BYTES bytes <= 25MB, transcribing directly..." >&2
  transcribe_one "$AUDIO_PATH"
else
  echo "File size $SIZE_BYTES bytes > 25MB, splitting into chunks..." >&2

  # Require ffmpeg for splitting
  if ! command -v ffmpeg >/dev/null 2>&1; then
    echo "Error: ffmpeg is not installed. Install it (e.g., sudo apt install ffmpeg) and retry." >&2
    exit 1
  fi

  TMPDIR=$(mktemp -d)
  trap 'rm -rf "$TMPDIR"' EXIT

  # Split into 20-minute segments (1200 seconds), copy audio stream
  ffmpeg -hide_banner -loglevel error -i "$AUDIO_PATH" -f segment -segment_time 1200 -c copy "$TMPDIR/chunk_%03d.m4a"

  CHUNKS=("$TMPDIR"/chunk_*.m4a)
  if [[ ! -e "${CHUNKS[0]}" ]]; then
    echo "Error: no chunks created by ffmpeg" >&2
    exit 1
  fi

  for chunk in "${CHUNKS[@]}"; do
    transcribe_one "$chunk"
  done
fi

echo "Done. Transcript saved to: $OUT_PATH"