#!/usr/bin/env bash
set -u
cd /home/amina/chaoslab-qnx || exit
run=$(mktemp -d results/runs/step65b_XXXXXX)
echo "$run"
exec > >(tee "$run/terminal.log") 2>&1
set -x
TZ=Asia/Karachi date -Is
sdk="$HOME/qnx800/target/qnx/x86_64"
for name in usr/sbin/plms usr/sbin/plmsctrl usr/lib/libplms.so.1; do
  readelf -l -d "$sdk/$name" | grep -E 'interpreter|NEEDED'
done
source scripts/env.sh
set -e
remote() {
  ssh -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=yes "root@$QIP" "$QPATH; $*"
}
guest_dir="/tmp/${run##*/}"
remote "uname -a; ls -l /tmp/nav /tmp/motor_watchdog_v2 /tmp/inject; mkdir '$guest_dir'"
remote "cat > '$guest_dir/plms' && chmod 700 '$guest_dir/plms'" < "$sdk/usr/sbin/plms"
cat > "$run/nav.cfg" <<'EOF'
component "chaoslab_nav" {
    task "main" {
        command = "/tmp/nav"
        exec()
    }
    task "recovery" {
        repair = "RESTART"
        max_tries = 2
        wait_time = 200
    }
}
EOF
remote "cat > '$guest_dir/nav.cfg'" < "$run/nav.cfg"
remote "'$guest_dir/plms' -d '$guest_dir/nav.cfg'"
case "${1:-}" in
  --run) mode=crash ;;
  --baseline) mode=baseline ;;
  "") exit 0 ;;
  *) echo "usage: $0 [--run|--baseline]" >&2; exit 2 ;;
esac
remote "cd '$guest_dir' && sh -s '$mode'" <<'EOF'
set -ex
if pidin ar | awk '$2 ~ /^(\/data\/var)?\/tmp\/(nav|motor[^/ ]*|step65b_[^/ ]+\/plms)$/ {found=1} END {exit !found}'; then
  echo "Another ChaosLab process is running"
  exit 1
fi
for name in nav.pid motor.csv; do
  if [ -e "/tmp/$name" ]; then mv "/tmp/$name" "previous-$name"; fi
done
/tmp/motor_watchdog_v2 > motor.log 2>&1 &
motor=$!
supervisor=
cleanup() {
  if [ -n "$supervisor" ]; then kill "$supervisor" 2>/dev/null || true; fi
  if [ -f /tmp/nav.pid ]; then
    current=$(cat /tmp/nav.pid)
    case "$current" in
      ''|*[!0-9]*) ;;
      *) kill "$current" 2>/dev/null || true ;;
    esac
  fi
  if [ -n "$motor" ]; then kill "$motor" 2>/dev/null || true; fi
}
trap cleanup EXIT
sleep 1
kill -0 "$motor"
"$PWD/plms" -s chaoslab_nav "$PWD/nav.cfg" > plms.log 2>&1 &
supervisor=$!
sleep 2
kill -0 "$supervisor"
old=$(cat /tmp/nav.pid)
kill -0 "$old"
if [ "$1" = crash ]; then
  /tmp/inject kill "$old" 0
  sleep 2
  new=$(cat /tmp/nav.pid)
  test "$old" != "$new"
  kill -0 "$new"
  printf 'nav_pid_before=%s nav_pid_after=%s\n' "$old" "$new"
else
  sleep 62
  test "$(cat /tmp/nav.pid)" = "$old"
  kill -0 "$old"
  printf 'nav_pid_unchanged=%s\n' "$old"
fi
/tmp/inject shutdown
wait "$motor"
motor=
cp /tmp/motor.csv motor.csv
EOF
remote "cat '$guest_dir/motor.csv'" > "$run/motor.csv"
test -s "$run/motor.csv"
