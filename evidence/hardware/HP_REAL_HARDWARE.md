# ChaosLab on a real PC (HP EliteDesk 800 G1) - what was run, what is proven, what is not

Written Dec 13 2026 from files in this folder. Every statement names the file it comes from. This is not a certified tool; a PASS means no violation was seen in the trials run.

## The machine and how it was used
- HP EliteDesk 800 G1 SFF desktop PC. QNX reports 4 processors at 3500 MHz and 8 GB of memory (`hp_first_ssh_login.txt`, `hp_runs/h1/environment.json`). It is a normal x86_64 PC, not a robot or embedded board.
- QNX 8.0 boots from a USB stick only (legacy BIOS boot). The image contains no disk driver for the PC's own drive, so the Windows disk is never opened (`boot_image_drivers.txt`, `README.txt`). The stick was written and read back byte-identical, checked by SHA-256 (`write_usb_sixth_image.log`).
- The PC is reached over ssh on the home network, exactly like the QEMU virtual machine (VM); the target is selected by `targets/guest_hp.toml`, with no change to the rules or to `spec/limits.toml`.

## Proven (files to look at)
- QNX 8.0 boots from the stick, finds the USB disk, mounts it read/write, starts the network and sshd: photos `hp_third_boot_*.jpg`, `hp_fifth_boot_network_check.jpg`, `hp_sixth_boot_fixed_address.jpg`.
- The Intel network card works with the QNX driver on the real PC (photos above; `hp_first_ssh_login.txt`).
- A full ChaosLab run (build, deploy, fault injection, verdict, report) completes on the real PC: `hp_smoke/h1b.out` (3 trials, not a verdict) and `hp_runs/h1/` (30 trials per build, ledger `results.jsonl`, `completion.json`, `suite-verdict.json`).
- Nav/motor on the real PC, seed 11, 30 trials per build (`hp_runs/navmotor/`): the planted-bug build `motor_buggy` FAILED 30 of 30 on R1 (detected every time, 95% lower bound on detection 90.50%); the fixed build `motor_fixed` had no rule violation seen in 30 of 30 trials on R1 (95% upper bound on the failure rate 9.50%) and 22 of 22 on R2; no errored and no inconclusive trials. The measured stop time of the fixed build was at most 30.00 ms (median 27.00 ms) against the 50 ms limit in `spec/limits.toml`. A PASS means no violation was seen in the trials run, not proof.
- The flight recorder and its `/dev/chaoslab` resource manager on the real PC: the same acceptance test as on the VM (`scripts/test_phase_d_resmgr.sh`) gave VERDICT PASS with all 17 checks (`hp_resmgr/run.out`, `hp_resmgr/guest.log`, `hp_resmgr/environment.json` shows the PC at 192.168.100.240): handler priority under a priority-60 client, a killed controller latched SAFE_ESTOP, unauthorized writes refused (EPERM), a write with an embedded NUL refused (EINVAL), eight concurrent writers all answered, and every dump written and verified. These are one run each; PASS means no check failed in that run.
- H1 on the real PC, seed 5, 30 trials per build: the planted-bug build `guard_slow` FAILED 30 of 30 trials (the bug was detected every time); the fixed build `guard_fast` had 28 PASS and 2 FAIL (below).

## A finding on the real PC (kept, not tuned)
- `guard_fast` had 2 trials of 30 with a false trip (the safe state was entered before the fault): rows 39 (kill, load p49, jitter 1000 us) and 56 (freeze, load p49, jitter 5874 us). Both are in `hp_runs/h1/results.jsonl`; the raw trial logs are in `hp_runs/h1/trials/guard_fast/`. The build verdict is FAIL.
- In the 21 VM ledgers kept in this repository (433 `guard_fast` trials) the same false trip occurred 2 times. HP 2/30 against VM 2/433: Fisher exact test p = 0.022 (the VM ledgers come from many runs with different settings, so this is a rough comparison). The cause is NOT known; real-hardware timing is one candidate, not shown. Nothing was changed, no limit was moved and the run was not repeated to get a better result.

## Not done yet (do not claim)
- a repeat of the H1 run on the PC (to be done after the VM soak run ends); any explanation of the differences in `vm_vs_hp.md`.
- Timing: in every run the PC's clock reads 4 to 5 percent from the host clock in the preflight (rate bounds 1.0396 to 1.0526 in the three runs); VM runs range from 0.9991 to 1.0362 depending on the run (`vm_vs_hp.md`). If the PC's clock really runs that far from real time, the stop times measured on the PC could be off by about that much; this has NOT been checked, and no value, limit or verdict was changed because of it. The PC's measured stop times (at most 30.00 ms) are far below the 50 ms limit, but the exact figures should not be quoted without this caveat.
- Comparison with the VM: `vm_vs_hp.md` (made by `scripts/make_vm_vs_hp.sh`, tool `host/compare_targets.py`, refuses runs with different rules or limits, never ranks). The HP is one run per program; each comparable VM run is shown separately and not merged.
- Power cuts: the stick is mounted without cache flushing (`sync=optional`), so a sudden power cut can damage it. This is a test target.

## What the comparison shows (numbers in `vm_vs_hp.md`)
- Nav/motor fixed build: R2 had no failure on the PC in 22 decided trials (95% upper bound 12.73%); the four comparable VM runs had 1, 1, 3 and 0 failures in 22 (upper bounds 19.81%, 19.81%, 31.59%, 12.73%). With 22 trials per run this neither shows that the PC is free of R2 failures nor that it differs from the VM.
- Nav/motor stop time of the fixed build: PC median 27.00 ms, max 30.00 ms; VM medians 23.00 to 24.96 ms, max about 31 ms. The planted-bug build stopped at about 94 to 97 ms median on both. Reported side by side; no ranking and no explanation.
- H1: the PC had 2 false trips in 30 `guard_fast` trials; the two comparable VM runs (Q5, seed 5) had 0 in 30 each. A rough comparison of the PC against all 433 VM trials in the repository is in the section above (Fisher p = 0.022); the cause is unknown.

## Honest limits
- One PC, one H1 run of 30 trials per build. A result on this PC says nothing about other hardware.
- The home router had to be changed (LAN1 made a routed port) before the PC could be reached; this did not touch the PC, the image or any result (`README.txt`).
