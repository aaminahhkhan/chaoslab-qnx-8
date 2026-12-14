"""Strict loader for a ChaosLab rules file (schema 1): what to build, start, break and measure on the guest.

Nothing here knows any particular target. Every name, limit, role and step comes from the file.
Any problem raises RulesError naming the offending key; the caller turns that into exit code 3."""
import hashlib
import random
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = 1
FAULT_TYPES = ("signal",)  # cpu_hog, delay and mem_pressure are named in the plan but not built: rejected, not ignored
SIGNALS = {"SIGKILL", "SIGSTOP", "SIGTERM", "SIGINT", "SIGHUP", "SIGUSR1", "SIGUSR2"}
ADAPTER_KINDS = ("probe", "blackbox")
FORMATS = ("recorder_csv", "line")
RULE_KINDS = {"stop_within": ("recorder_csv", "line"), "no_false_stop": ("line",), "stop_not_before": ("line",),
              "late_tick_within": ("recorder_csv",), "latch_stop_within": ("recorder_csv",)}
OPS = ("start", "run", "check_pid_file", "fault", "wait", "sleep")
ROLES = ("planted_bug", "candidate")
LOAD_PRIORITY = (10, 49)  # section 5.5 default cap; higher needs extreme = true
IDENT = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,31}$")
SAFE_ARG = re.compile(r"^[A-Za-z0-9_./:=+-]*$")
SAFE_READY = re.compile(r"^[A-Za-z0-9_ ^.*:=\\()\[\]-]+\$?$")
PLACEHOLDER = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_.]*)\}")
BASE_VARS = {"bin", "build", "fault", "signal", "jitter_us", "planner_pid", "token", "shm", "deadline_ns"}
HELPERS = ("hog_ms", "load_marker", "chaoslab_inject", "chaoslab_watch")


class RulesError(ValueError):
    """The rules file is unusable; no run is started."""


def _check_keys(table, where, required, optional=()):
    if not isinstance(table, dict):
        raise RulesError(f"{where}: expected a table")
    for key in table:
        if key not in required and key not in optional:
            raise RulesError(f"{where}: unknown key '{key}'")
    for key in required:
        if key not in table:
            raise RulesError(f"{where}: missing key '{key}'")


def _ident(value, where, key="id"):
    if not isinstance(value, str) or not IDENT.match(value):
        raise RulesError(f"{where}: '{key}' must be a short identifier, got {value!r}")
    return value


def _str_list(value, where, key, pattern=None):
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise RulesError(f"{where}: '{key}' must be a list of strings")
    for v in value:
        if pattern is not None and not pattern.match(v):
            raise RulesError(f"{where}: '{key}' has an unsafe entry {v!r}")
    return value


def _positive(value, where, key):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
        raise RulesError(f"{where}: '{key}' must be a number greater than zero, got {value!r}")
    return value


def _unique(items, where, key):
    seen = set()
    for item in items:
        if item[key] in seen:
            raise RulesError(f"{where}: duplicate {key} '{item[key]}'")
        seen.add(item[key])


def _placeholders(text, where, key, allowed):
    for name in PLACEHOLDER.findall(text):
        if name not in allowed:
            raise RulesError(f"{where}: '{key}' uses an unknown or not yet defined placeholder '${{{name}}}'")


def _offending_key(raw, error):
    """tomllib reports a repeated key by position only; name the key so the message is useful."""
    match = re.search(r"at line (\d+)", str(error))
    if not match:
        return ""
    lines = raw.decode("utf-8", "replace").splitlines()
    number = int(match.group(1))
    key = lines[number - 1].split("=")[0].strip() if 0 < number <= len(lines) and "=" in lines[number - 1] else ""
    return f" (key '{key}')" if key else ""


