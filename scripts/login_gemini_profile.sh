#!/usr/bin/env bash
# One-time manual browser login helper for the Gemini Web App (zero API keys).
# Usage:
#   ./scripts/login_gemini_profile.sh         # opens https://gemini.google.com/app
#   ./scripts/login_gemini_profile.sh --cdp   # also exposes local CDP port 9223
set -euo pipefail

CDP_FLAG="${1:-}"
PROFILE_DIR="${VIDEO_AUTO_GEMINI_PROFILE_DIR:-$HOME/.video-factory/chrome-profiles/gemini-web}"
TARGET_URL="https://gemini.google.com/app"
CDP_PORT="${VIDEO_AUTO_GEMINI_CDP_PORT:-9223}"

CHROME_BIN="${VIDEO_AUTO_CHROME:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"
if [[ ! -x "$CHROME_BIN" ]]; then
  for alt in \
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser" \
    "/Applications/Chromium.app/Contents/MacOS/Chromium"; do
    if [[ -x "$alt" ]]; then
      CHROME_BIN="$alt"
      break
    fi
  done
fi

if [[ ! -x "$CHROME_BIN" ]]; then
  echo "Error: Desktop Chrome/Brave/Chromium not found. Set VIDEO_AUTO_CHROME=/path/to/Chrome" >&2
  exit 1
fi

mkdir -p "$PROFILE_DIR"

args=(
  "--user-data-dir=${PROFILE_DIR}"
  "--no-first-run"
)
if [[ "$CDP_FLAG" == "--cdp" ]]; then
  args+=("--remote-debugging-port=${CDP_PORT}")
fi

echo "============================================================"
echo "Gemini Web Profile : $PROFILE_DIR"
echo "Target URL         : $TARGET_URL"
if [[ "$CDP_FLAG" == "--cdp" ]]; then
  echo "CDP Port           : $CDP_PORT"
fi
echo "Sign in manually in Chrome, confirm Videos / Create videos is unlocked,"
echo "then close Chrome (Cmd+Q) so Playwright can reuse the saved session."
echo "============================================================"

exec "$CHROME_BIN" "${args[@]}" "$TARGET_URL"
