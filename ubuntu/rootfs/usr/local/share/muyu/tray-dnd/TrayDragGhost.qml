/*
    SPDX-FileCopyrightText: 2026 muyu contributors
    SPDX-License-Identifier: LGPL-2.0-or-later

    Floating icon shown while dragging a system tray item
    (reorder / drag to hidden area / drag out of hidden area).
*/

import QtQuick 2.15
import org.kde.plasma.core 2.1 as PlasmaCore

Item {
    id: ghost

    // mirror object of the dragged tray item (see main.qml trayMirror)
    property var item: null
    property string hint: ""
    property bool hintVisible: false

    readonly property string iconSource: {
        if (!item) {
            return "";
        }
        if (item.itemType === "StatusNotifier") {
            return item.icon || item.iconName || "";
        }
        if (item.applet) {
            return item.applet.icon || "";
        }
        return "";
    }

    width: 52
    height: 52

    Rectangle {
        id: plate
        anchors.fill: parent
        radius: 14
        color: Qt.rgba(0.16, 0.18, 0.21, 0.92)
        border.width: 2
        border.color: Qt.rgba(0.24, 0.68, 0.91, 0.9)
        scale: ghost.hintVisible ? 0.86 : 1.0
        Behavior on scale {
            NumberAnimation { duration: 120 }
        }

        PlasmaCore.IconItem {
            anchors.centerIn: parent
            width: 30
            height: 30
            source: ghost.iconSource
            active: true
        }
    }

    Rectangle {
        visible: ghost.hintVisible
        anchors.top: plate.bottom
        anchors.topMargin: 6
        anchors.horizontalCenter: plate.horizontalCenter
        width: hintLabel.implicitWidth + 18
        height: hintLabel.implicitHeight + 10
        radius: height / 2
        color: Qt.rgba(0.16, 0.18, 0.21, 0.92)
        border.width: 1
        border.color: Qt.rgba(1, 1, 1, 0.25)

        Text {
            id: hintLabel
            anchors.centerIn: parent
            text: ghost.hint
            color: "#ffffff"
            font.pixelSize: 14
            font.bold: true
        }
    }
}
