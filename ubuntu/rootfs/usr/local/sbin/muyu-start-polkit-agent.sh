#!/bin/bash
# Launch polkit-kde-authentication-agent-1 inside the active logind session
# cgroup, so polkit sees caller and subject as the same active ygf session.
# Otherwise registration fails with "User of caller and user of subject differs"
# and UDisks2 mounts / privileged desktop actions break.
set -u
SID_FILE=/run/muyu-active-session
AGENT=/usr/lib/aarch64-linux-gnu/libexec/polkit-kde-authentication-agent-1
SID=$(cat "$SID_FILE" 2>/dev/null || true)
[ -n "$SID" ] || exit 0
SCOPE=$(loginctl show-session "$SID" -p Scope --value 2>/dev/null || true)
[ -n "$SCOPE" ] || exit 0
CG=/sys/fs/cgroup/user.slice/user-1000.slice/$SCOPE/cgroup.procs
[ -f "$CG" ] || exit 0
# Delegate to polkit agent only if not already registered in this session
if [ -n "$(pgrep -u ygf -f "$AGENT" 2>/dev/null)" ]; then
    for p in $(pgrep -u ygf -f "$AGENT"); do
        if grep -q "$SCOPE" "/proc/$p/cgroup" 2>/dev/null; then
            exit 0
        fi
    done
    pkill -u ygf -f "$AGENT" 2>/dev/null || true
    sleep 0.5
fi
# fs.protected_regular blocks root from re-opening a ygf-owned log in /tmp
# ("Permission denied" after a desktop restart); unlink it first.
rm -f /tmp/polkit-kde-agent.log 2>/dev/null
runuser -u ygf -- env HOME=/home/ygf USER=ygf LOGNAME=ygf \
    XDG_RUNTIME_DIR=/run/user/1000 \
    DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus \
    XDG_CURRENT_DESKTOP=KDE XDG_SESSION_ID="$SID" QT_QPA_PLATFORM=wayland \
    setsid /bin/bash -c "sleep 2; exec $AGENT" </dev/null \
    >/tmp/polkit-kde-agent.log 2>&1 &
sleep 0.5
P=$(pgrep -u ygf -f "exec $AGENT" 2>/dev/null | head -1)
[ -n "$P" ] && echo "$P" > "$CG" 2>/dev/null
