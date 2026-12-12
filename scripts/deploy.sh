#!/bin/bash
# Copy the built programs to the QNX VM (/tmp).  Run from the repo root.
set -e
source scripts/env.sh
for f in motor_buggy motor_fixed nav inject; do
    qpush build/$f /tmp/$f
    echo "copied $f"
done
