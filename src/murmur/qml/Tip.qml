import QtQuick
import QtQuick.Controls

// The stock tooltip takes the desktop palette; this one matches murmur in every page color
ToolTip {
    id: tip
    padding: 8
    leftPadding: 11
    rightPadding: 11
    contentItem: Text {
        text: tip.text
        color: Theme.paper
        font.family: Theme.sans
        font.variableAxes: Theme.labelAxes
        font.pixelSize: 13
        wrapMode: Text.Wrap
    }
    background: Rectangle {
        color: Theme.haze
        radius: 8
        border.color: Theme.rimHover
    }
}