class Target:
    """A validated rules file. Attributes are plain data; guest_script and the adapters read them."""

    def __init__(self, path, raw, data):
        self.path, self.raw, self.data = Path(path), raw, data
        self.sha256 = hashlib.sha256(raw).hexdigest()
        t = data["target"]
        self.name, self.planner, self.tier_profile = t["name"], t["planner"], t["tier_profile"]
        self.frozen_limits = t["frozen_limits"]
        self.stale_files, self.collect, self.report_logs = t["stale_files"], t["collect"], t["report_logs"]
        self.adapter = data["adapter"]
        self.adapter_level = 1 if self.adapter["kind"] == "probe" else 0
        self.artifacts, self.builds = data["artifact"], data["build"]
        self.steps, self.injector = data["step"], data["injector"]
        self.faults, self.loads, self.rules = data["fault"], data["load"], data["rules"]
        self.campaign = data["campaign"]
        self.roles = {b["name"]: b["role"] for b in self.builds}
        self.rule_ids = [r["id"] for r in self.rules]

    def detected_by(self, build):
        return next(b["detected_by"] for b in self.builds if b["name"] == build)

    def planted(self):
        return [b["name"] for b in self.builds if b["role"] == "planted_bug"]

    def candidates(self):
        return [b["name"] for b in self.builds if b["role"] == "candidate"]

    def rule(self, rule_id):
        return next(r for r in self.rules if r["id"] == rule_id)

    def rule_of_kind(self, kind):
        return [r for r in self.rules if r["kind"] == kind]

    @property
    def primary_rule(self):
        planted = self.planted()
        return self.detected_by(planted[0]) if planted else self.rules[0]["id"]

    def load_spec(self, load_id):
        return next(l for l in self.loads if l["id"] == load_id)

    def scenarios(self, count, seed):
        """Fixed grid first, then seeded random jitter: the same construction the bundled example always used."""
        pairs = [(f["id"], l["id"]) for f in self.faults for l in self.loads]
        grid = [(f, l, 0) for f, l in pairs]
        grid.extend((f, l, j) for j in self.campaign["jitter_grid_us"] for f, l in pairs)
        rng = random.Random(seed)
        while len(grid) < count:
            f, l = rng.choice(pairs)
            grid.append((f, l, rng.randrange(self.campaign["jitter_max_us"] + 1)))
        return grid[:count]

    def signal(self, fault_id):
        return next(f["signal"] for f in self.faults if f["id"] == fault_id)

    def executables(self):
        return [a["id"] for a in self.artifacts] + [b["name"] for b in self.builds]


def _resolve_source(value, rules_dir, where):
    if not isinstance(value, str) or not value or Path(value).is_absolute():
        raise RulesError(f"{where}: 'source' must be a relative path, got {value!r}")
    for base in (rules_dir, ROOT):
        candidate = (base / value).resolve()
        inside = any(candidate == b or b in candidate.parents for b in (rules_dir.resolve(), ROOT))
        if inside and candidate.is_file():
            return str(candidate)
    raise RulesError(f"{where}: 'source' {value!r} is not a file inside the rules directory or the repository")


