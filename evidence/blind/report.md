# ChaosLab evidence report

Headline: build_x: stop PASS 60/60 decided trials (95% upper bound on failures 4.87%); build verdict PASS; build_y: stop FAIL 27/60 decided trials (95% upper bound on failures 56.40%); build verdict FAIL.

Exit code 1 (FAIL); it includes the expected FAIL of the planted-bug build. A PASS means no violation in the trials run; it is not a proof.

- Run: supervised_d7_b36bmcsy, seed 17, 60 trials per build, each attempted once
- Target: blind_ctl; rules file sha256: 9d390a834086fde9fd481152bf9aa7133051ffc215ae810a58b670206aecad4d
- Adapter level 1 (probe: the target reports its own safe-state time)
- Ledger: re-derived from raw logs: 93 rows (27 error rows not re-derivable); results.jsonl SHA-256: verified
- Rules: stop stop_within limit 110 ms
- Trials retried: 0; trials excluded: 0
- Environment fingerprint sha256: a0b85e2926103eca192f55eddbc5234ad6a7afc8305e8dd62b39541368168620 (QEMU/KVM, two-vCPU guest: accelerator enabled True, vCPUs 2)

## build_x

- Verdict PASS over 60 trials: 60 PASS, 0 FAIL, 0 INCONCLUSIVE
- stop decided trials 60: 60 PASS, 0 FAIL, 0 INCONCLUSIVE
- stop failures 0/60 (95% upper bound 4.87%)
- Counting INCONCLUSIVE as a failure: 0/60 failures (95% upper bound 4.87%)
- no_false_trip (applicable trials only): 0/60 failures (95% upper bound 4.87%), 0 INCONCLUSIVE
- Stop latency, 60 decided trials, observed values only (not a WCET):
  - min observed: 80.20 ms
  - median observed: 92.53 ms
  - p95 observed: 103.02 ms
  - p99: insufficient samples (need 500)
  - p99.9: insufficient samples (need 5000)
  - max observed: 105.12 ms

## build_y

- Verdict FAIL over 60 trials: 33 PASS, 27 FAIL, 0 INCONCLUSIVE
- stop decided trials 60: 33 PASS, 27 FAIL, 0 INCONCLUSIVE
- stop failures 27/60 (95% upper bound 56.40%); detection lower bound 33.98% (95% one-sided)
- Counting INCONCLUSIVE as a failure: 27/60 failures (95% upper bound 56.40%)
- no_false_trip (applicable trials only): 0/60 failures (95% upper bound 4.87%), 27 INCONCLUSIVE
- Stop latency, 33 decided trials, observed values only (not a WCET):
  - min observed: 80.77 ms
  - median observed: 92.89 ms
  - p95 observed: 102.89 ms
  - p99: insufficient samples (need 500)
  - p99.9: insufficient samples (need 5000)
  - max observed: 103.99 ms

Limits: this ran under QEMU/KVM. It shows whether the logic and tests are right and whether the tool tells a good build from a bad one, not absolute timing on real hardware. Loaded tick lateness of 9 to 14 ms and a 1.6 to 2.4% guest-versus-host clock difference were observed in this project.
