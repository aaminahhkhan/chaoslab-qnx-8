"""C-2 and C-8 of the C audit (evidence/c_audit/review.md): no QNX receive-id is held in an `int` (rcvid_t is 64-bit in QNX 8.0),
and no TimerTimeout call has its result ignored. Exact scans over every target C file, comments and string literals removed first."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def c_sources():
    return sorted(p for pat in ("target/*.c", "target/tests/*.c") for p in ROOT.glob(pat))


def code_only(text):
    text = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    return re.sub(r'"(?:\\.|[^"\\])*"', '""', text)


def narrowed_rcvids(text):
    """Lines declaring a variable or parameter named rcvid (or rcvid-like: rcvid_*) with a type other than rcvid_t."""
    found = []
    for number, line in enumerate(code_only(text).splitlines(), 1):
        for m in re.finditer(r"\b((?:const\s+)?(?:unsigned\s+)?(?:int|long|short|uint32_t|int32_t))\s+(rcvid\w*)\b", line):
            found.append((number, m.group(1), m.group(2)))
    return found


def ignored_timer_timeouts(text):
    """A TimerTimeout call that is a bare statement: its return value is thrown away."""
    found = []
    code = code_only(text)
    for m in re.finditer(r"(?m)^[ \t]*TimerTimeout\s*\(", code):
        found.append(code[:m.start()].count("\n") + 1)
    return found


class CSafetyFixTests(unittest.TestCase):
    def test_c8_no_receive_id_is_stored_in_an_int(self):
        bad = {str(p.relative_to(ROOT)): narrowed_rcvids(p.read_text()) for p in c_sources()}
        bad = {k: v for k, v in bad.items() if v}
        self.assertEqual(bad, {}, "rcvid must be rcvid_t (64-bit in QNX 8.0)")

    def test_c2_no_timer_timeout_result_is_ignored(self):
        bad = {str(p.relative_to(ROOT)): ignored_timer_timeouts(p.read_text()) for p in c_sources()}
        bad = {k: v for k, v in bad.items() if v}
        self.assertEqual(bad, {}, "check the TimerTimeout return value before MsgReceive")

    # The scanners themselves must be able to fail (negative controls) and must not trip on comments, strings or checked calls.
    def test_scanner_catches_int_rcvid_and_ignores_comments_and_strings(self):
        self.assertTrue(narrowed_rcvids("int rcvid = MsgReceive(c, &m, 1, NULL);"))
        self.assertTrue(narrowed_rcvids("static void f(int rcvid, uint64_t now);"))
        self.assertTrue(narrowed_rcvids("const int rcvid = MsgReceive(c, &m, 1, NULL);"))
        self.assertFalse(narrowed_rcvids("rcvid_t rcvid = MsgReceive(c, &m, 1, NULL);"))
        self.assertFalse(narrowed_rcvids('/* int rcvid is wrong */ // int rcvid\nputs("int rcvid");'))

    def test_scanner_catches_a_bare_timer_timeout_and_accepts_checked_ones(self):
        self.assertEqual(ignored_timer_timeouts("a;\n    TimerTimeout(CLOCK_MONOTONIC, 0, NULL, &w, NULL);\n"), [2])
        self.assertEqual(ignored_timer_timeouts("TimerTimeout(\n  CLOCK_MONOTONIC,\n  0, NULL, &w, NULL\n);"), [1])
        self.assertEqual(ignored_timer_timeouts("if (TimerTimeout(CLOCK_MONOTONIC, 0, NULL, &w, NULL) == -1) return 1;"), [])
        self.assertEqual(ignored_timer_timeouts("int rc = TimerTimeout(CLOCK_MONOTONIC, 0, NULL, &w, NULL);"), [])
        self.assertEqual(ignored_timer_timeouts("/* TimerTimeout(x); */"), [])


if __name__ == "__main__":
    unittest.main()
