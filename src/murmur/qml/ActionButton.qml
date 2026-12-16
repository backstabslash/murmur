import QtQuick
import QtQuick.Controls.Basic

Button {
    id: action
    property string glyph: ""
    property bool primary: false
    property bool compact: false
    implicitHeight: 40
    horizontalPadding: compact ? 9 : 12
    hoverEnabled: true
    opacity: enabled ? 1 : 0.5
    contentItem: Row {
        spacing: action.compact ? 5 : 7
        Icon {
            visible: action.glyph !== ""
            name: action.glyph
            scale: action.compact ? 0.85 : 1
            anchors.verticalCenter: parent.verticalCenter
            color: action.primary ? Theme.ink : Theme.lamp
        }
        Text {
            anchors.verticalCenter: parent.verticalCenter
            text: action.text
            color: action.primary ? Theme.ink : action.hovered ? Theme.paper : "#cac3d3"
            font.family: Theme.sans
            font.pixelSize: action.compact ? 14 : 15
            font.variableAxes: Theme.labelAxes
        }
    }
    background: Rectangle {
        anchors.fill: parent
        anchors.topMargin: action.compact ? 6 : 0
        anchors.bottomMargin: anchors.topMargin
        radius: action.compact ? 6 : 9
        color: action.primary ? (action.hovered ? "#ffd4a6" : Theme.lamp)
                              : action.down ? Theme.haze : action.hovered ? Qt.alpha(Theme.paper, 0.06) : "transparent"
        border.color: action.visualFocus ? Theme.paper : "transparent"
        Behavior on color { ColorAnimation { duration: Theme.fast } }
    }
}