def load(path, check_sources=True):
    """check_sources=False reloads the copy stored in a run directory, whose sources live elsewhere."""
    path = Path(path)
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise RulesError(f"cannot read rules file: {error}") from error
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise RulesError(f"rules file is not valid TOML: {error}{_offending_key(raw, error)}") from error
    _check_keys(data, "rules file", ("schema", "target", "adapter", "artifact", "build", "step", "injector", "fault",
                                     "load", "rules", "campaign"))
    if data["schema"] != SCHEMA or isinstance(data["schema"], bool):
        raise RulesError(f"rules file: 'schema' must be {SCHEMA}, got {data['schema']!r}")
    rules_dir = path.resolve().parent

    t = data["target"]
    _check_keys(t, "[target]", ("name", "planner", "tier_profile", "frozen_limits", "stale_files", "collect",
                                "report_logs"))
    _ident(t["name"], "[target]", "name")
    if not isinstance(t["frozen_limits"], bool) or not isinstance(t["tier_profile"], str):
        raise RulesError("[target]: 'frozen_limits' must be a boolean and 'tier_profile' a string")
    _str_list(t["stale_files"], "[target]", "stale_files", re.compile(r"^(/tmp|/dev/shmem)/(?!\.+$)[A-Za-z0-9_.-]+$"))
    _str_list(t["collect"], "[target]", "collect", re.compile(r"^/tmp/[A-Za-z0-9_.-]+:[A-Za-z0-9_.-]+$"))
    _str_list(t["report_logs"], "[target]", "report_logs", re.compile(r"^[A-Za-z0-9_.-]+$"))

    a = data["adapter"]
    _check_keys(a, "[adapter]", ("kind",), ("format", "file", "observable", "subject", "poll_us", "timeout_ms"))
    if a["kind"] not in ADAPTER_KINDS:
        raise RulesError(f"[adapter]: 'kind' must be one of {ADAPTER_KINDS}, got {a['kind']!r}")
    if a["kind"] == "probe":
        _check_keys(a, "[adapter]", ("kind", "format", "file"))
        if a["format"] not in FORMATS:
            raise RulesError(f"[adapter]: 'format' must be one of {FORMATS}, got {a['format']!r}")
        _str_list([a["file"]], "[adapter]", "file", re.compile(r"^[A-Za-z0-9_.-]+$"))
    else:
        _check_keys(a, "[adapter]", ("kind", "observable", "subject", "poll_us", "timeout_ms"))
        if a["observable"] not in ("process_exit", "file_change"):
            raise RulesError(f"[adapter]: 'observable' must be process_exit or file_change, got {a['observable']!r}")
        _positive(a["poll_us"], "[adapter]", "poll_us")
        _positive(a["timeout_ms"], "[adapter]", "timeout_ms")
        a["format"] = "line"
        a["file"] = "observe.log"
        if "observe.log" not in t["report_logs"]:
            t["report_logs"].append("observe.log")

    for name, key in (("artifact", "id"), ("build", "name"), ("fault", "id"), ("load", "id"), ("rules", "id")):
        if not isinstance(data[name], list) or not data[name]:
            raise RulesError(f"rules file: at least one [[{name}]] is required")
    for item in data["artifact"]:
        _check_keys(item, "[[artifact]]", ("id", "source"), ("flags",))
        _ident(item["id"], "[[artifact]]")
        item["source"] = (_resolve_source(item["source"], rules_dir, f"[[artifact]] {item['id']}")
                          if check_sources else item["source"])
        item["flags"] = _str_list(item.get("flags", []), "[[artifact]]", "flags", SAFE_ARG)
    for item in data["build"]:
        _check_keys(item, "[[build]]", ("name", "source", "role"), ("flags", "detected_by"))
        _ident(item["name"], "[[build]]", "name")
        item["source"] = (_resolve_source(item["source"], rules_dir, f"[[build]] {item['name']}")
                          if check_sources else item["source"])
        item["flags"] = _str_list(item.get("flags", []), "[[build]]", "flags", SAFE_ARG)
        if item["role"] not in ROLES:
            raise RulesError(f"[[build]] {item['name']}: 'role' must be one of {ROLES}, got {item['role']!r}")
        if (item["role"] == "planted_bug") != ("detected_by" in item):
            raise RulesError(f"[[build]] {item['name']}: 'detected_by' is required for planted_bug builds and only for them")
    _unique(data["artifact"], "[[artifact]]", "id")
    _unique(data["build"], "[[build]]", "name")
    names = [x["id"] for x in data["artifact"]] + [x["name"] for x in data["build"]]
    for dup in {n for n in names if names.count(n) > 1}:
        raise RulesError(f"[[artifact]]/[[build]]: duplicate program name '{dup}'")
    for clash in set(names) & set(HELPERS):
        raise RulesError(f"[[artifact]]/[[build]]: '{clash}' is a ChaosLab helper name")
    if not any(b["role"] == "candidate" for b in data["build"]):
        raise RulesError("[[build]]: at least one build with role 'candidate' is required")

    for item in data["fault"]:
        _check_keys(item, "[[fault]]", ("id", "type", "signal"))
        _ident(item["id"], "[[fault]]")
        if item["type"] not in FAULT_TYPES:
            raise RulesError(f"[[fault]] {item['id']}: 'type' must be one of {FAULT_TYPES}, got {item['type']!r}")
        if item["signal"] not in SIGNALS:
            raise RulesError(f"[[fault]] {item['id']}: 'signal' must be one of {sorted(SIGNALS)}")
    _unique(data["fault"], "[[fault]]", "id")
    for item in data["load"]:
        _check_keys(item, "[[load]]", ("id", "priority", "copies"), ("extreme",))
        _ident(item["id"], "[[load]]")
        if not isinstance(item["copies"], int) or isinstance(item["copies"], bool) or not 0 <= item["copies"] <= 4:
            raise RulesError(f"[[load]] {item['id']}: 'copies' must be an integer from 0 to 4")
        if item["copies"] == 0:
            if item["priority"] != 0:
                raise RulesError(f"[[load]] {item['id']}: 'priority' must be 0 when copies is 0")
        else:
            low, high = LOAD_PRIORITY
            top = 255 if item.get("extreme") is True else high
            if not isinstance(item["priority"], int) or isinstance(item["priority"], bool) or not low <= item["priority"] <= top:
                raise RulesError(f"[[load]] {item['id']}: 'priority' must be {low} to {high} unless extreme = true")
    _unique(data["load"], "[[load]]", "id")

    c = data["campaign"]
    _check_keys(c, "[campaign]", ("seed", "jitter_grid_us", "jitter_max_us"), ("trial_timeout_s", "trials_per_cell", "min_trials"))
    c.setdefault("trial_timeout_s", 22)
    c.setdefault("min_trials", 30)  # below this many trials per build a PASS is not claimed
    for key in ("seed", "jitter_max_us", "trial_timeout_s"):
        if isinstance(c[key], bool) or not isinstance(c[key], int) or c[key] < 0:
            raise RulesError(f"[campaign]: '{key}' must be a non-negative integer")
    if isinstance(c["min_trials"], bool) or not isinstance(c["min_trials"], int) or c["min_trials"] < 1:
        raise RulesError("[campaign]: 'min_trials' must be a positive integer")
    if not isinstance(c["jitter_grid_us"], list) or not all(isinstance(j, int) and 0 <= j <= c["jitter_max_us"]
                                                              for j in c["jitter_grid_us"]):
        raise RulesError("[campaign]: 'jitter_grid_us' must be a list of integers from 0 to jitter_max_us")

    format_ = a["format"]
    for item in data["rules"]:
        _check_keys(item, "[[rules]]", ("id", "kind", "verdict_on_missing"),
                    ("limit_ms", "faults", "when_loaded", "window_s", "spec_key", "headline", "expect_cause"))
        _ident(item["id"], "[[rules]]")
        if item["kind"] not in RULE_KINDS:
            raise RulesError(f"[[rules]] {item['id']}: 'kind' must be one of {sorted(RULE_KINDS)}, got {item['kind']!r}")
        if format_ not in RULE_KINDS[item["kind"]]:
            raise RulesError(f"[[rules]] {item['id']}: 'kind' {item['kind']} is not supported by adapter format {format_}")
        if item["verdict_on_missing"] not in ("INCONCLUSIVE", "FAIL"):
            raise RulesError(f"[[rules]] {item['id']}: 'verdict_on_missing' must be INCONCLUSIVE or FAIL, got "
                             f"{item['verdict_on_missing']!r}")
        if item["kind"] != "no_false_stop":
            _positive(item.get("limit_ms"), f"[[rules]] {item['id']}", "limit_ms")
        elif "limit_ms" in item:
            raise RulesError(f"[[rules]] {item['id']}: 'limit_ms' does not apply to no_false_stop")
        if "expect_cause" in item and (item["kind"] != "latch_stop_within" or isinstance(item["expect_cause"], bool)
                                       or not isinstance(item["expect_cause"], int)):
            raise RulesError(f"[[rules]] {item['id']}: 'expect_cause' is an integer allowed only on latch_stop_within rules")
        item.setdefault("headline", False)
        item.setdefault("when_loaded", False)
        if not isinstance(item["headline"], bool):
            raise RulesError(f"[[rules]] {item['id']}: 'headline' must be a boolean")
        if not isinstance(item["when_loaded"], bool):
            raise RulesError(f"[[rules]] {item['id']}: 'when_loaded' must be a boolean")
        item.setdefault("faults", [f["id"] for f in data["fault"]])
        if not set(_str_list(item["faults"], f"[[rules]] {item['id']}", "faults")) <= {f["id"] for f in data["fault"]}:
            raise RulesError(f"[[rules]] {item['id']}: 'faults' names a fault that is not declared")
    _unique(data["rules"], "[[rules]]", "id")
    covered = {fid for item in data["rules"] for fid in item["faults"]}
    for fault in data["fault"]:
        if fault["id"] not in covered:
            raise RulesError(f"[[fault]] {fault['id']}: no rule covers this fault, so it could never be judged")
    rule_ids = {r["id"] for r in data["rules"]}
    for item in data["build"]:
        if item["role"] == "planted_bug" and item["detected_by"] not in rule_ids:
            raise RulesError(f"[[build]] {item['name']}: 'detected_by' names a rule that is not declared")

    _validate_steps(data, names)

    if t["frozen_limits"]:
        import limits
        for item in data["rules"]:
            if "spec_key" not in item:
                raise RulesError(f"[[rules]] {item['id']}: 'spec_key' is required when frozen_limits is true")
            frozen = limits._SPEC["rules"].get(item["spec_key"])
            if frozen != item.get("limit_ms"):
                raise RulesError(f"[[rules]] {item['id']}: 'limit_ms' {item.get('limit_ms')!r} does not equal the "
                                 f"frozen spec value {frozen!r} for {item['spec_key']}")
    else:
        for item in data["rules"]:
            if "spec_key" in item:
                raise RulesError(f"[[rules]] {item['id']}: 'spec_key' requires frozen_limits = true")
    return Target(path, raw, data)


