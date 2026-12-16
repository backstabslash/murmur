import QtQuick
import QtQuick.Controls.Basic

Item {
    id: library
    signal addRequested()
    signal editRequested(var item)
    readonly property bool saved: section.current === 0
    function showSaved() { section.current = 0 }
    function edit(item) {
        editRequested(backend.saved.find(row => row.id === item.id) || item)
    }

    Segmented {
        id: section
        options: ["Saved", "Recent"]
        label: "Library"
        height: 38
        onChosen: i => current = i
    }
    ActionButton {
        id: headerAction
        property bool confirming: false
        anchors.right: parent.right
        text: library.saved ? "Add reading" : !confirming ? "Clear history"
            : backend.history.length === 1 ? "Clear 1 reading?" : "Clear " + backend.history.length + " readings?"
        glyph: library.saved ? "bookmark" : ""
        primary: confirming && !library.saved
        visible: library.saved || backend.history.length > 0
        onClicked: {
            if (library.saved) {
                library.addRequested()
            } else if (confirming) {
                confirming = false
                backend.clearHistory()
            } else {
                confirming = true
                disarm.restart()
            }
        }
        onActiveFocusChanged: if (!activeFocus) confirming = false
        Timer { id: disarm; interval: 4000; onTriggered: headerAction.confirming = false }
        Connections { target: library; function onSavedChanged() { headerAction.confirming = false } }
    }
    Text {
        y: 52
        width: parent.width
        textFormat: Text.PlainText
        text: backend.libraryError || (library.saved ? "Available offline on this device."
            : backend.keepHistory ? "The last ten readings are stored on this device." : "Recent readings disappear when murmur quits.")
        font.family: Theme.sans
        font.variableAxes: Theme.labelAxes
        font.pixelSize: 14
        color: backend.libraryError ? Theme.ember : Theme.muted
        elide: Text.ElideRight
    }
    ActionButton {
        y: 80
        visible: !!backend.currentKey
        readonly property var existing: backend.saved.find(row => row.id === backend.currentKey)
        text: existing ? "Edit current reading" : "Save current reading"
        glyph: "bookmark"
        compact: true
        onClicked: library.edit({ id: backend.currentKey, source: backend.currentSource, title: backend.text.slice(0,120).split("\n")[0] })
    }
    ListView {
        id: list
        anchors.fill: parent
        anchors.topMargin: backend.currentKey ? 126 : 86
        anchors.bottomMargin: library.saved ? 22 : 68
        spacing: 8
        clip: true
        model: library.saved ? backend.saved : backend.history
        ScrollBar.vertical: ScrollBar {}
        Text {
            anchors.centerIn: parent
            visible: !list.count
            text: library.saved ? "Add a link or file to listen later." : "Your recent readings will appear here."
            font.family: Theme.sans
            font.variableAxes: Theme.labelAxes
            font.pixelSize: 16
            color: Theme.muted
        }
        delegate: Rectangle {
            id: row
            required property var modelData
            required property int index
            readonly property bool current: modelData.id === backend.currentKey
            readonly property var place: (library.saved ? backend.places[modelData.id] : modelData) || {}
            readonly property real progress: place.finished ? 1 : (place.position || 0) / Math.max(1, place.size || 0)
            width: ListView.view.width - 8
            height: note.visible ? 106 : 82
            radius: 12
            color: hit.containsMouse ? Theme.haze : Theme.dusk
            border.color: activeFocus ? Theme.lamp : Theme.rim
            activeFocusOnTab: true
            Accessible.role: Accessible.Button
            Accessible.name: action.text + " " + modelData.title
            function play() {
                if (library.saved) backend.playSaved(modelData.id)
                else backend.openReading(index)
            }
            Accessible.onPressAction: play()
            Keys.onReturnPressed: play()
            Keys.onSpacePressed: play()
            Column {
                x: 16; y: 11
                width: parent.width - edit.width - 30
                spacing: 4
                Text {
                    width: parent.width
                    text: row.modelData.title
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font.family: Theme.sans
                    font.variableAxes: Theme.labelAxes
                    font.pixelSize: 17
                    color: Theme.paper
                }
                Text {
                    id: note
                    visible: !!text
                    width: parent.width
                    text: (row.modelData.notes || "").replace(/\s+/g, " ")
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font.family: Theme.sans
                    font.variableAxes: Theme.labelAxes
                    font.pixelSize: 14
                    color: "#bcb5c9"
                }
                Row {
                    width: parent.width
                    spacing: 10
                    Text {
                        id: action
                        text: (row.current ? backend.state === "paused" ? "Resume" : "Current"
                            : row.place.finished ? "Replay" : row.place.position || !library.saved ? "Resume" : "Listen")
                            + (row.place.skim ? " skim" : "")
                        color: Theme.lamp
                        font.family: Theme.sans
                        font.variableAxes: Theme.labelAxes
                        font.pixelSize: 14
                    }
                    Text {
                        width: parent.width - action.width - 10
                        text: (row.modelData.source || "").replace(/^https?:\/\/([^/]+).*/, "$1").split(/[\\/]/).pop()
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        color: Theme.muted
                        font.family: Theme.sans
                        font.variableAxes: Theme.labelAxes
                        font.pixelSize: 14
                    }
                }
            }
            Rectangle {
                x: 16; y: parent.height - 15
                width: parent.width - 32
                height: 3; radius: 2
                color: Theme.rimHover
                Rectangle {
                    width: parent.width * row.progress
                    height: 3; radius: 2
                    color: row.place.finished ? Theme.spent : Theme.lamp
                }
            }
            MouseArea {
                id: hit
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: row.play()
            }
            ActionButton {
                id: edit
                anchors.right: parent.right
                anchors.rightMargin: 8
                y: 8
                compact: true
                text: library.saved || backend.saved.some(s => s.id === row.modelData.id) ? "Edit" : "Save"
                Accessible.name: text + " " + row.modelData.title
                onClicked: library.edit(row.modelData)
            }
        }
    }
    ActionButton {
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 16
        visible: !library.saved
        text: "Keep history after quitting"
        glyph: backend.keepHistory ? "check" : "uncheck"
        Accessible.checkable: true
        Accessible.checked: backend.keepHistory
        onClicked: backend.setKeepHistory(!backend.keepHistory)
    }
}
