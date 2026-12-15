import QtQuick

// A slider with detents: ticks at every step, the knob snaps to them and glows while held
Item {
    id: dial
    property real from: 0
    property real to: 1
    property real stepSize: 0.1
    property real value: 0
    property int ticks: Math.round((to - from) / stepSize)
    property real mark: NaN
    signal moved(real value)
    signal released(real value)
    height: 30
    activeFocusOnTab: true
    Accessible.role: Accessible.Slider
    Accessible.onIncreaseAction: adjust(1)
    Accessible.onDecreaseAction: adjust(-1)
    function adjust(direction) {
        value = snap(frac + direction * stepSize / (to - from))
        moved(value)
        // a run of arrow presses settles into one release, so the speech restarts once
        settle.restart()
    }
    Timer { id: settle; interval: 450; onTriggered: dial.released(dial.value) }

    readonly property real frac: (value - from) / (to - from)
    function snap(f) { return Math.round((from + Math.max(0, Math.min(1, f)) * (to - from)) / stepSize) * stepSize }

    Rectangle {
        id: track
        anchors.verticalCenter: parent.verticalCenter
        width: parent.width; height: 4; radius: 2
        color: "#777089"
        Rectangle {
            width: knob.x + knob.width / 2
            height: parent.height; radius: 2
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0; color: Theme.ember }
                GradientStop { position: 1; color: Theme.lamp }
            }
        }
    }
    Repeater {
        model: dial.ticks + 1
        Rectangle {
            readonly property real f: index / dial.ticks
            x: f * (dial.width - 2)
            anchors.verticalCenter: parent.verticalCenter
            anchors.verticalCenterOffset: 9
            width: 2
            height: Math.abs(dial.from + f * (dial.to - dial.from) - dial.mark) < 1e-6 ? 7 : 3
            radius: 1
            color: f <= dial.frac + 1e-6 ? Qt.rgba(244 / 255, 183 / 255, 126 / 255, 0.6) : Qt.rgba(1, 1, 1, 0.35)
        }
    }
    Rectangle {
        id: knob
        width: 18; height: 18; radius: 9
        x: dial.frac * (dial.width - width)
        anchors.verticalCenter: parent.verticalCenter
        color: Theme.paper
        border.color: Theme.lamp
        border.width: 2
        scale: drag.pressed ? 1.15 : hover.containsMouse ? 1.06 : 1
        Behavior on x { enabled: !drag.pressed; NumberAnimation { duration: Theme.medium; easing.type: Easing.OutCubic } }
        Behavior on scale { NumberAnimation { duration: Theme.fast } }
        Rectangle {
            anchors.centerIn: parent
            width: 34; height: 34; radius: 17
            z: -1
            color: Theme.lamp
            opacity: drag.pressed ? 0.18 : 0
            Behavior on opacity { NumberAnimation { duration: Theme.fast } }
        }
        Rectangle {
            anchors.centerIn: parent
            width: 28; height: 28; radius: 14
            color: "transparent"
            border.color: Theme.paper
            border.width: 2
            visible: dial.activeFocus
        }
    }
    MouseArea {
        id: hover
        anchors.fill: parent
        anchors.margins: -6
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
    }
    MouseArea {
        id: drag
        anchors.fill: parent
        anchors.margins: -6
        cursorShape: Qt.PointingHandCursor
        function update(m) {
            const v = dial.snap((m.x - 6 - 9) / (dial.width - 18))
            if (Math.abs(v - dial.value) > 1e-6) { dial.value = v; dial.moved(v) }
        }
        onPressed: (m) => { dial.forceActiveFocus(); update(m) }
        onPositionChanged: (m) => update(m)
        onReleased: dial.released(dial.value)
    }
    Keys.onLeftPressed: adjust(-1)
    Keys.onRightPressed: adjust(1)
}
