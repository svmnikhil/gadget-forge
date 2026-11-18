"""Download every catalogue part's datasheet to catalogue/datasheets/ (gitignored).

Runs on the user's machine, where the network is open; the sandbox that writes the
catalogue cannot download PDFs. Each part records its source of truth in
`datasheet.url` and the extracted numbers in `datasheet.key_constraints`; this
script fetches the originals so the user can verify the extraction.

    python scripts/fetch_datasheets.py
"""
import json
import pathlib
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "catalogue" / "datasheets"


def entries():
    for p in json.loads((ROOT / "catalogue" / "bench.json").read_text()):
        yield p["partId"], p.get("datasheet") or {}
    for f in (ROOT / "catalogue" / "boards").glob("*.json"):
        b = json.loads(f.read_text())
        yield f.stem, b.get("datasheet") or {}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    ok = missing = failed = 0
    for pid, ds in entries():
        url = ds.get("url")
        if not url:
            missing += 1
            print(f"  - {pid}: no datasheet url recorded")
            continue
        dest = ROOT / ds.get("file", f"catalogue/datasheets/{pid}.pdf")
        if dest.exists() and dest.stat().st_size > 1000:
            ok += 1
            continue
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (GadgetForge datasheet fetch)"})
            data = urllib.request.urlopen(req, timeout=30).read()
            dest.write_bytes(data)
            print(f"  + {pid}: {len(data) // 1024} kB <- {url}")
            ok += 1
        except Exception as e:  # noqa: BLE001 - report and continue
            failed += 1
            print(f"  ! {pid}: {e} ({url})")
    print(f"\n{ok} fetched or present, {missing} without a url, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
