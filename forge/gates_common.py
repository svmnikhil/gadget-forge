"""What every stage's gate shares. Imports nothing from the gate modules, so there is no import cycle."""


def _thresholds(gate_id):
    from .plan import gate_defs
    return gate_defs()[gate_id]["thresholds"]
