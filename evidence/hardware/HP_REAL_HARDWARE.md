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
- H1 on the real PC, seed 5, 30 trials per build: the planted-bug build `guard_slow` FAILED 30 of 30 trials (the bug was detected every time); the fixed build `guard_fast` had 28 PASS and 2 FAIL (below).

## A finding on the real PC (kept, not tuned)
- `guard_fast` had 2 trials of 30 with a false trip (the safe state was entered before the fault): rows 39 (kill, load p49, jitter 1000 us) and 56 (freeze, load p49, jitter 5874 us). Both are in `hp_runs/h1/results.jsonl`; the raw trial logs are in `hp_runs/h1/trials/guard_fast/`. The build verdict is FAIL.
- In the 21 VM ledgers kept in this repository (433 `guard_fast` trials) the same false trip occurred 2 times. HP 2/30 against VM 2/433: Fisher exact test p = 0.022 (the VM ledgers come from many runs with different settings, so this is a rough comparison). The cause is NOT known; real-hardware timing is one candidate, not shown. Nothing was changed, no limit was moved and the run was not repeated to get a better result.

## Not done yet (do not claim)
- nav/motor on the real PC; the recorder and /dev/chaoslab check on the real PC; the written VM-versus-PC comparison (`compare_targets.py` does not exist yet); a repeat of the H1 run.
- Timing: the PC's clock reads about 4 percent from the host clock in the preflight (`environment.json`, rate bounds 1.0397 to 1.0455); VM runs show 1.015 to 1.036. VM timing and PC timing are reported separately and are not merged. Nothing is concluded from the difference yet.
- Power cuts: the stick is mounted without cache flushing (`sync=optional`), so a sudden power cut can damage it. This is a test target.

## Honest limits
- One PC, one H1 run of 30 trials per build. A result on this PC says nothing about other hardware.
- The home router had to be changed (LAN1 made a routed port) before the PC could be reached; this did not touch the PC, the image or any result (`README.txt`).
