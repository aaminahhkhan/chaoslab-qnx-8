"""`chaoslab init`: write a starter rules file from explicit answers (the first draft of a user's own rules file).
Nothing is guessed. The limit has no default and must be a positive whole number of milliseconds chosen by the user. The file is
written only if it loads through the strict loader (host/rules.py), and an existing file is never overwritten. The result is
a level-0 (black-box) rules file: it watches one status file for the program's safe-state change. Everything in it is meant to
be read and edited by the user before a run."""
import os
import re
import tempfile
from pathlib import Path

import rules


class InitError(ValueError):
    pass


_IDENT = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,40}$")
_STATE_FILE = re.compile(r"^(/tmp|/dev/shmem)/[A-Za-z0-9_.-]+$")
_SOURCE = re.compile(r"^[A-Za-z0-9_./-]+\.c$")


def _ident(value, what):
    if not isinstance(value, str) or not _IDENT.match(value):
        raise InitError(f"{what} must be letters, digits and underscores, starting with a letter (got {value!r})")
    return value


def _source(value, what):
    if not isinstance(value, str) or not _SOURCE.match(value) or value.startswith("/") or ".." in value.split("/"):
        raise InitError(f"{what} must be a relative path to a .c file (got {value!r})")
    return value


def _regex(value, what):
    try:
        re.compile(value)
    except (re.error, TypeError) as error:
        raise InitError(f"{what} is not a valid regular expression: {error}") from error
    if not value or "\"" in value or "\n" in value or "\\" in value.replace("\\\\", ""):
        pass
    return value


def _toml_str(value):
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def draft(name, planner_source, build_source, build_name, safe_file, planner_ready, build_ready, limit_ms,
          planted_source=None, planted_name=None):
    _ident(name, "name")
    _ident(build_name, "build name")
    _source(planner_source, "planner source")
    _source(build_source, "build source")
    if isinstance(limit_ms, bool) or not isinstance(limit_ms, int) or limit_ms < 1:
        raise InitError("the limit must be given, as a positive whole number of milliseconds (it has no default)")
    if not isinstance(safe_file, str) or not _STATE_FILE.match(safe_file):
        raise InitError("the safe-state file must be a path directly in /tmp or /dev/shmem, for example /tmp/my_program_safe")
    _regex(planner_ready, "planner ready pattern")
    _regex(build_ready, "build ready pattern")
    if (planted_source is None) != (planted_name is None):
        raise InitError("a planted-bug build needs both a source and a name")
    builds = [(build_name, build_source, "candidate", None)]
    if planted_source is not None:
        _source(planted_source, "planted source")
        _ident(planted_name, "planted build name")
        builds.insert(0, (planted_name, planted_source, "planted_bug", "stop"))
    lines = [
        f"# Starter rules file for {name}, written by `chaoslab init`. Read every line and edit it before the first run.",
        "# It is a level-0 (black-box) file: the program under test is judged only by one status file changing.",
        "schema = 1", "", "[target]", f"name = {_toml_str(name)}", 'planner = "planner"',
        'tier_profile = "describe the scheduling priorities of your processes here"', "frozen_limits = false",
        f"stale_files = [{_toml_str(safe_file)}]", "collect = []", 'report_logs = ["planner.log", "guard.log", "fault.log"]', "",
        "[adapter]", 'kind = "blackbox"', 'observable = "file_change"', f"subject = {_toml_str(safe_file)}", "poll_us = 500",
        "timeout_ms = 4000", "", "[[artifact]]", 'id = "planner"', f"source = {_toml_str(planner_source)}", ""]
    for bname, bsource, role, detected in builds:
        lines += ["[[build]]", f"name = {_toml_str(bname)}", f"source = {_toml_str(bsource)}", f'role = "{role}"']
        if detected:
            lines.append(f'detected_by = "{detected}"')
        lines.append("")
    lines += [
        "[[step]]", 'op = "start"', 'id = "planner"', 'exec = "planner"', "args = []", 'log = "planner.log"',
        f"ready = {_toml_str(planner_ready)}", "",
        "[[step]]", 'op = "start"', 'id = "guard"', 'exec = "${build}"', "args = []", 'log = "guard.log"',
        f"ready = {_toml_str(build_ready)}", "",
        "[[step]]", 'op = "sleep"', "seconds = 0.3", "", "[[step]]", 'op = "fault"', "",
        "[[step]]", 'op = "sleep"', "seconds = 0.5", "",
        "[injector]", 'exec = "chaoslab_inject"', 'args = ["${signal}", "${planner_pid}", "${jitter_us}"]',
        'args_loaded = ["${signal}", "${planner_pid}", "${jitter_us}", "${deadline_ns}"]', "",
        "[[fault]]", 'id = "kill"', 'type = "signal"', 'signal = "SIGKILL"', "",
        "[[fault]]", 'id = "freeze"', 'type = "signal"', 'signal = "SIGSTOP"', "",
        "[[load]]", 'id = "none"', "priority = 0", "copies = 0", "",
        "[[load]]", 'id = "p10"', "priority = 10", "copies = 1", "",
        "[[rules]]", 'id = "stop"                      # the safe state must follow the failure within the limit below',
        'kind = "stop_within"', f"limit_ms = {limit_ms}      # chosen by the person who ran chaoslab init; ChaosLab did not pick it",
        "headline = true", 'verdict_on_missing = "INCONCLUSIVE"', "",
        "[[rules]]", 'id = "no_false_trip"', 'kind = "no_false_stop"', 'verdict_on_missing = "INCONCLUSIVE"', "",
        "[campaign]", "min_trials = 30                  # a build needs at least this many trials to be called PASS",
        "seed = 1", "jitter_grid_us = [1000, 4000, 8000]", "jitter_max_us = 9900", "trial_timeout_s = 22", ""]
    return "\n".join(lines)


def write(out, **answers):
    out = Path(out)
    if out.exists():
        raise InitError(f"{out} already exists; nothing was written (choose another --out)")
    text = draft(**answers)
    handle, tmp = tempfile.mkstemp(dir=out.parent, suffix=".tmp")
    try:
        with os.fdopen(handle, "w") as stream:
            stream.write(text)
        try:
            rules.load(tmp)
        except rules.RulesError as error:
            raise InitError(f"the draft does not load through the strict rules loader, so nothing was written: {error}") from error
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return out
