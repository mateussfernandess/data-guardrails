"""data-guardrails: checks de fan-out em joins e de freshness/volume de tabelas."""
from .checks_join import check_join
from .checks_load import check_freshness, check_volume, evaluate_volume, parse_duration
from .result import CheckResult, Status
from .runner import load_config, run_suite

__all__ = [
    "check_join", "check_freshness", "check_volume", "evaluate_volume", "parse_duration",
    "CheckResult", "Status", "load_config", "run_suite",
]
__version__ = "0.1.0"
