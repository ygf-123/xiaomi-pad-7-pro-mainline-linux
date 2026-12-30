#!/bin/bash
# muyu: install the patched Plasma 5.27 system tray QML (drag & drop ordering,
# drag to hidden area, drag out of hidden popup, persisted order).
# Idempotent; called from start-plasma before plasmashell starts.
# Originals are backed up once as *.orig-muyu-tray.
set -u
SRC=/usr/local/share/muyu/tray-dnd
DST=/usr/share/plasma/plasmoids/org.kde.plasma.private.systemtray/contents/ui
[ -d "$SRC" ] || exit 0
[ -d "$DST" ] || exit 0
for rel in main.qml ExpandedRepresentation.qml HiddenItemsView.qml TrayDragGhost.qml items/AbstractItem.qml items/ItemLoader.qml items/StatusNotifierItem.qml; do
    s="$SRC/$rel"
    d="$DST/$rel"
    [ -f "$s" ] || continue
    if ! cmp -s "$s" "$d"; then
        if [ -f "$d" ] && [ ! -f "$d.orig-muyu-tray" ]; then
            cp -a "$d" "$d.orig-muyu-tray"
        fi
        cp -f "$s" "$d"
        chmod 644 "$d"
        echo "muyu-tray-dnd: installed $rel"
    fi
done
exit 0
