"""What every stage's gate shares. Imports nothing from the gate modules, so there is no import cycle."""


def _thresholds(gate_id):
    from .plan import gate_defs
    return gate_defs()[gate_id]["thresholds"]


def settle(gate_id, checks):
    """The checks that fail this gate. A check named in the gate's `on_trial` list (method/gates.yaml) is new: it runs
    and is shown, marked advisory, but does not fail the gate until designs that already landed pass it and it is
    taken off the list. That is how a rule moves from a prompt into code without breaking what already works."""
    trial = set(_gate(gate_id).get("on_trial") or [])
    for c in checks:
        if c["id"] in trial:
            c["advisory"] = True
    return [c for c in checks if not c["ok"] and not c.get("advisory")]


def advice(checks):
    """What the checks on trial found, said to the designer with a passing result: fix it now, it will block soon."""
    bad = [c for c in checks if not c["ok"] and c.get("advisory")]
    return (" Advisory (a new check on trial; it will block once proven, so fix it now): "
            + "; ".join(f"{c['title']}: {c['detail']}" for c in bad)) if bad else ""


def _gate(gate_id):
    from .plan import gate_defs
    return gate_defs()[gate_id]
