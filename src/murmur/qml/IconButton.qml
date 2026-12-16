import QtQuick
import QtQuick.Controls

Item {
    id: button
    property alias icon: glyph.name
    property string tip: ""
    property bool accent: false
    // the reader deck follows the page color; the settings window stays dark
    property bool deck: false
    readonly property color idleInk: deck ? Theme.deckIcon : Theme.muted
    readonly property color hoverInk: deck ? Theme.deckText : Theme.paper
    readonly property color fill: deck ? Theme.deckLit : Theme.lamp
    readonly property color fillHover: deck ? Theme.deckLitHover : "#ffd4a6"
    readonly property color fillInk: deck ? Theme.deckLitInk : Theme.ink
    readonly property color overlay: deck ? Theme.deckHover : "white"
    readonly property alias hovered: area.containsMouse
    signal clicked()
    activeFocusOnTab: true
    Accessible.role: Accessible.Button
    Accessible.name: tip
    Accessible.onPressAction: clicked()
    Keys.onSpacePressed: clicked()
    Keys.onReturnPressed: clicked()
    Tip {
        text: button.tip
        visible: area.containsMouse && button.tip !== ""
        delay: 450
    }
    width: 44; height: 44

    Rectangle {
        anchors.fill: parent
        anchors.margins: -3
        radius: width / 2
        color: "transparent"
        border.color: button.hoverInk
        border.width: 2
        visible: button.activeFocus
    }
    Rectangle {
        anchors.fill: parent
        radius: width / 2
        color: button.accent ? (area.containsMouse ? button.fillHover : button.fill)
                             : Qt.alpha(button.overlay, area.pressed ? 0.12 : area.containsMouse ? 0.08 : 0)
        Behavior on color { ColorAnimation { duration: Theme.fast } }
    }
    Icon {
        id: glyph
        anchors.centerIn: parent
        color: button.accent ? button.fillInk : area.containsMouse ? button.hoverInk : button.idleInk
        scale: area.pressed ? 0.9 : 1
        Behavior on scale { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }
    }
    MouseArea {
        id: area
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: button.clicked()
    }
}
