import QtQuick

Item {
    id: card
    property var voice
    property bool selected: false
    property bool playing: false
    signal picked()
    activeFocusOnTab: true
    Accessible.role: Accessible.RadioButton
    Accessible.name: voice.name + ", " + voice.accent
    Accessible.checked: selected
    Accessible.onPressAction: picked()
    Keys.onSpacePressed: picked()
    Keys.onReturnPressed: picked()
    height: 76

    Rectangle {
        anchors.fill: face
        anchors.margins: -4
        radius: 20
        color: "transparent"
        border.color: Theme.lamp
        border.width: 1.5
        opacity: card.selected ? 0.55 : 0
        scale: card.selected ? 1 : 0.96
        Behavior on opacity { NumberAnimation { duration: Theme.medium } }
        Behavior on scale { NumberAnimation { duration: Theme.slow; easing.type: Easing.OutBack } }
    }
    Rectangle {
        id: face
        width: parent.width
        height: parent.height
        radius: 16
        y: area.containsMouse && !area.pressed ? -2 : 0
        scale: area.pressed ? 0.97 : 1
        color: card.selected ? Theme.haze : area.containsMouse ? "#25212f" : Theme.dusk
        border.color: card.activeFocus ? Theme.paper : area.containsMouse ? Theme.rimHover : Theme.rim
        border.width: 1
        Behavior on y { NumberAnimation { duration: Theme.medium; easing.type: Easing.OutCubic } }
        Behavior on scale { NumberAnimation { duration: Theme.fast } }
        Behavior on color { ColorAnimation { duration: Theme.fast } }

        Rectangle { x: 16; y: 1; width: parent.width - 32; height: 1; color: Qt.rgba(1, 1, 1, 0.05) }

        Sigil {
            id: sigil
            x: 12
            anchors.verticalCenter: parent.verticalCenter
            width: 46; height: 46
            points: card.voice.sigil
            lit: card.selected || card.playing
            pulse: Theme.motion && card.playing ? backend.level : 0
            RotationAnimation on rotation { running: Theme.motion && card.playing; from: 0; to: 360; duration: 9000; loops: Animation.Infinite }
        }
        Column {
            x: 66
            width: parent.width - 74
            anchors.verticalCenter: parent.verticalCenter
            spacing: 2
            Text {
                text: card.voice.name
                color: Theme.paper
                font.family: Theme.sans
                font.pixelSize: 16
                font.weight: Font.DemiBold
            }
            Text {
                text: card.voice.accent + " " + (card.voice.gender === "Female" ? "woman" : "man")
                width: parent.width
                elide: Text.ElideRight
                color: Theme.muted
                font.family: Theme.sans
                font.variableAxes: Theme.labelAxes
                font.pixelSize: 13
            }
        }
    }

    MouseArea {
        id: area
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: card.picked()
    }
}
