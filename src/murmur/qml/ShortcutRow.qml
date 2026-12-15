import QtQuick

Item {
    id: row
    property var shortcut
    property bool recording: false
    property bool rejected: false
    width: parent ? parent.width : 280
    height: 58

    function startRecording() {
        row.recording = true
        row.rejected = false
        backend.blockShortcuts(true)
        catcher.forceActiveFocus()
    }

    function stopRecording() {
        recording = false
        backend.blockShortcuts(false)
    }

    Text {
        y: 2
        text: row.recording ? "Hold " + (Qt.platform.os === "windows" ? "Win" : "Meta") + ", Ctrl or Alt and press a key"
                            : row.shortcut.label
        color: row.recording ? Theme.lamp : Theme.paper
        font.family: Theme.sans
        font.variableAxes: Theme.labelAxes
        font.pixelSize: 13
    }
    Row {
        y: 26
        spacing: 5
        visible: !row.recording
        Repeater {
            model: row.shortcut.combo ? backend.keyText(row.shortcut.combo).split("+") : ["Not set"]
            Rectangle {
                height: 26
                width: Math.max(26, key.implicitWidth + 16)
                radius: 7
                color: Theme.haze
                border.color: Theme.rimHover
                Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 2; radius: 1; color: Qt.rgba(0, 0, 0, 0.35) }
                Text {
                    id: key
                    anchors.centerIn: parent
                    anchors.verticalCenterOffset: -1
                    text: modelData
                    color: Theme.paper
                    font.family: Theme.sans
                    font.pixelSize: 13
                    font.weight: Font.Medium
                }
            }
        }
    }
    Rectangle {
        y: 26
        visible: row.recording
        width: prompt.implicitWidth + 20; height: 26; radius: 7
        color: Qt.rgba(244 / 255, 183 / 255, 126 / 255, 0.1)
        border.color: Theme.lamp
        // only the border pulses, so the prompt stays readable
        SequentialAnimation on border.color {
            running: row.recording && Theme.motion; loops: Animation.Infinite
            ColorAnimation { to: Qt.rgba(244 / 255, 183 / 255, 126 / 255, 0.35); duration: 600; easing.type: Easing.InOutSine }
            ColorAnimation { to: Theme.lamp; duration: 600; easing.type: Easing.InOutSine }
        }
        Text {
            id: prompt
            anchors.centerIn: parent
            text: row.rejected ? "Can't use that key here. Try another" : "Backspace clears, Esc cancels"
            color: Theme.lamp
            font.family: Theme.sans
            font.variableAxes: Theme.labelAxes
            font.pixelSize: 13
        }
    }
    Text {
        anchors.right: parent.right
        y: 30
        text: row.recording ? "" : "Change"
        activeFocusOnTab: !row.recording
        font.underline: activeFocus
        Accessible.role: Accessible.Button
        Accessible.name: "Change shortcut for " + row.shortcut.label
        Accessible.onPressAction: row.startRecording()
        Keys.onReturnPressed: row.startRecording()
        Keys.onSpacePressed: row.startRecording()
        color: change.containsMouse ? Theme.lamp : Theme.muted
        font.family: Theme.sans
        font.variableAxes: Theme.labelAxes
        font.pixelSize: 13
        MouseArea {
            id: change
            anchors.fill: parent
            anchors.margins: -6
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: row.startRecording()
        }
    }
    Item {
        id: catcher
        Keys.onPressed: (ev) => {
            ev.accepted = true
            if (ev.key === Qt.Key_Escape) { row.stopRecording(); return }
            if ([Qt.Key_Shift, Qt.Key_Control, Qt.Key_Alt, Qt.Key_Meta, Qt.Key_Super_L, Qt.Key_Super_R, Qt.Key_AltGr].includes(ev.key))
                return
            const mods = ev.modifiers & (Qt.ShiftModifier | Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)
            if (!mods && (ev.key === Qt.Key_Backspace || ev.key === Qt.Key_Delete)) {
                backend.setShortcut(row.shortcut.id, 0)
                row.stopRecording()
                return
            }
            // a bare key or Shift+key would stop that key from typing in every app; F-keys are fine
            const fkey = ev.key >= Qt.Key_F1 && ev.key <= Qt.Key_F35
            if (!(mods & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)) && !fkey)
                return
            if (backend.setShortcut(row.shortcut.id, mods | ev.key))
                row.stopRecording()
            else
                row.rejected = true
        }
        Keys.onShortcutOverride: (ev) => ev.accepted = true
        onActiveFocusChanged: if (!activeFocus && row.recording) row.stopRecording()
    }
}
