"""Self-contained native writing craft engine, optional tool probe, and safety vetting.

Standard-library only; packaged directly inside ncc_shared with zero external vault dependencies.
"""

from .engine import SERIAL_NINE_HARD_GATES, CraftEngine
from .vetting import probe_optional_dependencies, sanitize_for_role, vet_external_path

__all__ = [
    "CraftEngine",
    "SERIAL_NINE_HARD_GATES",
    "probe_optional_dependencies",
    "sanitize_for_role",
    "vet_external_path",
]
