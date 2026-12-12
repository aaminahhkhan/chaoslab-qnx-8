# Phase C requalification

**Historical campaign on the dedicated QNX KVM profile.** The subsequent integrity audit withheld closure. Its two open mutation scopes and the missing STOP-side cycle timestamps are evaluated in the [supervised successor review](phase-c-supervised-review.md). Raw evidence from this earlier campaign remains local in
`results/runs/phase_c_d7_repaired_qG1D4Q`. The original storage-limited campaign
and Phase B audit findings remain separate historical evidence.

| Set | Attempts | Outcome |
| --- | ---: | --- |
| D7 buggy | 200 | 200 R1 FAIL, 149 loaded R2 PASS |
| D7 fixed | 200 | 200 R1 PASS, 149 loaded R2 PASS |
| Buggy replay | 10 | 10 R1 FAIL |
| Prospective held-out set | 8 | 8 R1 PASS, 6 loaded R2 PASS |

All 418 cases archived their guest directories. No result recorded a
storage, archive or other infrastructure error. The two unloaded held-out
R2 cases and all unloaded D7 R2 cases were outside the R2 load criterion.

## Search and mutation qualification

P6 recovered the controlled 4,310 us boundary and retained the live KVM
zero-load, zero-jitter buggy freeze counterexample and matching fixed
control. The real replay does not assert a monotone KVM failure surface.

| Mutant | Discriminating control | Outcome |
| --- | --- | --- |
| M1 | 100 ms versus 30 ms legacy target deadline, matched D7 rows | 200 detections, 0 control R1 failures |
| M2 | Deadline check blocks while the actual state mutex is held | Detected |
| M3 | Missing stale check fails R1 on the real freeze | Detected |
| M4 | Resume before the required fresh command sequence | Detected |
| M5 | Native timer failure leaves the mutant's motor running | Detected |
| M6 | Simulated one-second CLOCK_REALTIME step reaches mutant deadline clock | Detected |
| M7 | Lowered watchdog priority produces 996.152841 ms R2 lateness under dual-worker load | Detected |
| M8 | Delayed export exceeds the 250 ms control-response budget | Detected |
| M9 | An expired command is accepted | Detected |
| M10 | Fresh-command streak survives a stale gap | Detected |

The clean native and command controls passed their corresponding predicates.
M3 compared a valid clean STOP to the absent mutant STOP. M7 control lateness
was 0.279481 ms. M2/M5/M6/M8 used native targeted fixtures compiled with the
production Watchdog V2 source, with the named changes isolated to copied
mutant sources. This does not establish hardware timing guarantees.

The focused KVM reset mutants failed their named authorization and early
re-arm assertions. The production lease cases passed. That prospective
qualification does not retroactively change the initial Phase B audit.

Frozen limits SHA-256: `8d45ec702e3c93fefe7153cf699c7ddfc54fc55ad206eff2ef6e5fe72603d0ec`.
