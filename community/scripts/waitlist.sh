#!/bin/bash
# The waitlist, from your terminal. Needs GF_RELEASE_TOKEN (the same value as the GitHub secret).
#   bash scripts/waitlist.sh stats              how many, which boards, printers, where they came from
#   bash scripts/waitlist.sh csv > list.csv     everyone, for a spreadsheet
#   bash scripts/waitlist.sh invite EMAIL       an invite link for EMAIL (send it to them yourself)
#   bash scripts/waitlist.sh invite             an invite link not tied to anyone
set -euo pipefail
SITE="${GF_SITE:-https://gadgetforge.app}"
[ -n "${GF_RELEASE_TOKEN:-}" ] || { echo "Set GF_RELEASE_TOKEN first: export GF_RELEASE_TOKEN=..." >&2; exit 1; }
auth=(-H "authorization: Bearer $GF_RELEASE_TOKEN")
case "${1:-stats}" in
  stats)  curl -fsS "${auth[@]}" "$SITE/api/waitlist/stats" | python3 -m json.tool ;;
  csv)    curl -fsS "${auth[@]}" "$SITE/api/waitlist.csv" ;;
  invite) body='{}'; [ -n "${2:-}" ] && body="$(python3 -c 'import json,sys; print(json.dumps({"email": sys.argv[1]}))' "$2")"
          curl -fsS "${auth[@]}" -H "content-type: application/json" -X POST -d "$body" "$SITE/api/waitlist/invite" \
            | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["link"]); print("Works for", d["expiresInDays"], "days.", file=sys.stderr)' ;;
  *) echo "usage: waitlist.sh stats | csv | invite [EMAIL]" >&2; exit 1 ;;
esac
