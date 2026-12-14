#!/bin/bash
# Build all target programs on the host (WSL) with the QNX compiler.
# Run from the repo root:  ./scripts/build.sh
set -e
eval "$(python3 "$(dirname "${BASH_SOURCE[0]}")/../host/guest_config.py" --shell)" || exit 3
source ~/qnx800/qnxsdp-env.sh > /dev/null
V="$CHAOSLAB_QCC_VARIANT"   # from targets/guest.toml (arch); run 'qcc -V' to list variants if this fails
FLAGS="-Wall -Wextra -Werror -O2 -Itarget"
out="build/$CHAOSLAB_GUEST_ARCH"
mkdir -p "$out"
qcc $V $FLAGS -DSTALE_TIMEOUT_MS=100 -o "$out"/motor_buggy target/motor.c
qcc $V $FLAGS -DSTALE_TIMEOUT_MS=30  -o "$out"/motor_fixed target/motor.c
qcc $V $FLAGS -o "$out"/nav    target/nav.c
qcc $V $FLAGS -o "$out"/inject target/inject.c
qcc $V $FLAGS -o "$out"/safety_supervisor target/safety_supervisor.c
qcc $V $FLAGS -o "$out"/robot_sim target/robot_sim.c
qcc $V $FLAGS -o "$out"/injector_lease target/injector_lease.c
qcc $V $FLAGS -o "$out"/flight_drain target/flight_drain.c
qcc $V $FLAGS -o "$out"/abi_check target/tests/abi_check.c
echo "Built: $(ls "$out" | tr '\n' ' ')"
