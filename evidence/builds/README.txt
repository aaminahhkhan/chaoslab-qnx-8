IMPORTANT: sha256.txt lists what scripts/build.sh produces (the manual demo path: motor_buggy and motor_fixed are built from
target/motor.c). It does NOT list the binaries behind the nav/motor or actuator-use-case verdicts. Those are compiled by the
campaign itself from the build sources named in the rules file (targets/navmotor.toml: target/motor_watchdog_v2.c) and each run
records their hashes in its own deployed.json. Example: in results/runs/usecase_vm the verdict motor_buggy has SHA-256 878cd974...,
not the 27d34e41... listed here. Read the hashes of a verdict from that run's deployed.json.

Build evidence. sha256.txt lists every program built for x86_64 and aarch64 (QNX 8.0 qcc, variants from targets/guest.toml).
x86_64 unchanged check: motor_buggy, motor_fixed, nav, inject and robot_sim in the new build/x86_64 match the older build/ files byte for byte.
safety_supervisor differed from the older file, which predated a later source edit (the file was built before target/safety_supervisor.c was last
changed, commit ec255e8); rebuilding the source from commit 2bca3af (before the build-evidence step) gives sha256 d1eb2b0ff5fa..., the same as the new x86_64 build.

Update after two C code-review fixes (the ignored TimerTimeout result and the receive ids; rcvid_t instead of int in every receive loop; TimerTimeout result checked in motor.c, motor_r2_v2.c, motor_watchdog_v1.c; red evidence/red/c2_c8_red.txt):
sha256.txt now lists the new build. Changed on both architectures: motor_buggy, motor_fixed, robot_sim, safety_supervisor (the code fixes) and inject (the earlier fix of a bad process id, commit 5cffd91, which came after the first hashes). Unchanged: nav, flight_drain, injector_lease, abi_check.
Every verdict recorded before this change was made with the OLD binaries (hashes in git history of this file, ed1825d); those runs stay valid for those binaries only. The reruns with the new binaries are listed in evidence/c28/README.txt.
The old and new motor_buggy/motor_fixed differ only by the rcvid width and the checked TimerTimeout; the planted difference (STALE_TIMEOUT_MS 100 vs 30) is untouched.
