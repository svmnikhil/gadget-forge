"""The acceptance review: Steve's, at the end, as someone who did not design the gadget.

The reviewer is a model, so code holds the review to its own form and decides the outcome from it. The review must
account for every requirement, constraint and interface of the goal spec, quoting each exactly and naming the file
of the design it judged it by. It passes only when the reviewer accepts, nothing is marked not met, and no finding
blocks. Anything else sends the design back to the gate that owns the fault.
"""
import json
from pathlib import Path

OWNERS = ("goal_spec", "physics_calcs", "electrical_bench", "firmware_bench", "body_bench")
MET = ("yes", "no", "cannot_tell")


def must_account_for(spec):
    """Every line of the spec the review has to judge, as the exact text to quote."""
    out = [r["text"] for r in spec.get("functional", []) + spec.get("constraints", []) if r.get("text")]
    out += [i["need"] for i in spec.get("interfaces", []) if i.get("need")]
    return out


def gate_acceptance(design_dir):
    d = Path(design_dir)
    f, specf = d / "phase-7" / "acceptance.json", d / "phase-1" / "goalspec.json"
    files = [f, specf]
    if not f.exists() or not specf.exists():
        return False, "missing acceptance.json or the goal spec", files
    rev, spec = json.loads(f.read_text()), json.loads(specf.read_text())
    form = []
    judged = {c.get("requirement"): c for c in rev.get("checked", [])}
    for text in must_account_for(spec):
        if text not in judged:
            form.append(f"not judged: \"{text[:90]}\" (quote it exactly)")
    for c in rev.get("checked", []):
        if c.get("met") not in MET:
            form.append(f"'met' is one of {', '.join(MET)}")
        ev = str(c.get("evidence") or "").split("#")[0].strip()
        if not ev or not (d / ev).is_file():
            form.append(f"evidence '{ev}' is not a file of this design (give a path such as phase-5/design.json)")
    for x in rev.get("findings", []):
        if x.get("owner") not in OWNERS:
            form.append(f"a finding's owner is one of {', '.join(OWNERS)}")
        if x.get("blocking") and len(str(x.get("measured") or "")) < 8:
            form.append("a blocking finding states what was measured or read, and where")
    if form:
        return False, "the review is not complete: " + "; ".join(dict.fromkeys(form))[:800], files
    not_met = [c["requirement"] for c in rev["checked"] if c["met"] == "no"]
    blocking = [x for x in rev.get("findings", []) if x.get("blocking")]
    if not_met and not blocking:
        return False, "the review is not complete: a requirement is marked not met, but no blocking finding says which gate must fix it", files
    if blocking:
        lines = [f"{x['owner']}: {x['what']} ({x['measured']})" for x in blocking]
        return False, ("sent back: " + "; ".join(lines))[:900], files
    if rev.get("verdict") != "accept":
        return False, "the review is not complete: nothing blocks and nothing is unmet, so the verdict is accept, or a blocking finding is missing", files
    unsure = [c["requirement"][:60] for c in rev["checked"] if c["met"] == "cannot_tell"]
    notes = [x["what"] for x in rev.get("findings", [])]
    return True, (f"accepted: {len(rev['checked'])} requirements judged against the design"
                  + (f". Could not tell: {'; '.join(unsure)}" if unsure else "")
                  + (f". Noted, not blocking: {'; '.join(notes)}" if notes else ""))[:900], files


def sent_back(design_dir):
    """{gate id: [findings]} of the last review's blocking findings, or {} when it did not send anything back."""
    f = Path(design_dir) / "phase-7" / "acceptance.json"
    if not f.exists():
        return {}
    out = {}
    for x in json.loads(f.read_text()).get("findings", []):
        if x.get("blocking") and x.get("owner") in OWNERS:
            out.setdefault(x["owner"], []).append({"what": x["what"], "measured": x.get("measured")})
    return out
