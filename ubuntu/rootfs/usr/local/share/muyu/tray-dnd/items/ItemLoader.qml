/*
    SPDX-FileCopyrightText: 2020 Konrad Materka <materka@gmail.com>

    SPDX-License-Identifier: LGPL-2.0-or-later
*/

import QtQuick 2.0

Loader {
    id: itemLoader

    z: x+1 // always be above what it's on top of, even for x==0
    // muyu: the tray delegates use an ordered list of mirror objects
    // (see main.qml trayMirror); callers pass itemModel: modelData.
    property var itemModel: model
    onActiveFocusChanged: {
        if (activeFocus && item) {
            item.forceActiveFocus();
        }
    }

    source: {
        if (!itemModel) {
            return "";
        }
        if (itemModel.itemType === "Plasmoid" && itemModel.hasApplet) {
            return Qt.resolvedUrl("PlasmoidItem.qml")
        } else if (itemModel.itemType === "StatusNotifier") {
            return Qt.resolvedUrl("StatusNotifierItem.qml")
        }
        console.warn("SystemTray ItemLoader: Invalid state, cannot determine source!")
        return ""
    }
}
