"""Small self-hosted uptime monitor."""

__version__ = "1.0.0"

from .checks import CheckResult, run_all, run_check  # noqa: E402
from .config import Config, Monitor, load_config, parse_config  # noqa: E402
from .store import Store  # noqa: E402

__all__ = ["CheckResult", "Config", "Monitor", "Store", "load_config", "parse_config", "run_all", "run_check"]
