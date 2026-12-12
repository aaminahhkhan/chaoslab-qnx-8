# Phase C supervised review

**Closure not declared.** The clean rerun is not `qualified`: each build has one INCONCLUSIVE row and one R2 failure. This file records the evidence for the sign-off decision. Raw runs stay local in `results/runs/`.

## Runs (all from commit archives on the dedicated two-vCPU KVM guest)
- `supervised_d7_2y1epuwy`: historical, 65f04ed source, a TCG QEMU was running on the host. Fixed: 10 loaded R2 failures, 3 INCONCLUSIVE. Kept unchanged.
- `supervised_d7_lrz6gddl`: clean rerun, 0948231 source, only the KVM QEMU running, 400 attempts, seed 42, guest scratch archived and reclaimed per trial.

## Clean rerun (original ledger verdicts)
| Build | Measure | n | min | median | p95 | p99 | max | failures (95% upper bound) |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Buggy | R1 ms | 199 | 78.99 | 93.91 | 99.99 | 100.90 | 100.94 | 199/199 (100%) |
| Fixed | R1 ms | 199 | 10.97 | 23.09 | 29.93 | 30.07 | 30.96 | 0/199 (1.49%); 1/200 if the inconclusive counts (2.35%) |
| Buggy | R2 tick ms, loaded | 148 | | 0.76 | 2.00 | 3.47 | 9.48 | 1/148 (3.17%) |
| Fixed | R2 tick ms, loaded | 148 | | 0.72 | 1.45 | 3.04 | 14.10 | 1/148 (3.17%) |
| Fixed | main-loop lateness ms, loaded | 148 | | 1.06 | 1.25 | | 3.95 | scored inside R2 |

INCONCLUSIVE: buggy #87, fixed #164 (actuator latched or overlapped fault onset). R2 failures: buggy #27 (kill, p49x2, 9.48 ms), fixed #55 (kill, p49, 14.10 ms). Zero pre-fault STOPs. Bounds are one-sided Clopper-Pearson and observed maxima, not WCET.
Dual clocks: 398 trials have motor and actuator STOP cycle timestamps; the 2 inconclusive trials have no clocks.json.

## Mutation matrix (`p7_supervised_6h3jsobz`, 0948231)
M2–M10 and the deadline-update lock regression: all DETECTED, all clean controls PASS. M7 mutant main loop 979.5 ms late (R2 FAIL), control 1.25 ms. M1 was not rerun in this matrix; its evidence is the earlier campaign (0/200 clean failures, 200/200 mutant failures).

## Findings
- M7 survived until the motor main loop restored its own priority after MsgReceive and logged MAIN_LATE (25a669b red, f4e08e5 and 0948231 green). R2 now includes main-loop lateness, so R2 values are not comparable with earlier runs.
- The old run's pre-fault STOPs and 10 fixed R2 failures did not recur with the TCG QEMU stopped. This is consistent with host interference but does not prove it; the TCG process also ran during the qG1D4Q run, which was clean.
- Residual tick lateness of 9–14 ms in two loaded trials is unexplained.
- Held-out ledger unchanged (8/8 R1 PASS, 6/6 loaded R2 PASS, max 1.08 ms). `spec/limits.toml` SHA-256 unchanged.
