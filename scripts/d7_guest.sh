# Invoked with sh inside a dedicated QNX guest. Each path is run-scoped.
set -eu
dir=$1 bin=$2 build=$3 fault=$4 jitter=$5 priority=$6 copies=$7 token=$8
mkdir "$dir"
cd "$dir"
shm="/${dir##*/}"
sup= motor= nav= lease= observer= hogs=
cleanup() {
    status=$?
    trap - EXIT
    for pid in $hogs $observer $lease $nav $motor; do kill -KILL "$pid" 2>/dev/null || :; done
    for pid in $hogs $observer $lease $nav $motor; do wait "$pid" 2>/dev/null || :; done
    if [ -n "$sup" ]; then
        "$bin/d7_actuator" unlink "$shm" "$sup" > unlink.log 2>&1 || status=2
        kill -KILL "$sup" 2>/dev/null || :
        wait "$sup" 2>/dev/null || :
    fi
    exit "$status"
}
trap cleanup EXIT
for file in motor.csv nav.pid; do
    if [ -e "/tmp/$file" ]; then mv "/tmp/$file" "previous-$file"; fi
done
"$bin/safety_supervisor" "$shm" "$token" > supervisor.log 2>&1 &
sup=$!
wait_record() {
    tries=0
    until grep -q "$1" "$2"; do
        kill -0 "$3" && [ "$tries" -lt 100 ] || return 1
        sleep 0.02
        tries=$((tries + 1))
    done
}
wait_record "^SUPERVISOR_READY pid=$sup " supervisor.log "$sup"
chid=$(sed -n "s/^SUPERVISOR_READY pid=$sup chid=\([0-9][0-9]*\)$/\1/p" supervisor.log)
"$bin/$build" "$sup" "$chid" > motor.log 2>&1 &
motor=$!
echo "motor_pid=$motor"
wait_record '^motor dual clock:' motor.log "$motor"
"$bin/nav" > nav.log 2>&1 &
nav=$!
"$bin/d7_actuator" ready "$shm" "$sup"
test "$(cat /tmp/nav.pid)" = "$nav"
"$bin/injector_lease" arm "$sup" "$chid" "$token" > lease.log 2>&1 &
lease=$!
wait_record '^INJECTOR_ARMED$' lease.log "$lease"
"$bin/d7_actuator" observe "$shm" "$sup" > actuator.log 2>&1 &
observer=$!
if [ "$copies" -gt 0 ]; then
    marker=$("$bin/load_marker" start)
    echo "$marker"
    start=$((${marker##*t_ns=} + 500000000))
    index=1
    while [ "$index" -le "$copies" ]; do
        "$bin/hog_ms" "$priority" 1000 "$start" > "hog-$index.log" 2>&1 &
        hogs="$hogs $!"
        index=$((index+1))
    done
    "$bin/inject" "$fault" "$nav" "$jitter" "$((start+5000000))" > fault.log 2>&1
    for pid in $hogs; do wait "$pid"; done
    hogs=
    "$bin/load_marker" end
    cat hog-*.log
else
    "$bin/inject" "$fault" "$nav" "$jitter" > fault.log 2>&1
fi
wait "$observer"
observer=
# Both deadlines must be observable even if the independent interlock trips first.
sleep 0.2
"$bin/inject" shutdown
wait "$motor"
motor=
cp /tmp/motor.csv motor.csv
cat supervisor.log motor.log lease.log fault.log actuator.log
