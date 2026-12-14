# Scripts

Run everything from the repository root. "Host" means it needs only Python 3.11 or newer. "Guest" means it needs QNX SDP 8.0 at `~/qnx800` and a running QNX 8.0 guest or target (see the README, Step 1); it produces saved evidence, and any verdict comes from the program run on the target. The letters and digits in some file names (`q2`, `q4`, `q5`, `d1`, `c28`) only record the order in which the checks were added; they mean nothing else.

## Host checks (no QNX needed)

| Script | What it does |
| --- | --- |
| `claims_check_docs.py` | Refuses overclaiming words, and "not done" wording for work whose evidence exists, in the README and `docs/`. Run by CI. |
| `check_redteam.py` | Checks the structure of `evidence/redteam_review.md`: at least ten entries, each with an objection, an evidence line whose paths exist, and an open-item-or-fix line. Logic and tests: `host/redteam_check.py`. |
| `check_freeze.py` | After a `code-freeze` tag exists, fails if anything other than the README, `docs/`, `evidence/`, `LICENSE` or `.github/` changed since the tag. Exits 2 while there is no tag. |
| `trust_numbers.py` | Recomputes the numbers in `docs/why-trust-these-results.md` and `evidence/trust_numbers.json`; `--check` fails if they are out of date. |
| `determinism_check.py` | Compares two finished runs made with the same seed. |
| `mutation_check.py` | Breaks a copy of the Python code in known ways and requires the host tests to notice each one. |
| `c_audit_compare.py`, `q2_fuzz_verdict.py`, `q4_fault_summary.py` | Judge saved audit, fuzz and fault-run output from files only. |
| `make_vm_vs_hp.sh` | Regenerates `evidence/hardware/vm_vs_hp.md` from saved runs; runs nothing on any target. |
| `clean_install_check.sh`, `write_requirements.py` | Prove a fresh clone reaches the host suite; write `requirements.txt` from the tools found. |

## Build and guest setup

`env.sh` (source it; gives `qrun`, `qpush`, `qpull`), `build.sh`, `deploy.sh`, `launch_phase_a_kvm.sh` (creates the QEMU/KVM guest), `run_supervised_campaign.sh`, `build_hp_image.sh` and `write_usb_windows.ps1` (the HP PC's USB image). `fingerprint.ps1` and `fingerprint_wsl.sh` record the host's environment.

## Guest checks and experiments

These ran on a QNX guest and produced the matching folders under `evidence/`. They are kept so the evidence can be reproduced; they have no host tests because they need the guest.

- C code: `c_audit.sh`, `c_mutation_check.py`, `run_c_unit_tests.sh`, `test_q2_inject_args.sh`, `test_q2_watch_args.sh`, `test_q2_resmgr_fuzz.sh` (`evidence/c_audit/`, `evidence/c_mutation/`).
- Robustness and repeatability: `test_q4_fault.sh`, `test_q4_torn_resume.sh`, `test_q5_determinism.sh` (`evidence/robustness/`, `evidence/determinism/`).
- Late-tick investigation and old-versus-new binaries: `r2_host_load_experiment.sh`, `run_c28_ab.sh` (`evidence/r2_investigation/`, `evidence/c28/`).
- Recorder, resource manager and overhead: `test_phase_d_recorder.sh`, `test_phase_d_resmgr.sh`, `test_phase_d_overhead.sh` (`evidence/s4/`).
- Earlier nav/motor phase tools (see `docs/legacy_tools.md`): `run_matrix_smoke.sh`, `run_p7_matrix.sh`, `trace_replay.sh`, `test_stop.sh`, `test_watchdog_dump.sh`, `test_missing_watchdog_pulse.sh`, `run_d1_calibration.sh`, and the `test_phase_b_*.sh`, `run_phase_b_*` and `step65b_probe.sh` clock and independence checks.
