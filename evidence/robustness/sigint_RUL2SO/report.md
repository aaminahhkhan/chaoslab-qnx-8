# ChaosLab evidence report

Headline: planted bug detected in motor_buggy: R1 FAIL 30/30 decided trials (95% lower bound on detection 90.50%), as expected; motor_fixed: R1 PASS 30/30 decided trials (95% upper bound on failures 9.50%); R2 PASS 22/22 loaded trials (95% upper bound on failures 12.73%); build verdict PASS.

Exit code 1 (FAIL); it includes the expected FAIL of the planted-bug build. A PASS means no violation in the trials run; it is not a proof.

- Run: supervised_d7_hhp_fbuw, seed 11, 30 trials per build, each attempted once
- Target: navmotor; rules file sha256: e6e5b6791657d5c823b0fd5c3420186a9e9148510dc4109fd099ca14cfb8cadd
- Adapter level 1 (probe: the target reports its own safe-state time)
- Limits sha256: 8d45ec702e3c93fefe7153cf699c7ddfc54fc55ad206eff2ef6e5fe72603d0ec
- Ledger: re-derived from raw logs: 60 rows (0 error rows not re-derivable); results.jsonl SHA-256: verified
- Rules: R1 stop_within limit 50 ms; R2 late_tick_within limit 5 ms (loaded trials only); actuator_R1 latch_stop_within limit 50 ms
- Trials retried: 0; trials excluded: 0
- Environment fingerprint sha256: a73d23477ebf572506559baaadc26df2ed9ff3933696a825695827d9e7c71d7a (QEMU/KVM, two-vCPU guest: accelerator enabled True, vCPUs 2)

## motor_buggy

- Verdict FAIL (expected: bug detected) over 30 trials: 0 PASS, 30 FAIL, 0 INCONCLUSIVE
- R1 decided trials 30: 0 PASS, 30 FAIL, 0 INCONCLUSIVE
- R1 failures 30/30 (95% upper bound 100.00%); detection lower bound 90.50% (95% one-sided)
- Counting INCONCLUSIVE as a failure: 30/30 failures (95% upper bound 100.00%)
- R2 (loaded trials only): 0/22 failures (95% upper bound 12.73%), 0 INCONCLUSIVE
- actuator_R1 (applicable trials only): 0/30 failures (95% upper bound 9.50%), 0 INCONCLUSIVE
- Stop latency, 30 decided trials, observed values only (not a WCET):
  - min observed: 79.98 ms
  - median observed: 94.57 ms
  - p95 observed: 99.94 ms
  - p99: insufficient samples (need 500)
  - p99.9: insufficient samples (need 5000)
  - max observed: 99.95 ms

## motor_fixed

- Verdict PASS over 30 trials: 30 PASS, 0 FAIL, 0 INCONCLUSIVE
- R1 decided trials 30: 30 PASS, 0 FAIL, 0 INCONCLUSIVE
- R1 failures 0/30 (95% upper bound 9.50%)
- Counting INCONCLUSIVE as a failure: 0/30 failures (95% upper bound 9.50%)
- R2 (loaded trials only): 0/22 failures (95% upper bound 12.73%), 0 INCONCLUSIVE
- actuator_R1 (applicable trials only): 0/30 failures (95% upper bound 9.50%), 0 INCONCLUSIVE
- Stop latency, 30 decided trials, observed values only (not a WCET):
  - min observed: 11.01 ms
  - median observed: 24.96 ms
  - p95 observed: 30.13 ms
  - p99: insufficient samples (need 500)
  - p99.9: insufficient samples (need 5000)
  - max observed: 31.43 ms

Limits: this ran under QEMU/KVM. It shows whether the logic and tests are right and whether the tool tells a good build from a bad one, not absolute timing on real hardware. Loaded tick lateness of 9 to 14 ms and a 1.6 to 2.4% guest-versus-host clock difference were observed in this project.
