"""RouteReplay pure-protocol engine (MIT upstream vendored in upstream/)."""
from pathlib import Path
import sys

_HERE = Path(__file__).resolve().parent
_VENDOR = _HERE / "vendor"
if str(_VENDOR) not in sys.path:
    sys.path.insert(0, str(_VENDOR))

__all__ = []
