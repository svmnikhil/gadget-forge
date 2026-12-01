#!/bin/bash
# Sets up and deploys the community site on Cloudflare, from nothing or on top of what is there. The release
# workflow runs it on every push to main, so nobody has to sign in to wrangler on their own computer.
#
# Needs: CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID, GF_RELEASE_TOKEN.
# Uses when set: GF_GITHUB_CLIENT_ID and GF_GITHUB_CLIENT_SECRET (GitHub sign-in), GF_SESSION_SECRET.
# Prints the site's address last, on a line "site=<url>".
set -euo pipefail
cd "$(dirname "$0")/.."
DB=gadgetforge-community
BUCKET=gadgetforge-media
DOMAIN="${GF_DOMAIN:-gadgetforge.app}"
w() { npx --no-install wrangler "$@"; }
say() { echo "[setup] $*" >&2; }

# 1. The database: find it by name, or make it, and put its id in the config for this run.
id="$(w d1 list --json | jq -r --arg n "$DB" '.[] | select(.name == $n) | .uuid' | head -n1)"
if [ -z "$id" ]; then
  say "Creating the database $DB"
  w d1 create "$DB" >&2
  id="$(w d1 list --json | jq -r --arg n "$DB" '.[] | select(.name == $n) | .uuid' | head -n1)"
fi
[ -n "$id" ] || { say "Could not find or create the database $DB."; exit 1; }
sed -i "s/SET-BY-CLOUDFLARE-SETUP/$id/" wrangler.jsonc

# 2. The storage for photos, videos, designs and releases.
if out="$(w r2 bucket create "$BUCKET" 2>&1)"; then
  say "Created the storage bucket $BUCKET"
elif grep -qi "already exists\|already own" <<<"$out"; then
  :
else
  echo "$out" >&2; say "Could not create the storage bucket $BUCKET."; exit 1
fi

# 3. The address: only once the domain is active in this account, or the deploy would fail.
zone="$(curl -fsS -H "Authorization: Bearer $CLOUDFLARE_API_TOKEN" \
  "https://api.cloudflare.com/client/v4/zones?name=$DOMAIN&account.id=$CLOUDFLARE_ACCOUNT_ID" 2>/dev/null \
  | jq -r '.result[0].status // empty' 2>/dev/null || true)"
if [ "$zone" = "active" ]; then
  sed -i 's#^  // "routes": \[#  "routes": [#' wrangler.jsonc
  site="https://$DOMAIN"
else
  say "$DOMAIN is ${zone:-not visible} in this Cloudflare account, so the site stays on its workers.dev address for now."
  site=""
fi

# 4. Database changes, then the site itself.
w d1 migrations apply DB --remote >&2
deployed="$(w deploy 2>&1 | tee /dev/stderr)"
[ -n "$site" ] || site="$(grep -oE 'https://[a-z0-9.-]+\.workers\.dev' <<<"$deployed" | head -n1)"

# 5. The site's secrets, from the repository's secrets.
session="${GF_SESSION_SECRET:-}"
[ -n "$session" ] || session="$(printf 'gadgetforge-session:%s' "$GF_RELEASE_TOKEN" | sha256sum | cut -d' ' -f1)"
jq -n --arg r "$GF_RELEASE_TOKEN" --arg s "$session" --arg ci "${GF_GITHUB_CLIENT_ID:-}" --arg cs "${GF_GITHUB_CLIENT_SECRET:-}" \
  '{RELEASE_TOKEN: $r, SESSION_SECRET: $s} + (if $ci != "" and $cs != "" then {GITHUB_CLIENT_ID: $ci, GITHUB_CLIENT_SECRET: $cs} else {} end)' \
  > /tmp/site-secrets.json
w secret bulk /tmp/site-secrets.json >&2
rm -f /tmp/site-secrets.json
[ -n "${GF_GITHUB_CLIENT_ID:-}" ] || say "GitHub sign-in is off: add GF_GITHUB_CLIENT_ID and GF_GITHUB_CLIENT_SECRET to the repository's secrets."

echo "site=$site"
