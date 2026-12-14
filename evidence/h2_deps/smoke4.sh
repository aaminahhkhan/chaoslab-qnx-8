cd /tmp/h2s; chmod +x *
mem() { rm -f /tmp/h1_beat /tmp/h1_safe *.log
  ./$1 > feeder.log 2>&1 & f=$!; sleep 0.2; ./guard > guard.log 2>&1 & g=$!; sleep 0.4; ./chaoslab_inject SIGUSR1 $f 0 > fault.log 2>&1; sleep 0.3
  echo "mem $1 fault_before=$(sed -n 's/.*before=\([0-9]*\),.*/\1/p' fault.log|head -1) probe_before=$(sed -n 's/.*before=\([0-9]*\) .*/\1/p' guard.log|head -1)"; kill -9 $f $g; sleep 0.2; }
mem feeder_MEM; mem lying_MEM
for b in ginv_none ginv_inh; do for i in 1 2 3 4 5; do rm -f /tmp/h1_beat /tmp/h1_safe *.log
  ./feeder > feeder.log 2>&1 & f=$!; sleep 0.1; ./$b > guard.log 2>&1 & g=$!; sleep 0.1; ./locker > locker.log 2>&1 & l=$!; sleep 0.3
  d=$(( $(./chaoslab_inject now | sed 's/t_ns=//') + 300000000 ))
  ./chaoslab_inject SIGKILL $f 5000 $d > fault.log 2>&1 & ./hog_ms 35 1000 $d > h1.log 2>&1 & ./hog_ms 35 1000 $d > h2.log 2>&1 &
  sleep 1.8
  echo "$b run$i fault_before=$(sed -n 's/.*before=\([0-9]*\),.*/\1/p' fault.log|head -1) probe_before=$(sed -n 's/.*before=\([0-9]*\) .*/\1/p' guard.log|head -1)"; kill -9 $g $l 2>/dev/null; sleep 0.3; done; done
