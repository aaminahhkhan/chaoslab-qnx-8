#!/bin/bash
# Build all target programs on the host (WSL) with the QNX compiler.
# Run from the repo root:  ./scripts/build.sh
set -e
source ~/qnx800/qnxsdp-env.sh > /dev/null
V="-Vgcc_ntox86_64"            # x86_64 QNX 8.0 target (run 'qcc -V' to list variants if this fails)
FLAGS="-Wall -Wextra -O2 -Itarget"
mkdir -p build
qcc $V $FLAGS -DSTALE_TIMEOUT_MS=100 -o build/motor_buggy target/motor.c
qcc $V $FLAGS -DSTALE_TIMEOUT_MS=30  -o build/motor_fixed target/motor.c
qcc $V $FLAGS -o build/nav    target/nav.c
qcc $V $FLAGS -o build/inject target/inject.c
qcc $V $FLAGS -o build/safety_supervisor target/safety_supervisor.c
qcc $V $FLAGS -o build/robot_sim target/robot_sim.c
qcc $V $FLAGS -o build/injector_lease target/injector_lease.c
qcc $V $FLAGS -o build/flight_drain target/flight_drain.c
echo "Built: $(ls build | tr '\n' ' ')"
