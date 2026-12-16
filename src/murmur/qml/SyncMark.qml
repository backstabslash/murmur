import QtQuick

// The cloud in sync's colour: lamp when synced, breathing while syncing, ember after a failure
Row {
    id: mark
    property bool label: false
    readonly property bool on: backend.syncConfig.bucket !== ""
    readonly property color tint: !on ? Theme.spent : backend.syncError && !backend.syncing ? Theme.ember : Theme.lamp
    spacing: 6
    Icon {
        id: cloud
        anchors.verticalCenter: parent.verticalCenter
        name: "cloud"
        color: mark.tint
        Behavior on color { ColorAnimation { duration: Theme.medium } }
        SequentialAnimation on opacity {
            running: backend.syncing && Theme.motion
            loops: Animation.Infinite
            onStopped: cloud.opacity = 1
            NumberAnimation { to: 0.35; duration: 700; easing.type: Easing.InOutSine }
            NumberAnimation { to: 1; duration: 700; easing.type: Easing.InOutSine }
        }
    }
    Text {
        visible: mark.label
        anchors.verticalCenter: parent.verticalCenter
        text: !mark.on ? "Off" : backend.syncing ? "Syncing" : backend.syncError ? "Failed" : "On"
        color: mark.tint
        font.family: Theme.sans
        font.variableAxes: Theme.labelAxes
        font.pixelSize: 14
    }
}
