# Blind target: comparison with the sealed description

Order of events (UTC): verdict recorded `evidence/blind/verdict_recorded.txt` (12:42:12), sealed files opened `evidence/blind/opened_at.txt` (12:42:20).
The sealed description's SHA-256 matched the committed seal before and after (`seal_check.txt`). The comparison was made by `host/blind_check.py` (`compare` refuses to run unless the verdict was recorded first).

| | Sealed answer | ChaosLab's verdict |
|---|---|---|
| build_x | no defect | PASS, 60 of 60 trials |
| build_y | defect | FAIL, 27 of 60 trials (all 27 kill trials) |

**Result: hit.** The defective build was reported FAIL and the other build was not (no false alarm).

**Does the mechanism match?** The sealed description says that when the source dies (the writer closes the FIFO), `read()` returns 0 every pass, the freshness timestamp keeps refreshing, so the controller never reaches SAFE_ESTOP, while a silent but living source (stall) is handled correctly.
ChaosLab saw exactly that pattern without being told it: build_y printed no SAFE_ESTOP in any of the 27 kill trials, and passed all 33 freeze trials (stop latencies 80.8 to 104.0 ms against the 110 ms limit).

**What this does not show (stated plainly):**
- The FAIL verdict rests on silence: no safe-state record appeared after the kill. The rule `stop` was set to `verdict_on_missing = "FAIL"` after a plumbing run in which one build printed nothing after a kill, because the spec requires the line. That decision came after seeing a smoke result (disclosed in `declaration.json`). With the original setting (INCONCLUSIVE for a missing record) build_y would have been INCONCLUSIVE and this would have counted as a miss.
- The 27 failing rows are counted but not re-derived from raw logs; the viewer says so (93 rows re-derived, 27 counted).
- One target, one seed, 60 trials per build on a virtual machine. PASS for build_x means no violation was seen in those trials, not proof. ChaosLab is not a certified tool.
- The command in the declaration omits `--seed 17`; the run used it (the rules file's seed).

Files outside `targets/blind/` and `evidence/blind/` that changed between the base commit and the verdict commit all belong to the HP work (`diff_allowlist.txt`); no ChaosLab pipeline code changed.
