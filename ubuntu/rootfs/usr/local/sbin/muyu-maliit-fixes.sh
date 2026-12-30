#!/bin/bash
# 1) Enlarge Maliit's word ribbon (Chinese Pinyin candidate list) for the
#    3200x2136 panel: upstream 0.5*keyHeight makes candidate characters tiny
#    at scale=2.
# 2) Keep only essential StatusNotifier/system icons in the right-hand tray:
#    hide clipboard, input-method, notifications and device-notifier applets
#    (their Active status otherwise forces them into the panel, wasting space).
#    QQ (SNI), battery, Bluetooth, WiFi and volume stay visible.
# Idempotent: run from start-plasma on every boot.
set -u
QML_DIR=/usr/lib/aarch64-linux-gnu/maliit/keyboard2/qml
KBD="$QML_DIR/Keyboard.qml"
RIB="$QML_DIR/WordRibbon.qml"
PLASMOIDS=/usr/share/plasma/plasmoids
HIDE_MARK='// muyu: hide from panel to save space'

python3 - "$KBD" "$RIB" "$PLASMOIDS" "$HIDE_MARK" <<'PY'
import os, re, sys
kbd, rib, plasmoids, mark = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]

def patch(path, old, new):
    if not os.path.isfile(path):
        return False
    text = open(path, encoding="utf-8").read()
    if new in text or old not in text:
        return False
    bak = path + ".orig-muyu"
    if not os.path.exists(bak):
        open(bak, "w", encoding="utf-8").write(text)
    open(path, "w", encoding="utf-8").write(text.replace(old, new, 1))
    return True

def hide_status(path, plasmoid_line=False):
    if not os.path.isfile(path):
        return False
    text = open(path, encoding="utf-8").read()
    if mark in text:
        return False
    if plasmoid_line:
        new, n = re.subn(r'^(\s*)Plasmoid\.status:.*$',
                         r'\1Plasmoid.status: PlasmaCore.Types.HiddenStatus ' + mark,
                         text, flags=re.M)
    else:
        new, n = re.subn(r'^(\s*)status:\s*(?:Kirigami\.Settings\.[A-Za-z]+\s*\?\s*)?PlasmaCore\.Types\.(?:Active|Passive)Status(?:\s*:\s*PlasmaCore\.Types\.PassiveStatus)?',
                         r'\1status: PlasmaCore.Types.HiddenStatus ' + mark,
                         text, flags=re.M)
    if not n:
        return False
    bak = path + ".orig-muyu"
    if not os.path.exists(bak):
        open(bak, "w", encoding="utf-8").write(text)
    open(path, "w", encoding="utf-8").write(new)
    return True

changed = []
if patch(kbd, "height: visible ? keypad.keyHeight * 0.5 : 0",
              "height: visible ? keypad.keyHeight * 0.95 : 0"):
    changed.append("Keyboard.qml wordRibbon height")
if patch(rib, "font.pixelSize: parent.height - Device.top_margin * 4",
              "font.pixelSize: parent.height - Device.top_margin * 2"):
    changed.append("WordRibbon.qml candidate font")

tray_hides = [
    (plasmoids + "/org.kde.plasma.clipboard/contents/ui/clipboard.qml", True),
    (plasmoids + "/org.kde.plasma.manage-inputmethod/contents/ui/manage-inputmethod.qml", False),
    (plasmoids + "/org.kde.plasma.notifications/contents/ui/main.qml", True),
    (plasmoids + "/org.kde.plasma.devicenotifier/contents/ui/main.qml", True),
]
for path, is_plasmoid in tray_hides:
    if hide_status(path, is_plasmoid):
        changed.append(os.path.basename(os.path.dirname(os.path.dirname(path))) + " tray icon hidden")

if changed:
    print("muyu-maliit-fixes: " + ", ".join(changed))
PY
