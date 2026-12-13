"""Guard QNX scratch space and archive trial files before reclaiming them."""
import hashlib
import io
import json
import re
import shlex
import subprocess
import tarfile
import os
from pathlib import PurePosixPath

import chaoslab


def check_space(output, minimum_kib=8192):
    for line in reversed(output.splitlines()):
        match = re.search(r"\s+\d+\s+\d+\s+(\d+)\s+\d+%\s+\S+\s*$", line)
        if match:
            free = int(match[1])
            if free >= minimum_kib:
                return free
            raise ValueError(f"Guest scratch space low: {free} KiB available, need {minimum_kib}")
    raise ValueError("Guest scratch space could not be measured")


def validate_trial_path(path):
    if not re.fullmatch(r"/tmp/chaoslab-(?:matrix|host)-[a-f0-9]{12}-[0-9]+", path):
        raise ValueError(f"Unrecognized guest trial path: {path}")
    return path


def orphan_pids(pidin_output, deployment_dir):
    """Processes whose program is a file directly inside this run's deployment folder, as (pid, program) pairs. The program
    is the first word after the pid, matched as an exact path; arguments and other folders never match."""
    if not re.fullmatch(r"/tmp/(?:supervised_(?:smoke|d7)|p7_supervised)_[a-z0-9_]{8}", deployment_dir):
        raise ValueError(f"Unrecognized deployment directory: {deployment_dir}")
    found = []
    for line in pidin_output.splitlines():
        match = re.match(r"^\s*(\d+)\s+(\S+)", line)
        if match and PurePosixPath(match[2]).parent == PurePosixPath(deployment_dir) and match[2].startswith(deployment_dir + "/"):
            found.append((int(match[1]), match[2]))
    return found


def archive_trials(paths, destination):
    names = {PurePosixPath(validate_trial_path(path)).name for path in paths}
    _archive(names, destination, {})


def deployment_path(output):
    if not re.fullmatch(r"(?:supervised_(?:smoke|d7)|p7_supervised)_[a-z0-9_]{8}", output.name):
        raise ValueError("Unrecognized deployment directory")
    return "/tmp/" + output.name


def archive_deployment(output):
    """Preserve all tool files and verify any recorded deployed binaries before removal."""
    name = PurePosixPath(deployment_path(output)).name
    manifest = output / "deployed.json"
    expected = {}
    if manifest.is_file():
        for binary, entry in json.loads(manifest.read_bytes()).items():
            expected[f"{name}/{binary}"] = entry["sha256"]
    for build in output.glob("*/build.json"):
        expected[f"{name}/{build.parent.name}"] = json.loads(build.read_bytes())["sha256"]
    _archive({name}, output / "deployment.tar", expected)


def _archive(names, destination, expected):
    if not names:
        raise ValueError("No trial directories to archive")
    cmd = "tar -cf - -C /tmp " + shlex.join(sorted(names))
    result = subprocess.run(chaoslab.SSH + [f"{chaoslab.QPATH}; {cmd}"],
                            capture_output=True, timeout=60)
    result.check_returncode()
    files, directories = set(), set()
    verified = set()
    with tarfile.open(fileobj=io.BytesIO(result.stdout), mode="r:") as archive:
        for member in archive:
            path = PurePosixPath(member.name)
            if path.is_absolute() or ".." in path.parts or not path.parts or path.parts[0] not in names:
                raise ValueError(f"Unexpected guest archive path {member.name}")
            if member.isdir() and len(path.parts) == 1:
                directories.add(path.name)
            elif member.isfile() and len(path.parts) == 2:
                payload = archive.extractfile(member).read()
                if len(payload) != member.size or path.as_posix() in files:
                    raise ValueError(f"Short or duplicate guest member {member.name}")
                files.add(path.as_posix())
                if path.as_posix() in expected:
                    if hashlib.sha256(payload).hexdigest() != expected[path.as_posix()]:
                        raise ValueError(f"Deployed binary changed: {member.name}")
                    verified.add(path.as_posix())
            else:
                raise ValueError(f"Unsupported guest archive entry {member.name}")
    if directories != names:
        raise ValueError("Guest archive omitted a requested directory")
    if verified != set(expected):
        raise ValueError("Guest archive omitted a deployed binary")
    with destination.open("xb") as stream:
        stream.write(result.stdout)
        stream.flush()
        os.fsync(stream.fileno())
    if hashlib.sha256(destination.read_bytes()).digest() != hashlib.sha256(result.stdout).digest():
        raise OSError("Guest archive read-back mismatch")
    steps = []
    if files:
        steps.append("rm -f " + shlex.join("/tmp/" + name for name in sorted(files)))
    steps.append("rmdir " + shlex.join("/tmp/" + name for name in sorted(names)))
    cleaned = chaoslab.remote(" && ".join(steps), capture=True, timeout=40)
    cleaned.check_returncode()
