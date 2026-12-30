#!/bin/bash
# muyu-hermes-autostart.sh — Start Hermes gateway at boot and keep it running
# without systemd (this tablet boots via /sbin/muyu-init + Plasma on /init).
# Uses official `hermes gateway ensure` (detached supervisor-less runtime).
export HOME=/home/ygf
export USER=ygf
export LOGNAME=ygf
export SHELL=/bin/bash
export PATH=/home/ygf/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/1000}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=/run/user/1000/bus}
export UV_PYTHON_INSTALL_MIRROR="https://registry.npmmirror.com/-/binary/python-build-standalone"
export npm_config_registry="https://registry.npmmirror.com"

LOG=/tmp/hermes-autostart.log
LOCK="$XDG_RUNTIME_DIR/muyu-hermes-autostart.lock"
exec 9>"$LOCK"
flock -n 9 || exit 0

echo "$(date '+%F %T') hermes autostart supervisor started (pid $$)" >>"$LOG"
while true; do
    if [ -x /home/ygf/.local/bin/hermes ]; then
        if ! pgrep -f "hermes_cli.main.*gateway run" >/dev/null 2>&1; then
            echo "$(date '+%F %T') gateway not running, running hermes gateway ensure..." >>"$LOG"
            /home/ygf/.local/bin/hermes gateway ensure --no-replace --json >>"$LOG" 2>&1 || true
            echo "" >>"$LOG"
        fi
    fi
    sleep 60
done
