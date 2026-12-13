"""Code freeze check (plan R12): after the tag `code-freeze`, only README.md, docs/, evidence/, LICENSE and .github/ may change.
`violations` takes the output of `git diff --name-status -M <tag>` lines, so renames are judged by their destination AND their source."""
import subprocess
import sys

ALLOWED_PREFIXES = ("docs/", "evidence/", ".github/")
ALLOWED_FILES = ("README.md", "LICENSE")


def allowed(path):
    return path in ALLOWED_FILES or path.startswith(ALLOWED_PREFIXES)


def violations(name_status_lines):
    bad = []
    for line in name_status_lines:
        if not line.strip():
            continue
        parts = line.split("\t")
        paths = parts[1:]          # a rename or copy has two paths; both must be allowed
        for path in paths:
            if not allowed(path):
                bad.append(path)
    return bad


def main(argv):
    tag = argv[1] if len(argv) > 1 else "code-freeze"
    probe = subprocess.run(["git", "rev-parse", "-q", "--verify", f"refs/tags/{tag}"], capture_output=True, text=True)
    if probe.returncode != 0:
        print(f"no tag {tag}: nothing is frozen yet")
        return 2
    diff = subprocess.run(["git", "diff", "--name-status", "-M", tag, "HEAD"], capture_output=True, text=True)
    if diff.returncode != 0:
        print("git diff failed:", diff.stderr.strip())
        return 3
    bad = violations(diff.stdout.splitlines())
    for path in bad:
        print("changed after the freeze:", path)
    print(f"{len(bad)} file(s) outside the allowed set since {tag}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
