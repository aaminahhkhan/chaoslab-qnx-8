"""Read the project limits and fingerprint the exact specification bytes."""
import hashlib
from pathlib import Path
import tomllib

ROOT = Path(__file__).resolve().parents[1]
SPEC_PATH = ROOT / "spec" / "limits.toml"
_SPEC_BYTES = SPEC_PATH.read_bytes()
LIMITS_SHA256 = hashlib.sha256(_SPEC_BYTES).hexdigest()
_SPEC = tomllib.loads(_SPEC_BYTES.decode())
R1_MS = _SPEC["rules"]["r1_motor_stop_ms"]
R2_MS = _SPEC["rules"]["r2_watchdog_wake_ms"]
R2_NS = round(R2_MS * 1_000_000)
R3_MS = _SPEC["rules"]["r3_nav_recovery_ms"]
CALIBRATION = _SPEC["calibration"]
ALLOWANCE_MS = CALIBRATION["allowance_ms"]
QUIET_REFERENCE = ROOT / CALIBRATION["quiet_reference_path"]
