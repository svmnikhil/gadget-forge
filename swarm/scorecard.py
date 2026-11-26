"""The scorecard: five numbers, measured by code from the queue and the check logs.

No agent writes, rounds or recalls one of these. Each row is stored with what it was counted from (item ids,
log paths), so a number can be traced. A row whose denominator is zero, or that cannot be measured yet, is
stored as not measured with the reason, never as zero.

The rows (roadmap step 12, chosen 2026-11-25):
  suite_pass      of the full check runs recorded on items, the share that passed (faults left out)   higher
  user_noticed    of landed items that say who would notice, the share a user would notice            higher
  landed_per_turn landed items for each turn that ended                                               higher
  undone          of items that ever landed, the share taken back out                                 lower
  seen_in_browser of landed viewer items, the share whose own test ran in a browser and passed        higher

The last row is "not measured" until a check can open a page in a browser (roadmap step 21).
"""
from . import queue

LANDED = ("applied", "observed", "done")
BROWSER = ("mac", "browser")          # acceptance environments that open a page in a real browser
ROWS = [("suite_pass", "Check runs that passed", "higher"),
        ("user_noticed", "Landed changes a user would notice", "higher"),
        ("landed_per_turn", "Changes landed per turn", "higher"),
        ("undone", "Landed changes taken back out", "lower"),
        ("seen_in_browser", "Viewer changes seen in a browser", "higher")]
NOISE = 0.02                          # a row has to move by more than this to count as better or worse


def _row(key, num, den, sources, why_not=None):
    label, better = next((l, b) for k, l, b in ROWS if k == key)
    measured = den > 0 and not why_not
    return {"key": key, "label": label, "better": better, "num": num, "den": den,
            "value": round(num / den, 4) if measured else None,
            "notMeasured": None if measured else (why_not or "nothing to count yet"), "sources": sources}


def measure(db, since=None, at=None):
    """The five rows, from everything recorded, or only from what happened at or after `since`."""
    when = {"$gte": since} if since else None
    items = list(db.work_items.find({"updatedAt": when} if when else {}))
    runs = [(i["_id"], a) for i in items for a in i.get("attempts", [])
            if a.get("logRef") and a.get("verdict") in ("pass", "fail") and (not since or (a.get("at") and queue._aware(a["at"]) >= since))]
    passed = [r for r in runs if r[1]["verdict"] == "pass"]
    landed = [i for i in items if i["status"] in LANDED]
    noted = [i for i in landed if i.get("notice")]
    users = [i for i in noted if i["notice"] == "user"]
    ever = [i for i in items if i.get("applyCommit")]
    undone = [i for i in ever if i.get("revertCommit")]
    turns = db.swarm_turns.count_documents({"endedAt": when or {"$ne": None}})
    viewer = [i for i in landed if i.get("element") == "viewer"]
    browser = [i for i in viewer if (i.get("acceptance") or {}).get("environment") in BROWSER
               and any(e.get("kind") == "passes_on_target" for e in i.get("evidence", []))]
    can_browse = any((i.get("acceptance") or {}).get("environment") in BROWSER for i in items)
    ids = lambda xs: [i["_id"] for i in xs][:200]
    rows = [
        _row("suite_pass", len(passed), len(runs), {"logs": [a["logRef"] for _, a in runs][:200], "items": sorted({i for i, _ in runs})[:200]}),
        _row("user_noticed", len(users), len(noted), {"items": ids(noted)}),
        _row("landed_per_turn", len(landed), turns, {"items": ids(landed), "turns": turns}),
        _row("undone", len(undone), len(ever), {"items": ids(ever)}),
        _row("seen_in_browser", len(browser), len(viewer), {"items": ids(viewer)},
             None if can_browse else "no check can open a page in a browser yet (roadmap step 21)"),
    ]
    return {"at": at or queue.now(), "since": since, "rows": rows}


def store(db, card, why):
    """Keep a reading. Returns it with its id."""
    doc = {**card, "why": why}
    db.swarm_scorecards.insert_one(doc)
    return doc


def compare(before, after):
    """Row by row: better, worse, same or not measured. Counts only: no judgement beyond the noise band."""
    out = []
    b = {r["key"]: r for r in (before or {}).get("rows", [])}
    for r in (after or {}).get("rows", []):
        old = b.get(r["key"])
        if r["value"] is None or not old or old["value"] is None:
            verdict = "not measured"
        else:
            delta = r["value"] - old["value"]
            verdict = "same" if abs(delta) <= NOISE else "better" if (delta > 0) == (r["better"] == "higher") else "worse"
        out.append({"key": r["key"], "label": r["label"], "before": old and old["value"], "after": r["value"],
                    "verdict": verdict, "why": r["notMeasured"]})
    return out


def recommend(rows):
    """Keep unless a row got worse. With nothing measured there is nothing to go on, and it says so."""
    worse = [r["label"] for r in rows if r["verdict"] == "worse"]
    measured = [r for r in rows if r["verdict"] != "not measured"]
    if worse:
        return {"keep": False, "because": "got worse: " + ", ".join(worse)}
    if not measured:
        return {"keep": True, "because": "nothing could be measured, so the numbers give no reason to undo"}
    better = [r["label"] for r in measured if r["verdict"] == "better"]
    return {"keep": True, "because": ("got better: " + ", ".join(better)) if better else "nothing got worse"}


def plain(value, key):
    if value is None:
        return "not measured"
    return f"{value:.2f}" if key == "landed_per_turn" else f"{round(value * 100)}%"
