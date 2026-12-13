"""Guest settings (address, port, architecture, expected vCPUs) read from targets/guest.toml, never from code."""
import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import shlex
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PATH = ROOT / "targets" / "guest.toml"
QCC_VARIANTS = {"x86_64": "-Vgcc_ntox86_64", "aarch64": "-Vgcc_ntoaarch64le"}
ARCHES = tuple(QCC_VARIANTS)
KEYS = {"address": str, "port": int, "ssh_user": str, "arch": str, "expected_vcpus": int, "require_kvm": bool, "sdk_env": str}


class ConfigError(ValueError):
    pass


class GuestMismatch(ValueError):
    """The guest found is not the guest the config describes."""


@dataclass(frozen=True)
class GuestConfig:
    address: str
    port: int
    ssh_user: str
    arch: str
    expected_vcpus: int
    require_kvm: bool
    sdk_env: str

    @property
    def qcc_variant(self):
        return QCC_VARIANTS[self.arch]


def _port(value, where):
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ConfigError(f"{where}: port must be a number, got {value!r}") from None
    if not 1 <= number <= 65535:
        raise ConfigError(f"{where}: port {number} is outside 1-65535")
    return number


def load(path=None, environ=None):
    environ = os.environ if environ is None else environ
    path = Path(path or environ.get("CHAOSLAB_GUEST_CONFIG") or DEFAULT_PATH)
    try:
        data = tomllib.loads(path.read_text())
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"{path}: {exc}") from None
    unknown = sorted(set(data) - set(KEYS))
    missing = sorted(set(KEYS) - set(data))
    if unknown:
        raise ConfigError(f"{path}: unknown key(s) {', '.join(unknown)}")
    if missing:
        raise ConfigError(f"{path}: missing key(s) {', '.join(missing)}")
    for key, kind in KEYS.items():
        if type(data[key]) is not kind:
            raise ConfigError(f"{path}: {key} must be {kind.__name__}, got {data[key]!r}")
    if not data["address"].strip() or not data["ssh_user"].strip():
        raise ConfigError(f"{path}: address and ssh_user must not be empty")
    if data["arch"] not in ARCHES:
        raise ConfigError(f"{path}: arch must be one of {', '.join(ARCHES)}")
    if data["expected_vcpus"] < 1:
        raise ConfigError(f"{path}: expected_vcpus must be at least 1")
    port = _port(data["port"], str(path))
    if "QIP" in environ:
        data["address"] = environ["QIP"]
        if not data["address"].strip():
            raise ConfigError("QIP is empty")
    if "QPORT" in environ:
        port = _port(environ["QPORT"], "QPORT")
    return GuestConfig(**dict(data, port=port))


def check_environment(config, environment):
    """Compare the recorded environment with the config. Anything that cannot be confirmed is refused."""
    acc = environment.get("accelerator") or {}
    if config.require_kvm and acc.get("enabled") is not True:
        raise GuestMismatch("the config requires KVM, but the run did not confirm it is enabled")
    vcpus = acc.get("vcpus")
    if not isinstance(vcpus, int) and not config.require_kvm:
        vcpus = environment.get("guest_cpus")      # real hardware: the count the machine itself reported (None if unreadable)
    if not isinstance(vcpus, int):
        raise GuestMismatch(f"cannot confirm the vCPU count (config expects {config.expected_vcpus})")
    if vcpus != config.expected_vcpus:
        raise GuestMismatch(f"the guest reports vCPUs: found {vcpus}, but the config expects {config.expected_vcpus}")


def shell_exports(config):
    q = shlex.quote
    return "\n".join((
        f'export QIP="${{QIP:-{config.address}}}"', f'export QPORT="${{QPORT:-{config.port}}}"',
        f"export CHAOSLAB_GUEST_ARCH={q(config.arch)}", f"export CHAOSLAB_QCC_VARIANT={q(config.qcc_variant)}", f"export CHAOSLAB_SDK_ENV={q(config.sdk_env)}")) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shell", action="store_true", help="print export lines for a shell script")
    parser.add_argument("--get", choices=sorted(KEYS))
    args = parser.parse_args(argv)
    try:
        config = load(environ={k: v for k, v in os.environ.items() if k == "CHAOSLAB_GUEST_CONFIG"})
    except ConfigError as exc:
        print(f"guest config error: {exc}", file=sys.stderr)
        return 3
    if args.shell:
        sys.stdout.write(shell_exports(config))
    elif args.get:
        print(getattr(config, args.get))
    return 0


if __name__ == "__main__":
    sys.exit(main())
