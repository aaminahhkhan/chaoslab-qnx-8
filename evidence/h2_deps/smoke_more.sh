# Smoke check of the clock-step, beat-gap and memory pre-leak programs on the guest (not a campaign, no verdict).
cd /tmp/h3s; chmod +x *
now() { ./inject now | sed 's/t_ns=//'; }
trial() { # $1 guard binary, $2 helper (clockstep|beatgap)
  rm -f /dev/shmem/h2_beat /dev/shmem/h2_safe *.log
  ./sfeeder > feeder.log 2>&1 & f=$!; sleep 0.1; ./$1 > guard.log 2>&1 & g=$!; ./$2 $f > helper.log 2>&1 & h=$!; sleep 0.3
  ./inject SIGUSR1 $h 0 > fault.log 2>&1; sleep 0.7
  t0=$(sed -n 's/.* t0=\([0-9]*\)$/\1/p' fault.log); p=$(sed -n 's/^CHAOSLAB_PROBE .* after=\([0-9]*\)$/\1/p' guard.log | head -1)
  if [ -n "$p" ]; then echo "$1 $2 stop_ms=$(( (p - t0) / 1000 ))e-3"; else echo "$1 $2 no stop"; fi
  kill -9 $g $h $f 2>/dev/null; wait 2>/dev/null; }
for i in 1 2 3; do trial g_wall clockstep; trial g_mono clockstep; trial g_jumpy beatgap; trial g_patient beatgap; done
echo "wall clock after: $(date -u)"
for b in m_honest m_lying; do for i in 1 2 3; do
  rm -f /tmp/h1_beat /tmp/h1_safe; ./$b > f.log 2>&1 & f=$!; sleep 0.3
  ./inject SIGUSR1 $f 0 > fault.log 2>&1; sleep 0.3
  echo "$b ready=$(grep -c FEEDER_READY f.log) alive=$(kill -0 $f 2>/dev/null && echo yes || echo no) beat_before=$(cat /tmp/h1_beat) $(sleep 0.1; echo beat_after=$(cat /tmp/h1_beat))"
  kill -9 $f; wait 2>/dev/null; done; done
