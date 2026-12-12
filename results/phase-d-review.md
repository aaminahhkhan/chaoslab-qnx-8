# Phase D review: flight recorder, `/dev/chaoslab`, replay, dual-clock audit

Status: **ACCEPTED by the user on December 12, 2026, with the recorder-cost item left INCONCLUSIVE** (both overhead runs kept, no rerun). Built and verified on QNX KVM. Phase E not started. Nothing pushed.

Final campaign: `results/runs/phase_d_final_1a4510d/` (git archive of `1a4510d`, then `recorder_dump.py replay` added in the next commit). Dedicated 2-vCPU KVM guest, `spec/limits.toml` SHA-256 unchanged (`8d45ec70…d0ec`).

## Commits (author Amina Khan, red before green)
| Milestone | Red | Green |
|---|---|---|
| Recorder, dump verifier, replay plan | `e4639b8` (failing stubs; KVM: 107 failed unit checks, acceptance FAIL) | `ec255e8` |
| Recorder on/off analysis | `60d33d2` | `ec255e8`, then `1a4510d` (ring-only variant, seeded schedule) |
| `/dev/chaoslab` | `0b2cf7b` | `20af4a3` |
| Replay command | follows `1a4510d` | next commit |

## Results
- Guest unit: ring `143/143`, grammar `41/41`. Host suite: 124 tests OK.
- **Recorder** (seqlock ring in shared memory owned by `safety_supervisor`, 8192 slots, >= 10 s at 600 Hz design rate vs ~300 ev/s actual; 64-bit sequence; explicit `overwritten`, `torn`, `gaps`, `lost_after_freeze`; re-arm refused until the drain acknowledges). STOP trigger on a 35 s run (ring wrapped, ~3,400 overwritten), window 27.31 s, no gaps or torn slots:

| Scenario | Verdict | Fault→STOP bound (ms, monotonic) | lost after freeze |
|---|---|---|---|
| baseline | PASS | 28.81–28.89 | 8 |
| drain paused 4 s | PASS | 26.78–26.85 | 193 |
| slow consumer (2 s) | PASS | 25.74–25.83 | 409 |
| supervisor killed before dump (post-mortem) | PASS | 24.71–24.80 | 1 |

  R1 is 50 ms; every bound is below it. Paused and slow drains did not delay the STOP and the dump was still complete.
- **Dual-clock audit**: every event carries `ClockCycles()` and `CLOCK_MONOTONIC`; consecutive-pair disagreement is checked against a tolerance fixed before measuring (1 ms + 1000 ppm). Observed maximum pair error 0.2–30 µs. STOP events lacking either clock give INCONCLUSIVE. Fault→STOP bounds use both clocks (cycle and monotonic intervals agree within ~0.1 ms).
- **Deterministic replay**: a dump carries seed, scenario, commit, limits hash, tier profile and environment hash. Two independent same-seed baseline runs give `replay MATCH` (same key events and cause). Only order and cause are compared; timestamps never are. The seed is recorded and checked, but the scenario itself is not regenerated from it. The fault fixtures are deterministic, so "same seed" currently means same scenario parameters.
- **`/dev/chaoslab`** (`status`, `metrics`, `recorder`, `control`; 18/18 checks PASS): 14 valid, 6 malformed and 2 unauthorized writes all accounted for; 8 concurrent writers all answered (5 accepted, rest rate-limited); unauthorized (uid 1000) writes get EPERM and enqueue nothing; embedded NUL rejected; every accepted command has a run id and a final outcome; handler priority reads 10 under a priority-60 client (fixed-priority channel); `inject kill` goes through `chaos_inject` (lease and capability) and the supervisor latched HEARTBEAT; `load stop` removed both hogs; `recorder` equals the last dump byte for byte; manual dumps (8) each verified.

## Not PASS / limitations (stated plainly)
1. **Recorder cost on safety timing is INCONCLUSIVE.** The first matched on/off run (`phase_d_green_ec255e8`, 40 pairs, fixed launch order) was a **FAIL** against the pre-set 1 ms median threshold: medians 25.79 vs 27.84 ms, difference CI [1.89, 2.98]. The latencies are quantised in ~1 ms steps and showed an order effect, so I suspected a timer-phase artifact of the launch sequence and redesigned the experiment (seeded random order, random 0–4 ms robot start delay, ring-only variant). That run (`phase_d_overhead_ARmiUp`, 40 per variant) is INCONCLUSIVE: medians off 26.83, ring 26.84, ring+drain 27.02 ms; difference CIs ring [-0.93, 1.13], drain [-0.53, 1.94] straddle the 1 ms threshold. Max values are equal (28.95/28.95/28.97 ms), R1 failures 0 in all variants. The artifact explanation is a hypothesis, not proven, and the original FAIL stays on record. A larger N or a finer measurement is needed to close this.
2. **Not built:** live view / exporter (P5), kernel-trace join for preemptions, and recorder rings in the motor process (the R2-violation trigger). Only the supervisor owns a ring.
3. Sender check is "effective uid 0 only", tested with uid 1000. No finer credential policy.
4. A `cpu_spike` at priority >= 10 starves the Tier-4 resource manager, so `load stop` cannot run until the 30 s hog expiry. The acceptance test uses priority 5. Starving Tier 4 is by design of tiering, but it limits the control interface under load.
5. Design rate 600 Hz is 2x the observed ~300 ev/s of the supervisor; a producer with a higher rate needs its own sizing.
6. The plan document has 213 uncommitted added lines that I did not make; I left it untouched.
