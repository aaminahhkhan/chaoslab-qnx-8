Q6 build evidence. sha256.txt lists every program built for x86_64 and aarch64 (QNX 8.0 qcc, variants from targets/guest.toml).
x86_64 unchanged check: motor_buggy, motor_fixed, nav, inject and robot_sim in the new build/x86_64 match the older build/ files byte for byte.
safety_supervisor differed from the older file, which predated a later source edit (the file was built before target/safety_supervisor.c was last
changed, commit ec255e8); rebuilding the source from commit 2bca3af (before Q6) gives sha256 d1eb2b0ff5fa..., the same as the new x86_64 build.