def _validate_steps(data, program_names):
    t = data["target"]
    steps = data["step"]
    if not isinstance(steps, list) or not steps:
        raise RulesError("rules file: at least one [[step]] is required")
    variables = set(BASE_VARS)
    started, executables = [], set(program_names) | set(HELPERS)
    faults = 0
    for number, step in enumerate(steps, 1):
        where = f"[[step]] #{number}"
        if not isinstance(step, dict) or step.get("op") not in OPS:
            raise RulesError(f"{where}: 'op' must be one of {OPS}, got {step.get('op') if isinstance(step, dict) else step!r}")
        op = step["op"]
        phase = step.get("phase", "main")
        if phase not in ("main", "cleanup"):
            raise RulesError(f"{where}: 'phase' must be main or cleanup")
        if phase == "cleanup" and op != "run":
            raise RulesError(f"{where}: only 'run' steps are allowed in the cleanup phase")
        if op == "start":
            _check_keys(step, where, ("op", "id", "exec", "args", "log"), ("ready", "capture", "stop_last", "phase"))
            _ident(step["id"], where)
            if step["id"] in started:
                raise RulesError(f"{where}: duplicate process id '{step['id']}'")
            _exec_and_args(step, where, executables, variables)
            if not re.match(r"^[A-Za-z0-9_.-]+$", step["log"]):
                raise RulesError(f"{where}: 'log' must be a plain file name")
            if "ready" in step:
                text = step["ready"] if isinstance(step["ready"], str) else ""
                ready = text.replace("${pid}", "")
                if not ready or not SAFE_READY.match(ready) or re.search(r"\$\{pid\}[A-Za-z0-9_]", text):
                    raise RulesError(f"{where}: 'ready' is not a plain grep pattern: {step['ready']!r}")
            if "capture" in step:
                _ident(step["capture"], where, "capture")
                if "ready" not in step or "\\(" not in step["ready"]:
                    raise RulesError(f"{where}: 'capture' needs a 'ready' pattern with a \\( \\) group")
                variables.add("cap." + step["capture"])
            started.append(step["id"])
            variables.add("pid." + step["id"])
        elif op == "run":
            _check_keys(step, where, ("op", "exec", "args"), ("log", "if_started", "phase"))
            _exec_and_args(step, where, executables, variables)
            if "if_started" in step and step["if_started"] not in started:
                raise RulesError(f"{where}: 'if_started' names a process that is not started earlier")
        elif op == "check_pid_file":
            _check_keys(step, where, ("op", "file", "process"))
            if step["process"] not in started or not re.match(r"^/tmp/[A-Za-z0-9_.-]+$", str(step["file"])):
                raise RulesError(f"{where}: 'process' must be started earlier and 'file' a /tmp path")
        elif op == "wait":
            _check_keys(step, where, ("op", "process"))
            if step["process"] not in started:
                raise RulesError(f"{where}: 'process' names a process that is not started earlier")
        elif op == "sleep":
            _check_keys(step, where, ("op", "seconds"))
            _positive(step["seconds"], where, "seconds")
        else:
            _check_keys(step, where, ("op",))
            faults += 1
    if faults != 1:
        raise RulesError("[[step]]: exactly one step with op = \"fault\" is required")
    if t["planner"] not in started:
        raise RulesError(f"[target]: 'planner' {t['planner']!r} is not a process started by a [[step]]; "
                         "only processes the rules file starts can be faulted")
    a = data["adapter"]
    if a["kind"] == "blackbox":
        if a["observable"] == "process_exit" and a["subject"] not in started:
            raise RulesError("[adapter]: 'subject' must name a process the file starts when observable is process_exit")
        if a["observable"] == "file_change" and not re.match(r"^/tmp/[A-Za-z0-9_.-]+$", str(a["subject"])):
            raise RulesError("[adapter]: 'subject' must be a /tmp file when observable is file_change")
        if not 1500 <= a["timeout_ms"] <= 15000 or not 100 <= a["poll_us"] <= 100000:
            raise RulesError("[adapter]: 'timeout_ms' must be 1500 to 15000 and 'poll_us' 100 to 100000")
    inj = data["injector"]
    _check_keys(inj, "[injector]", ("exec", "args", "args_loaded"), ("load_marker",))
    if inj.get("load_marker", "chaoslab_inject") not in executables:
        raise RulesError("[injector]: 'load_marker' is not a declared program or ChaosLab helper")
    if inj["exec"] not in executables:
        raise RulesError(f"[injector]: 'exec' {inj['exec']!r} is not a declared program or ChaosLab helper")
    variables.add("planner_pid")
    _args(inj["args"], "[injector]", "args", variables - {"deadline_ns"})
    _args(inj["args_loaded"], "[injector]", "args_loaded", variables)
    for entry in t["collect"]:
        if entry.split(":")[1] in data["target"]["report_logs"]:
            raise RulesError(f"[target]: 'collect' name {entry!r} clashes with a report log")


def _exec_and_args(step, where, executables, variables):
    if step["exec"] != "${build}" and step["exec"] not in executables:
        raise RulesError(f"{where}: 'exec' {step['exec']!r} is not a declared program (artifact, build or helper)")
    _args(step["args"], where, "args", variables - {"deadline_ns"})


def _args(args, where, key, allowed):
    _str_list(args, where, key)
    for arg in args:
        _placeholders(arg, where, key, allowed)
        if not SAFE_ARG.match(PLACEHOLDER.sub("", arg)):
            raise RulesError(f"{where}: '{key}' has an unsafe entry {arg!r}")


DEFAULT_TARGET = ROOT / "targets" / "navmotor.toml"


def for_run(run_dir):
    """The rules a run was made under: its own recorded copy, verified against the hash its rows carry.
    A run made before rules files existed has no copy; it is evaluated under the bundled example and says so."""
    copy = Path(run_dir) / "rules.toml"
    if copy.is_file():
        target = load(copy, check_sources=False)
        return target, "recorded"
    return load(DEFAULT_TARGET), "legacy"
