cd /tmp/h2s; chmod +x *
run() { rm -f /dev/shmem/h2_beat /dev/shmem/h2_safe *.log
  ./sfeeder > feeder.log 2>&1 & f=$!; sleep 0.1; ./$1 > guard.log 2>&1 & g=$!; sleep 0.1; l=
  if [ "$2" = locker ]; then ./locker > locker.log 2>&1 & l=$!; fi; sleep 0.3
  d=$(( $(./chaoslab_inject now | sed 's/t_ns=//') + 300000000 ))
  ./chaoslab_inject $SIG $f 5000 $d > fault.log 2>&1 & ./hog_ms 35 1000 $d > h1.log 2>&1 & ./hog_ms 35 1000 $d > h2.log 2>&1 &
  sleep 1.8
  echo "$1 $2 fault_before=$(sed -n 's/.*before=\([0-9]*\),.*/\1/p' fault.log|head -1) probe_before=$(sed -n 's/.*before=\([0-9]*\) .*/\1/p' guard.log|head -1)"; kill -9 $f $g $l 2>/dev/null; sleep 0.3; }
SIG=SIGKILL; for i in 1 2 3; do run sg_inh nolocker; done
for i in 1 2 3 4 5; do run sg_none locker; done
for i in 1 2 3 4 5; do run sg_inh locker; done
