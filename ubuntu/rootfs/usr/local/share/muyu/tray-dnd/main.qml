/*
    SPDX-FileCopyrightText: 2011 Marco Martin <mart@kde.org>
    SPDX-FileCopyrightText: 2020 Konrad Materka <materka@gmail.com>

    SPDX-License-Identifier: LGPL-2.0-or-later
*/

import QtQuick 2.5
import QtQuick.Layouts 1.1
import QtQuick.Window 2.15
import org.kde.plasma.core 2.1 as PlasmaCore
import org.kde.plasma.plasmoid 2.0
import org.kde.draganddrop 2.0 as DnD
import org.kde.kirigami 2.5 as Kirigami // For Settings.tabletMode

import "items"

MouseArea {
    id: root

    readonly property bool vertical: Plasmoid.formFactor === PlasmaCore.Types.Vertical

    Layout.minimumWidth: vertical ? PlasmaCore.Units.iconSizes.small : mainLayout.implicitWidth + PlasmaCore.Units.smallSpacing
    Layout.minimumHeight: vertical ? mainLayout.implicitHeight + PlasmaCore.Units.smallSpacing : PlasmaCore.Units.iconSizes.small

    LayoutMirroring.enabled: !vertical && Qt.application.layoutDirection === Qt.RightToLeft
    LayoutMirroring.childrenInherit: true

    readonly property alias systemTrayState: systemTrayState
    readonly property alias itemSize: tasksGrid.itemSize
    readonly property alias visibleLayout: tasksGrid
    readonly property alias hiddenLayout: expandedRepresentation.hiddenLayout
    readonly property bool oneRowOrColumn: tasksGrid.rowsOrColumns === 1

    // ===== muyu: custom tray icon order + drag & drop (visible <-> hidden) =====
    // Order/visibility is driven by two id lists kept in sync with the Plasma
    // configuration (in memory) and a small helper daemon (persisted JSON), so
    // the user can reorder icons by dragging and drag icons in/out of the
    // hidden area like on Windows.
    property bool trayShowAll: Plasmoid.configuration.showAllItems === true
    property var trayShownOrder: []
    property var trayHiddenOrder: []
    property int trayMirrorVersion: 0

    readonly property alias hiddenList: trayHiddenList

    ListModel {
        id: trayVisibleList
    }

    ListModel {
        id: trayHiddenList
    }

    property var trayDragItem: null
    property string trayDragMode: "" // "visible" | "hidden"
    property bool trayDragOut: false
    property int trayDragTarget: -1
    property point trayDragGhostPos: Qt.point(0, 0)
    property rect trayDragCellRect: Qt.rect(0, 0, 0, 0)
    property int trayLoadAttempts: 0

    onTrayShownOrderChanged: trayRefreshTimer.restart()
    onTrayHiddenOrderChanged: trayRefreshTimer.restart()
    onTrayShowAllChanged: trayRefreshTimer.restart()

    Component.onCompleted: {
        root.trayShownOrder = trayStringList(Plasmoid.configuration.shownItems);
        root.trayHiddenOrder = trayStringList(Plasmoid.configuration.hiddenItems);
        root.refreshTrayModels();
        root.trayLoadOrder();
    }

    function trayStringList(v) {
        var out = [];
        if (!v) {
            return out;
        }
        for (var i = 0; i < v.length; i++) {
            out.push(String(v[i]));
        }
        return out;
    }

    function trayItemActive(id, st) {
        if (root.trayShowAll) {
            return true;
        }
        if (root.trayShownOrder.indexOf(id) !== -1) {
            return true;
        }
        if (root.trayHiddenOrder.indexOf(id) !== -1) {
            return false;
        }
        return st !== PlasmaCore.Types.PassiveStatus;
    }

    function trayMirrorById(id) {
        // touch trayMirrorVersion so bindings re-evaluate when the mirror changes
        var version = root.trayMirrorVersion;
        if (version < 0) {
            return null;
        }
        for (var i = 0; i < trayMirror.count; i++) {
            var o = trayMirror.objectAt(i);
            if (o && o.itemId === id) {
                return o;
            }
        }
        return null;
    }

    function trayListIds(listModel) {
        var out = [];
        for (var i = 0; i < listModel.count; i++) {
            out.push(listModel.get(i).itemId);
        }
        return out;
    }

    function syncTrayList(listModel, desired) {
        var i;
        var j;
        // drop entries that are no longer wanted
        for (i = listModel.count - 1; i >= 0; i--) {
            var curId = listModel.get(i).itemId;
            var wanted = false;
            for (j = 0; j < desired.length; j++) {
                if (desired[j].itemId === curId) {
                    wanted = true;
                    break;
                }
            }
            if (!wanted) {
                listModel.remove(i);
            }
        }
        // append new entries at the end
        for (j = 0; j < desired.length; j++) {
            var wantId = desired[j].itemId;
            var found = false;
            for (i = 0; i < listModel.count; i++) {
                if (listModel.get(i).itemId === wantId) {
                    found = true;
                    break;
                }
            }
            if (!found) {
                listModel.append({"itemId": wantId});
            }
        }
        // move entries into the requested order
        for (j = 0; j < desired.length; j++) {
            var id = desired[j].itemId;
            var from = -1;
            for (i = j; i < listModel.count; i++) {
                if (listModel.get(i).itemId === id) {
                    from = i;
                    break;
                }
            }
            if (from > j) {
                listModel.move(from, j, 1);
            }
        }
    }

    function refreshTrayModels() {
        var vis = [];
        var hid = [];
        var shown = root.trayShownOrder;
        var hidden = root.trayHiddenOrder;
        for (var i = 0; i < trayMirror.count; i++) {
            var o = trayMirror.objectAt(i);
            if (!o) {
                continue;
            }
            if (o.isActive) {
                vis.push(o);
            } else if (o.isPassive) {
                hid.push(o);
            }
        }
        function byOrder(order) {
            return function(a, b) {
                var ia = order.indexOf(a.itemId);
                var ib = order.indexOf(b.itemId);
                if (ia === -1) {
                    ia = 100000 + a.row;
                }
                if (ib === -1) {
                    ib = 100000 + b.row;
                }
                return ia - ib;
            };
        }
        vis.sort(byOrder(shown));
        hid.sort(byOrder(hidden));
        syncTrayList(trayVisibleList, vis);
        syncTrayList(trayHiddenList, hid);
    }

    function traySetOrder(shown, hidden, persist) {
        root.trayShownOrder = shown;
        root.trayHiddenOrder = hidden;
        root.refreshTrayModels();
        // keep Plasma's own config in sync in memory so the tray settings
        // dialog shows the same visibility state
        try {
            Plasmoid.configuration.shownItems = shown;
            Plasmoid.configuration.hiddenItems = hidden;
        } catch (e) {
            console.warn("muyu-tray: config write failed", e);
        }
        if (persist !== false) {
            root.trayPersist(shown, hidden);
        }
    }

    function trayPersist(shown, hidden) {
        try {
            var xhr = new XMLHttpRequest();
            xhr.open("POST", "http://127.0.0.1:38765/order", true);
            xhr.setRequestHeader("Content-Type", "application/json");
            xhr.send(JSON.stringify({"shown": shown, "hidden": hidden}));
        } catch (e) {
            console.warn("muyu-tray: persist failed", e);
        }
    }

    function trayLoadOrder() {
        try {
            var xhr = new XMLHttpRequest();
            xhr.onreadystatechange = function() {
                if (xhr.readyState !== XMLHttpRequest.DONE) {
                    return;
                }
                if (xhr.status === 200) {
                    try {
                        var data = JSON.parse(xhr.responseText);
                        if (data && data.exists === true) {
                            root.traySetOrder(trayStringList(data.shown), trayStringList(data.hidden), false);
                        }
                    } catch (e) {
                        console.warn("muyu-tray: bad order json", e);
                    }
                } else if (root.trayLoadAttempts < 8) {
                    root.trayLoadAttempts += 1;
                    trayLoadRetry.restart();
                }
            };
            xhr.open("GET", "http://127.0.0.1:38765/order", true);
            xhr.send();
        } catch (e) {
            console.warn("muyu-tray: load failed", e);
        }
    }

    function beginTrayDrag(item) {
        root.trayDragItem = item;
        root.trayDragMode = item.inVisibleLayout ? "visible" : "hidden";
        root.trayDragOut = false;
        root.trayDragTarget = -1;
        root.trayDragGhostPos = Qt.point(0, 0);
        root.trayDragCellRect = Qt.rect(0, 0, 0, 0);
    }

    function updateTrayDrag(idx, out, winPt, cellRect) {
        root.trayDragTarget = idx;
        root.trayDragOut = out;
        root.trayDragGhostPos = winPt;
        if (cellRect) {
            root.trayDragCellRect = cellRect;
        }
    }

    function cancelTrayDrag() {
        root.trayDragItem = null;
        root.trayDragMode = "";
        root.trayDragOut = false;
        root.trayDragTarget = -1;
    }

    function trayCommit(vis, hid) {
        var oldShown = trayStringList(root.trayShownOrder);
        var oldHidden = trayStringList(root.trayHiddenOrder);
        var shown = vis.slice();
        for (var i = 0; i < oldShown.length; i++) {
            var id = oldShown[i];
            if (vis.indexOf(id) === -1 && hid.indexOf(id) === -1) {
                shown.push(id);
            }
        }
        var hidden = hid.slice();
        for (i = 0; i < oldHidden.length; i++) {
            var id2 = oldHidden[i];
            if (hid.indexOf(id2) === -1 && vis.indexOf(id2) === -1) {
                hidden.push(id2);
            }
        }
        root.traySetOrder(shown, hidden, true);
    }

    function finishTrayDrag() {
        var item = root.trayDragItem;
        var mode = root.trayDragMode;
        var out = root.trayDragOut;
        var target = root.trayDragTarget;
        root.cancelTrayDrag();
        if (!item) {
            return;
        }

        var vis = trayListIds(trayVisibleList);
        var hid = trayListIds(trayHiddenList);
        var id = item.itemId;
        var changed = false;

        if (mode === "visible") {
            if (out) {
                var vi = vis.indexOf(id);
                if (vi !== -1) {
                    vis.splice(vi, 1);
                }
                var hi = hid.indexOf(id);
                if (hi !== -1) {
                    hid.splice(hi, 1);
                }
                hid.push(id);
                changed = true;
            } else {
                var from = vis.indexOf(id);
                if (from === -1) {
                    return;
                }
                if (target < 0) {
                    target = from;
                }
                if (target !== from) {
                    vis.splice(from, 1);
                    vis.splice(Math.min(target, vis.length), 0, id);
                    changed = true;
                }
            }
        } else if (mode === "hidden") {
            if (out) {
                var hfrom = hid.indexOf(id);
                if (hfrom !== -1) {
                    hid.splice(hfrom, 1);
                }
                var vj = vis.indexOf(id);
                if (vj !== -1) {
                    vis.splice(vj, 1);
                }
                vis.push(id);
                changed = true;
                systemTrayState.expanded = false;
            } else {
                var hf = hid.indexOf(id);
                if (hf === -1) {
                    return;
                }
                if (target < 0) {
                    target = hf;
                }
                if (target !== hf) {
                    hid.splice(hf, 1);
                    hid.splice(Math.min(target, hid.length), 0, id);
                    changed = true;
                }
            }
        }

        if (changed) {
            root.trayCommit(vis, hid);
        }
    }

    Instantiator {
        id: trayMirror

        model: Plasmoid.nativeInterface.systemTrayModel

        delegate: QtObject {
            readonly property int row: index
            readonly property string itemId: model.itemId !== undefined && model.itemId !== null ? String(model.itemId) : ""
            readonly property string itemType: model.itemType !== undefined ? model.itemType : ""
            readonly property bool hasApplet: model.hasApplet === true
            readonly property var applet: model.applet !== undefined ? model.applet : null
            // Lower-case mirrors of the C++ model roles (QML forbids upper-case
            // property names); items/StatusNotifierItem.qml reads these.
            readonly property var service: model.Service !== undefined ? model.Service : null
            readonly property string notifierId: model.Id !== undefined && model.Id !== null ? String(model.Id) : ""
            readonly property string notifierTitle: model.Title !== undefined && model.Title !== null ? String(model.Title) : ""
            readonly property string toolTipTitle: model.ToolTipTitle !== undefined && model.ToolTipTitle !== null ? String(model.ToolTipTitle) : ""
            readonly property string toolTipSubTitle: model.ToolTipSubTitle !== undefined && model.ToolTipSubTitle !== null ? String(model.ToolTipSubTitle) : ""
            readonly property var icon: model.Icon !== undefined ? model.Icon : null
            readonly property string iconName: model.IconName !== undefined && model.IconName !== null ? String(model.IconName) : ""
            readonly property var attentionIcon: model.AttentionIcon !== undefined ? model.AttentionIcon : null
            readonly property string attentionIconName: model.AttentionIconName !== undefined && model.AttentionIconName !== null ? String(model.AttentionIconName) : ""
            readonly property int status: model.status !== undefined ? model.status : PlasmaCore.Types.UnknownStatus
            readonly property int effectiveStatus: model.effectiveStatus !== undefined ? model.effectiveStatus : status
            readonly property bool isHiddenItem: status === PlasmaCore.Types.HiddenStatus || (itemType === "Plasmoid" && !hasApplet)
            readonly property bool isActive: !isHiddenItem && root.trayItemActive(itemId, status)
            readonly property bool isPassive: !isHiddenItem && !isActive

            onIsActiveChanged: trayRefreshTimer.restart()
            onIsPassiveChanged: trayRefreshTimer.restart()
        }

        onObjectAdded: {
            root.trayMirrorVersion += 1;
            trayRefreshTimer.restart();
        }
        onObjectRemoved: {
            root.trayMirrorVersion += 1;
            trayRefreshTimer.restart();
        }
    }

    Timer {
        id: trayRefreshTimer
        interval: 50
        repeat: false
        onTriggered: root.refreshTrayModels()
    }

    Timer {
        id: trayLoadRetry
        interval: 1500
        repeat: false
        onTriggered: root.trayLoadOrder()
    }

    Rectangle {
        id: trayDropHighlight
        visible: root.trayDragMode === "visible" && root.trayDragItem !== null && !root.trayDragOut && root.trayDragTarget >= 0
        x: root.trayDragCellRect.x
        y: root.trayDragCellRect.y
        width: root.trayDragCellRect.width
        height: root.trayDragCellRect.height
        radius: 6
        color: Qt.rgba(0.24, 0.68, 0.91, 0.30)
        border.width: 2
        border.color: "#3daee9"
        z: 500
    }

    TrayDragGhost {
        id: trayDragGhost
        visible: root.trayDragMode === "visible" && root.trayDragItem !== null
        item: root.trayDragItem
        hint: "松手隐藏到托盘"
        hintVisible: root.trayDragOut
        x: root.trayDragGhostPos.x - width / 2
        y: root.trayDragGhostPos.y - height / 2
        z: 600
    }

    onWheel: {
        // Don't propagate unhandled wheel events
        wheel.accepted = true;
    }

    SystemTrayState {
        id: systemTrayState
    }

    //being there forces the items to fully load, and they will be reparented in the popup one by one, this item is *never* visible
    Item {
        id: preloadedStorage
        visible: false
    }

    CurrentItemHighLight {
        location: Plasmoid.location
        parent: root
    }

    DnD.DropArea {
        anchors.fill: parent

        preventStealing: true

        /** Extracts the name of the system tray applet in the drag data if present
         * otherwise returns null*/
        function systemTrayAppletName(event) {
            if (event.mimeData.formats.indexOf("text/x-plasmoidservicename") < 0) {
                return null;
            }
            const plasmoidId = event.mimeData.getDataAsByteArray("text/x-plasmoidservicename");

            if (!Plasmoid.nativeInterface.isSystemTrayApplet(plasmoidId)) {
                return null;
            }
            return plasmoidId;
        }

        onDragEnter: {
            if (!systemTrayAppletName(event)) {
                event.ignore();
            }
        }

        onDrop: {
            const plasmoidId = systemTrayAppletName(event);
            if (!plasmoidId) {
                event.ignore();
                return;
            }

            if (Plasmoid.configuration.extraItems.indexOf(plasmoidId) < 0) {
                const extraItems = Plasmoid.configuration.extraItems;
                extraItems.push(plasmoidId);
                Plasmoid.configuration.extraItems = extraItems;
            }
        }
    }

    //Main Layout
    GridLayout {
        id: mainLayout

        rowSpacing: 0
        columnSpacing: 0
        anchors.fill: parent

        flow: vertical ? GridLayout.TopToBottom : GridLayout.LeftToRight

        GridView {
            id: tasksGrid

            Layout.alignment: Qt.AlignCenter

            interactive: false //disable features we don't need
            flow: vertical ? GridView.LeftToRight : GridView.TopToBottom

            // The icon size to display when not using the auto-scaling setting
            readonly property int smallIconSize: PlasmaCore.Units.iconSizes.smallMedium

            // Automatically use autoSize setting when in tablet mode, if it's
            // not already being used
            readonly property bool autoSize: Plasmoid.configuration.scaleIconsToFit || Kirigami.Settings.tabletMode

            readonly property int gridThickness: root.vertical ? root.width : root.height
            // Should change to 2 rows/columns on a 56px panel (in standard DPI)
            readonly property int rowsOrColumns: autoSize ? 1 : Math.max(1, Math.min(count, Math.floor(gridThickness / (smallIconSize + PlasmaCore.Units.smallSpacing))))

            // Add margins only if the panel is larger than a small icon (to avoid large gaps between tiny icons)
            readonly property int cellSpacing: PlasmaCore.Units.smallSpacing * (Kirigami.Settings.tabletMode ? 6 : Plasmoid.configuration.iconSpacing)
            readonly property int smallSizeCellLength: gridThickness < smallIconSize ? smallIconSize : smallIconSize + cellSpacing

            cellHeight: {
                if (root.vertical) {
                    return autoSize ? itemSize + (gridThickness < itemSize ? 0 : cellSpacing) : smallSizeCellLength
                } else {
                    return autoSize ? root.height : Math.floor(root.height / rowsOrColumns)
                }
            }
            cellWidth: {
                if (root.vertical) {
                    return autoSize ? root.width : Math.floor(root.width / rowsOrColumns)
                } else {
                    return autoSize ? itemSize + (gridThickness < itemSize ? 0 : cellSpacing) : smallSizeCellLength
                }
            }

            //depending on the form factor, we are calculating only one dimension, second is always the same as root/parent
            implicitHeight: root.vertical ? cellHeight * Math.ceil(count / rowsOrColumns) : root.height
            implicitWidth: !root.vertical ? cellWidth * Math.ceil(count / rowsOrColumns) : root.width

            readonly property int itemSize: {
                if (autoSize) {
                    // muyu: never derive the icon size from root.width. root.width is
                    // mainLayout.implicitWidth, which depends on cellWidth (and thus
                    // itemSize): a zero initial width would latch the tray into tiny
                    // icons. Panel thickness (gridThickness) is stable.
                    return PlasmaCore.Units.roundToIconSize(Math.min(gridThickness / rowsOrColumns, PlasmaCore.Units.iconSizes.enormous))
                } else {
                    return smallIconSize
                }
            }

            // muyu: ordered list model built from the mirror above (drag & drop order)
            model: trayVisibleList

            delegate: ItemLoader {
                id: delegate
                itemModel: root.trayMirrorById(model.itemId)
                // We need to recalculate the stacking order of the z values due to how keyboard navigation works
                // the tab order depends exclusively from this, so we redo it as the position in the list
                // ensuring tab navigation focuses the expected items
                Component.onCompleted: {
                    let item = tasksGrid.itemAtIndex(index - 1);
                    if (item) {
                        Plasmoid.nativeInterface.stackItemBefore(delegate, item)
                    } else {
                        item = tasksGrid.itemAtIndex(index + 1);
                    }
                    if (item) {
                        Plasmoid.nativeInterface.stackItemAfter(delegate, item)
                    }
                }
            }

            add: Transition {
                enabled: itemSize > 0

                NumberAnimation {
                    property: "scale"
                    from: 0
                    to: 1
                    easing.type: Easing.InOutQuad
                    duration: PlasmaCore.Units.longDuration
                }
            }

            displaced: Transition {
                //ensure scale value returns to 1.0
                //https://doc.qt.io/qt-5/qml-qtquick-viewtransition.html#handling-interrupted-animations
                NumberAnimation {
                    property: "scale"
                    to: 1
                    easing.type: Easing.InOutQuad
                    duration: PlasmaCore.Units.longDuration
                }
            }

            move: Transition {
                NumberAnimation {
                    properties: "x,y"
                    easing.type: Easing.InOutQuad
                    duration: PlasmaCore.Units.longDuration
                }
            }
        }

        ExpanderArrow {
            id: expander
            Layout.fillWidth: vertical
            Layout.fillHeight: !vertical
            Layout.alignment: vertical ? Qt.AlignVCenter : Qt.AlignHCenter
            iconSize: tasksGrid.itemSize
            visible: root.hiddenLayout.itemCount > 0
        }
    }

    Timer {
        id: expandedSync
        interval: 100
        onTriggered: systemTrayState.expanded = dialog.visible;
    }

    //Main popup
    PlasmaCore.Dialog {
        id: dialog
        objectName: "popupWindow"
        visualParent: root
        flags: Qt.WindowStaysOnTopHint
        location: Plasmoid.location
        hideOnWindowDeactivate: !Plasmoid.configuration.pin
        visible: systemTrayState.expanded
        // visualParent: implicitly set to parent
        backgroundHints: (Plasmoid.containmentDisplayHints & PlasmaCore.Types.DesktopFullyCovered) ? PlasmaCore.Dialog.SolidBackground : PlasmaCore.Dialog.StandardBackground
        type: PlasmaCore.Dialog.AppletPopup
        appletInterface: Plasmoid.self

        onVisibleChanged: {
            if (!visible) {
                expandedSync.restart();
            } else {
                if (expandedRepresentation.plasmoidContainer.visible) {
                    expandedRepresentation.plasmoidContainer.forceActiveFocus();
                } else if (expandedRepresentation.hiddenLayout.visible) {
                    expandedRepresentation.hiddenLayout.forceActiveFocus();
                }
            }
        }
        mainItem: ExpandedRepresentation {
            id: expandedRepresentation

            Keys.onEscapePressed: {
                systemTrayState.expanded = false
            }

            // Draws a line between the applet dialog and the panel
            PlasmaCore.SvgItem {
                // Only draw for popups of panel applets, not desktop applets
                visible: [PlasmaCore.Types.TopEdge, PlasmaCore.Types.LeftEdge, PlasmaCore.Types.RightEdge, PlasmaCore.Types.BottomEdge]
                    .includes(Plasmoid.location)
                anchors {
                    top: Plasmoid.location === PlasmaCore.Types.BottomEdge ? undefined : parent.top
                    left: Plasmoid.location === PlasmaCore.Types.RightEdge ? undefined : parent.left
                    right: Plasmoid.location === PlasmaCore.Types.LeftEdge ? undefined : parent.right
                    bottom: Plasmoid.location === PlasmaCore.Types.TopEdge ? undefined : parent.bottom
                    topMargin: Plasmoid.location === PlasmaCore.Types.BottomEdge ? undefined : -dialog.margins.top
                    leftMargin: Plasmoid.location === PlasmaCore.Types.RightEdge ? undefined : -dialog.margins.left
                    rightMargin: Plasmoid.location === PlasmaCore.Types.LeftEdge ? undefined : -dialog.margins.right
                    bottomMargin: Plasmoid.location === PlasmaCore.Types.TopEdge ? undefined : -dialog.margins.bottom
                }
                height: (Plasmoid.location === PlasmaCore.Types.TopEdge || Plasmoid.location === PlasmaCore.Types.BottomEdge) ? PlasmaCore.Units.devicePixelRatio : undefined
                width: (Plasmoid.location === PlasmaCore.Types.LeftEdge || Plasmoid.location === PlasmaCore.Types.RightEdge) ? PlasmaCore.Units.devicePixelRatio : undefined
                z: 999 /* Draw the line on top of the applet */
                elementId: (Plasmoid.location === PlasmaCore.Types.TopEdge || Plasmoid.location === PlasmaCore.Types.BottomEdge) ? "horizontal-line" : "vertical-line"
                svg: PlasmaCore.Svg {
                    imagePath: "widgets/line"
                }
            }

            LayoutMirroring.enabled: Qt.application.layoutDirection === Qt.RightToLeft
            LayoutMirroring.childrenInherit: true
        }
    }
}
