/*
    SPDX-FileCopyrightText: 2016 Marco Martin <mart@kde.org>
    SPDX-FileCopyrightText: 2020 Konrad Materka <materka@gmail.com>
    SPDX-FileCopyrightText: 2020 Nate Graham <nate@kde.org>

    SPDX-License-Identifier: LGPL-2.0-or-later
*/

import QtQuick 2.2
import QtQuick.Layouts 1.1
import org.kde.plasma.plasmoid 2.0
import org.kde.plasma.core 2.0 as PlasmaCore
import org.kde.plasma.components 3.0 as PlasmaComponents3

PlasmaCore.ToolTipArea {
    id: abstractItem

    // muyu: hiddenTasks only exists in HiddenItemsView.qml's context; visible
    // tray delegates are created in main.qml, so reach the hidden grid via root.
    height: inVisibleLayout ? visibleLayout.cellHeight : (root.hiddenLayout ? root.hiddenLayout.cellHeight : PlasmaCore.Units.iconSizes.small)
    width: inVisibleLayout ? visibleLayout.cellWidth : (root.hiddenLayout ? root.hiddenLayout.cellWidth : PlasmaCore.Units.iconSizes.small)

    property var model: itemModel

    property string itemId
    property alias text: label.text
    property alias labelHeight: label.implicitHeight
    property alias iconContainer: iconContainer
    property int /*PlasmaCore.Types.ItemStatus*/ status: model.status || PlasmaCore.Types.UnknownStatus
    property int /*PlasmaCore.Types.ItemStatus*/ effectiveStatus: model.effectiveStatus || PlasmaCore.Types.UnknownStatus
    property bool effectivePressed: false
    // muyu: visibility comes from the ordered mirror model in main.qml
    readonly property bool inHiddenLayout: !!model && model.isPassive === true
    readonly property bool inVisibleLayout: !!model && model.isActive === true

    // muyu: drag & drop state (reorder + drag out to hide / show)
    property bool dragArmed: false
    property bool dragActive: false
    property bool dragClickGuard: false
    property real dragPressX: 0
    property real dragPressY: 0

    function dragGrid() {
        return inVisibleLayout ? tasksGrid : root.hiddenLayout;
    }

    function dragUpdate(mouse) {
        var g = dragGrid();
        if (!g) {
            return;
        }
        var pt = mapToItem(g, mouse.x, mouse.y);
        var margin = 14;
        var out = pt.x < -margin || pt.y < -margin || pt.x > g.width + margin || pt.y > g.height + margin;
        var idx = g.indexAt(pt.x, pt.y);
        if (idx < 0 && !out) {
            var cx = Math.max(1, Math.min(g.width - 2, pt.x));
            var cy = Math.max(1, Math.min(g.height - 2, pt.y));
            idx = g.indexAt(cx, cy);
        }
        var winPt = inVisibleLayout ? mapToItem(root, mouse.x, mouse.y) : mapToItem(popup, mouse.x, mouse.y);
        var rect = null;
        if (idx >= 0 && !out) {
            var cell = g.itemAtIndex(idx);
            if (cell) {
                var p = inVisibleLayout ? cell.mapToItem(root, 0, 0) : cell.mapToItem(popup, 0, 0);
                rect = Qt.rect(p.x, p.y, cell.width, cell.height);
            }
        }
        root.updateTrayDrag(idx, out, winPt, rect);
    }

    Timer {
        id: dragGuardTimer
        interval: 250
        onTriggered: abstractItem.dragClickGuard = false
    }

    // input agnostic way to trigger the main action
    signal activated(var pos)

    // proxy signals for MouseArea
    signal clicked(var mouse)
    signal pressed(var mouse)
    signal wheel(var wheel)
    signal contextMenu(var mouse)

    // Make sure the proper item manages the keyboard
    onActiveFocusChanged: {
        if (activeFocus) {
            iconContainer.forceActiveFocus();
        }
    }

    /* subclasses need to assign to this tooltip properties
    mainText:
    subText:
    */

    location: {
        if (inHiddenLayout) {
            if (LayoutMirroring.enabled && Plasmoid.location !== PlasmaCore.Types.RightEdge) {
                return PlasmaCore.Types.LeftEdge;
            } else if (Plasmoid.location !== PlasmaCore.Types.LeftEdge) {
                return PlasmaCore.Types.RightEdge;
            }
        }

        return Plasmoid.location;
    }

    PulseAnimation {
        targetItem: iconContainer
        running: (abstractItem.status === PlasmaCore.Types.NeedsAttentionStatus
                || abstractItem.status === PlasmaCore.Types.RequiresAttentionStatus)
            && PlasmaCore.Units.longDuration > 0
    }

    MouseArea {
        id: mouseArea
        propagateComposedEvents: true
        // muyu: always above the applet children so drag & drop receives every
        // pointer press (plasmoid applets have their own MouseArea otherwise).
        // Clicks/wheel/context menu are forwarded through the proxy signals.
        z: 1
        anchors.fill: abstractItem
        hoverEnabled: true
        drag.filterChildren: true
        // Necessary to make the whole delegate area forward all mouse events
        acceptedButtons: Qt.AllButtons
        // Using onPositionChanged instead of onEntered because changing the
        // index in a scrollable view also changes the view position.
        // onEntered will change the index while the items are scrolling,
        // making it harder to scroll.
        onPositionChanged: {
            if (inHiddenLayout) {
                root.hiddenLayout.currentIndex = index
            }
            if (abstractItem.dragActive) {
                abstractItem.dragUpdate(mouse)
            } else if (abstractItem.dragArmed && pressed) {
                var dx = mouse.x - abstractItem.dragPressX
                var dy = mouse.y - abstractItem.dragPressY
                if (Math.abs(dx) > 12 || Math.abs(dy) > 12) {
                    abstractItem.dragArmed = false
                    abstractItem.dragActive = true
                    abstractItem.dragClickGuard = true
                    root.beginTrayDrag(abstractItem)
                    abstractItem.dragUpdate(mouse)
                }
            }
        }
        onClicked: {
            if (abstractItem.dragClickGuard) {
                return
            }
            abstractItem.clicked(mouse)
        }
        onPressed: {
            if (inHiddenLayout) {
                root.hiddenLayout.currentIndex = index
            }
            abstractItem.hideImmediately()
            abstractItem.pressed(mouse)
            if (mouse.button === Qt.LeftButton) {
                abstractItem.dragArmed = true
                abstractItem.dragPressX = mouse.x
                abstractItem.dragPressY = mouse.y
            }
        }
        onReleased: {
            abstractItem.dragArmed = false
            if (abstractItem.dragActive) {
                abstractItem.dragActive = false
                abstractItem.dragUpdate(mouse)
                root.finishTrayDrag()
                dragGuardTimer.restart()
            }
        }
        onCanceled: {
            abstractItem.dragArmed = false
            if (abstractItem.dragActive) {
                abstractItem.dragActive = false
                root.cancelTrayDrag()
                dragGuardTimer.restart()
            }
        }
        onPressAndHold: if (mouse.button === Qt.LeftButton && !abstractItem.dragActive) {
            abstractItem.contextMenu(mouse)
        }
        onWheel: {
            abstractItem.wheel(wheel);
            //Don't accept the event in order to make the scrolling by mouse wheel working
            //for the parent scrollview this icon is in.
            wheel.accepted = false;
        }
    }

    ColumnLayout {
        anchors.fill: abstractItem
        spacing: 0

        FocusScope {
            id: iconContainer
            scale: (abstractItem.effectivePressed || mouseArea.containsPress) ? 0.8 : 1

            activeFocusOnTab: true
            Accessible.name: abstractItem.text
            Accessible.description: abstractItem.subText
            Accessible.role: Accessible.Button
            Accessible.onPressAction: abstractItem.activated(Plasmoid.nativeInterface.popupPosition(iconContainer, iconContainer.width/2, iconContainer.height/2));

            Behavior on scale {
                ScaleAnimator {
                    duration: PlasmaCore.Units.longDuration
                    easing.type: (effectivePressed || mouseArea.containsPress) ? Easing.OutCubic : Easing.InCubic
                }
            }

            Keys.onPressed: {
                switch (event.key) {
                    case Qt.Key_Space:
                    case Qt.Key_Enter:
                    case Qt.Key_Return:
                    case Qt.Key_Select:
                        abstractItem.activated(Qt.point(width/2, height/2));
                        break;
                    case Qt.Key_Menu:
                        abstractItem.contextMenu(null);
                        event.accepted = true;
                        break;
                }
            }

            property alias container: abstractItem
            property alias inVisibleLayout: abstractItem.inVisibleLayout
            readonly property int size: abstractItem.inVisibleLayout ? root.itemSize : PlasmaCore.Units.iconSizes.medium

            Layout.alignment: Qt.Bottom | Qt.AlignHCenter
            Layout.fillHeight: abstractItem.inHiddenLayout ? true : false
            implicitWidth: root.vertical && abstractItem.inVisibleLayout ? abstractItem.width : size
            implicitHeight: !root.vertical && abstractItem.inVisibleLayout ? abstractItem.height : size
            Layout.topMargin: abstractItem.inHiddenLayout ? Math.round(PlasmaCore.Units.smallSpacing * 1.5): 0
        }
        PlasmaComponents3.Label {
            id: label

            Layout.fillWidth: true
            Layout.fillHeight: abstractItem.inHiddenLayout ? true : false
            //! Minimum required height for all labels is used in order for all
            //! labels to be aligned properly at all items. At the same time this approach does not
            //! enforce labels with 3 lines at all cases so translations that require only one or two
            //! lines will always look consistent with no too much padding
            Layout.minimumHeight: abstractItem.inHiddenLayout ? (root.hiddenLayout ? root.hiddenLayout.minLabelHeight : 0) : 0
            Layout.leftMargin: abstractItem.inHiddenLayout ? PlasmaCore.Units.smallSpacing : 0
            Layout.rightMargin: abstractItem.inHiddenLayout ? PlasmaCore.Units.smallSpacing : 0
            Layout.bottomMargin: abstractItem.inHiddenLayout ? PlasmaCore.Units.smallSpacing : 0

            visible: abstractItem.inHiddenLayout

            verticalAlignment: Text.AlignTop
            horizontalAlignment: Text.AlignHCenter
            elide: Text.ElideRight
            wrapMode: Text.Wrap
            maximumLineCount: 3

            opacity: visible ? 1 : 0
            Behavior on opacity {
                NumberAnimation {
                    duration: PlasmaCore.Units.longDuration
                    easing.type: Easing.InOutQuad
                }
            }
        }
    }
}

