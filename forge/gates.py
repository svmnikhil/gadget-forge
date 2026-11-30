"""Gates are code. The model never grades itself. Each returns (passed, output, input_paths).

One module per stage holds the checks; this file only re-exports them so callers keep one place to look."""
from .gates_common import _thresholds  # noqa: F401
from .gates_electrical import gate_electrical, gate_electrical_bench  # noqa: F401
from .gates_firmware import gate_firmware_bench  # noqa: F401
from .gates_body import gate_body  # noqa: F401
from .gates_acceptance import gate_acceptance  # noqa: F401
from .gates_goal_spec import gate_goal_spec  # noqa: F401
from .gates_mechanical import gate_mechanical, gate_mechanical_bench  # noqa: F401
from .gates_physics import gate_physics  # noqa: F401
