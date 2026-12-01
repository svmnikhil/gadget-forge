#!/bin/bash
# The waitlist, from your terminal. Needs GF_RELEASE_TOKEN (the same value as the GitHub secret).
#   bash scripts/waitlist.sh stats              how many, which boards, printers, where they came from
#   bash scripts/waitlist.sh csv > list.csv     everyone, for a spreadsheet
set -euo pipefail
SITE="${GF_SITE:-https://gadgetforge.app}"
[ -n "${GF_RELEASE_TOKEN:-}" ] || { echo "Set GF_RELEASE_TOKEN first: export GF_RELEASE_TOKEN=..." >&2; exit 1; }
auth=(-H "authorization: Bearer $GF_RELEASE_TOKEN")
case "${1:-stats}" in
  stats)  curl -fsS "${auth[@]}" "$SITE/api/waitlist/stats" | python3 -m json.tool ;;
  csv)    curl -fsS "${auth[@]}" "$SITE/api/waitlist.csv" ;;
  *) echo "usage: waitlist.sh stats | csv" >&2; exit 1 ;;
esac
