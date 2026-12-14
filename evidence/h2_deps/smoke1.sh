cd /tmp/h2s; chmod +x *
one() { # dep depbin feederbin signal
  rm -f /tmp/h1_beat /tmp/h1_safe *.log
  t0=$(date +%s)
  ./$2 > dep.log 2>&1 & d=$!
  n=0; until grep -q READY dep.log; do sleep 0.1; n=$((n+1)); [ $n -gt 100 ] && break; done
  ./$3 > feeder.log 2>&1 & f=$!
  n=0; until grep -q FEEDER_READY feeder.log; do sleep 0.05; n=$((n+1)); [ $n -gt 60 ] && break; done
  ./guard > guard.log 2>&1 & g=$!
  sleep 0.4; kill -$4 $d; sleep 0.6
  echo "$1 $3 sig=$4 dep_ready_ticks=$n: dep=[$(head -c 80 dep.log | tr '\n' ' ')] guard=[$(tr '\n' ' ' < guard.log)] feeder=[$(tail -c 80 feeder.log | tr '\n' ' ')]"
  kill -9 $g $f $d 2>/dev/null; kill -CONT $d 2>/dev/null; kill -9 $d 2>/dev/null; sleep 0.3
}
one ipc server feeder_IPC STOP; one ipc server lying_IPC STOP; one ipc server feeder_IPC KILL; one ipc server lying_IPC KILL
one rm rm feeder_RM STOP; one rm rm lying_RM STOP; one rm rm feeder_RM KILL
one lock holder feeder_LOCK USR1; one lock holder lying_LOCK USR1
s=$(date +%s); one mem memhog feeder_MEM USR1; echo "mem took $(( $(date +%s) - s ))s"; one mem memhog lying_MEM USR1
rm -f /tmp/h1_beat /tmp/h1_safe *.log
for b in ginv_none ginv_inh; do ./feeder > feeder.log 2>&1 & f=$!; sleep 0.1; ./$b > guard.log 2>&1 & g=$!; sleep 0.1; ./locker > locker.log 2>&1 & l=$!; sleep 0.3; echo "$b noload guard=[$(tr '\n' ' ' < guard.log)] locker=[$(tr '\n' ' ' < locker.log)]"; kill -9 $f $g $l; sleep 0.2; rm -f /tmp/h1_beat /tmp/h1_safe; done
