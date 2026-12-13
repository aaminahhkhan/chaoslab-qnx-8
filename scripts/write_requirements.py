#!/usr/bin/env python3
"""Write requirements.txt from the tools actually found on this machine (nothing is typed by hand)."""
from pathlib import Path
import platform
import shutil
import subprocess

lines = ["# No required third-party Python packages: the host code uses only the standard library.",
         f"# python {platform.python_version()} (3.11 or newer is required for tomllib)"]
for name, cmd in (("ssh", ["ssh", "-V"]), ("qemu-system-x86_64", ["qemu-system-x86_64", "--version"]), ("git", ["git", "--version"])):
    if shutil.which(cmd[0]):
        out = subprocess.run(cmd, capture_output=True, text=True)
        lines.append(f"# {name}: " + (out.stdout or out.stderr).splitlines()[0].strip())
try:
    import matplotlib
    lines.append(f"# optional: matplotlib {matplotlib.__version__} (PNG charts only; without it timeline.png and the matrix plots are skipped with a message)")
except ImportError:
    lines.append("# optional: matplotlib (not installed here; PNG charts are skipped with a message)")
lines.append("# QNX SDP 8.0 (qcc): see targets/guest.toml sdk_env; `qcc -V` lists the variants.")
Path(__file__).resolve().parents[1].joinpath("requirements.txt").write_text("\n".join(lines) + "\n")
