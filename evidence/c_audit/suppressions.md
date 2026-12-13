# Suppressions used by the C audit

Each suppression names the tool setting and the reason it is safe. A suppression in `scripts/c_audit.sh` or `.clang-tidy`
without an entry here fails `host/tests/test_c_audit_files.py`.

- `missingIncludeSystem` (cppcheck): the QNX system headers (`sys/neutrino.h`, `sys/dispatch.h`) are not on cppcheck's include path, so it cannot see them. The same files are compiled against the real headers with `-Wall -Wextra -Werror` by the first half of the script, so a missing or misused declaration is still caught there.
- `bugprone-easily-swappable-parameters` (clang-tidy): flags any function taking two adjacent parameters of the same type (for example `(uint64_t start, uint64_t end)`). That is a style warning with no defect behind it in this code base, and it would bury real findings.
