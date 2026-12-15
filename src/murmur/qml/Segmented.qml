import QtQuick

Item {
    id: seg
    property var options: []
    // what the choice is about, for screen readers
    property string label: ""
    property int current: 0
    property int pad: 26
    signal chosen(int index)
    activeFocusOnTab: true
    Accessible.role: Accessible.ComboBox
    Accessible.name: (label ? label + ", " : "") + (options[current] || "")
    Accessible.onIncreaseAction: chosen(Math.min(options.length - 1, current + 1))
    Accessible.onDecreaseAction: chosen(Math.max(0, current - 1))
    Keys.onLeftPressed: chosen(Math.max(0, current - 1))
    Keys.onRightPressed: chosen(Math.min(options.length - 1, current + 1))
    width: row.width + 6
    height: 32

    Rectangle { anchors.fill: parent; radius: height / 2; color: "#18151f"; border.color: seg.activeFocus ? Theme.lamp : Theme.rim }
    Rectangle {
        id: thumb
        readonly property Item target: row.children[seg.current] || null
        x: target ? target.x + 3 : 3
        width: target ? target.width : 0
        y: 3; height: parent.height - 6
        radius: height / 2
        color: "#3d3031"
        border.color: Qt.rgba(244 / 255, 183 / 255, 126 / 255, 0.8)
        Behavior on x { enabled: Theme.motion; NumberAnimation { duration: Theme.medium; easing.type: Easing.OutCubic } }
        Behavior on width { enabled: Theme.motion; NumberAnimation { duration: Theme.medium; easing.type: Easing.OutCubic } }
    }
    Row {
        id: row
        x: 3; y: 3
        Repeater {
            model: seg.options
            Item {
                width: label.implicitWidth + seg.pad
                height: seg.height - 6
                Text {
                    id: label
                    anchors.centerIn: parent
                    text: modelData
                    color: index === seg.current ? "#ffca94" : hit.containsMouse ? "#c7c0d2" : Theme.muted
                    font.family: Theme.sans
                    font.pixelSize: 13
                    font.weight: index === seg.current ? Font.Medium : Font.Normal
                    Behavior on color { ColorAnimation { duration: Theme.fast } }
                }
                MouseArea {
                    id: hit
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: seg.chosen(index)
                }
            }
        }
    }
}
