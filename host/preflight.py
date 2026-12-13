"""Check the prerequisites on a fresh machine and name each missing one. Exit 0 when nothing is missing, 3 otherwise."""
import os
from pathlib import Path
import shutil
import sys

MIN_PYTHON = (3, 11)  # tomllib is in the standard library from 3.11
TOOLS = ("qcc", "ssh", "ssh-keygen")


def check(version, sdk_env_exists, have, config_error):
    problems = []
    if tuple(version[:2]) < MIN_PYTHON:
        problems.append("Python " + ".".join(map(str, version[:3])) + " is too old: ChaosLab needs "
                        + ".".join(map(str, MIN_PYTHON)) + " or newer")
    if config_error:
        problems.append(f"guest config: {config_error}")
    if not sdk_env_exists:
        problems.append("QNX SDK environment file not found (set sdk_env in targets/guest.toml)")
    problems += [f"not found on PATH: {tool}" + (" (source the SDK environment file first)" if tool == "qcc" else "")
                 for tool in TOOLS if not have(tool)]
    return problems


def exit_code(problems):
    return 3 if problems else 0


def main():
    config_error = sdk = None
    try:
        import guest_config
        sdk = guest_config.load(environ={k: v for k, v in os.environ.items() if k == "CHAOSLAB_GUEST_CONFIG"}).sdk_env
    except Exception as exc:  # reported, not hidden
        config_error = str(exc)
    problems = check(sys.version_info, bool(sdk) and Path(sdk).expanduser().is_file(), lambda t: shutil.which(t) is not None, config_error)
    for p in problems:
        print("preflight:", p, file=sys.stderr)
    if not problems:
        print("preflight: ok")
    return exit_code(problems)


if __name__ == "__main__":
    sys.exit(main())
