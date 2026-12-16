import QtQuick
import QtQuick.Controls.Basic

Popup {
    id: dialog
    anchors.centerIn: parent
    width: Math.min(484, parent.width - 32)
    padding: 24
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape
    property bool busy: false
    property string error: ""
    property string key: ""
    property bool removing: false
    property bool editing: false
    property url file
    readonly property bool saving: key !== "" || mode.current === 1
    signal saved()

    function start(later, item) {
        key = item ? item.id : ""
        editing = !!item && item.notes !== undefined
        mode.current = later ? 1 : 0
        address.text = item ? item.source || "" : ""
        titleField.text = item ? item.title : ""
        notes.text = item ? item.notes || "" : ""
        open()
    }
    function finish(message) {
        busy = false
        error = message
        if (message) status.Accessible.announce(message, Accessible.Assertive)
        if (!message) {
            if (saving && !removing) saved()
            close()
        }
    }
    function submit() {
        if (busy) return
        if (key) {
            finish(removing ? backend.removeSaved(key) : backend.saveReading(key, titleField.text, notes.text))
        } else if (file.toString()) {
            busy = true
            status.Accessible.announce("Opening document")
            if (saving) backend.openFile(file, titleField.text, notes.text)
            else backend.openFile(file)
        } else if (address.text.trim()) {
            busy = true
            status.Accessible.announce("Opening document")
            if (saving) backend.openUrl(address.text, titleField.text, notes.text)
            else backend.openUrl(address.text)
        }
    }
    onOpened: (key ? titleField : address).forceActiveFocus()
    onAboutToHide: {
        busy = false
        backend.cancelOpen()
        file = ""
        removing = false
        error = ""
        address.clear()
        titleField.clear()
        notes.clear()
    }
    Connections {
        target: backend
        function onSourceFinished(message) { if (dialog.busy) dialog.finish(message) }
    }
    component Field: TextField {
        width: parent.width
        height: 44
        leftPadding: 14
        rightPadding: 14
        readOnly: dialog.busy
        font.family: Theme.sans
        font.variableAxes: Theme.labelAxes
        font.pixelSize: 16
        color: Theme.paper
        placeholderTextColor: Theme.muted
        selectionColor: Theme.lamp
        selectedTextColor: Theme.ink
        background: Rectangle {
            radius: 10
            color: Theme.ink
            border.color: parent.activeFocus ? Theme.lamp : Theme.rimHover
        }
        onAccepted: dialog.submit()
        onTextEdited: dialog.error = ""
    }
    Overlay.modal: Rectangle { color: Qt.alpha(Theme.shade, 0.7) }
    background: Rectangle {
        radius: 22
        color: Theme.dusk
        border.color: Theme.rimHover
    }
    contentItem: Column {
        spacing: 13
        Text {
            text: dialog.removing ? "Remove saved reading?" : dialog.editing ? "Edit reading"
                : dialog.key ? "Save reading" : dialog.saving ? "Add to library" : "Open a reading"
            font.family: Theme.sans
            font.pixelSize: 24
            font.weight: Font.DemiBold
            color: Theme.paper
        }
        Segmented {
            id: mode
            visible: !dialog.key
            enabled: !dialog.busy
            label: "When to listen"
            options: ["Read now", "Save for later"]
            height: 36
            onChosen: i => current = i
        }
        Field {
            id: address
            visible: !dialog.key || text !== ""
            readOnly: dialog.busy || !!dialog.key || !!dialog.file.toString()
            placeholderText: "Paste a web address"
            Accessible.name: "Source"
            selectByMouse: true
        }
        Field {
            id: titleField
            visible: dialog.saving
            placeholderText: "Title (optional)"
            Accessible.name: "Title"
            readOnly: dialog.busy || dialog.removing
        }
        ScrollView {
            width: parent.width
            height: 92
            visible: dialog.saving && !dialog.removing
            clip: true
            Component.onCompleted: contentItem.boundsBehavior = Flickable.StopAtBounds
            TextArea {
                id: notes
                padding: 12
                placeholderText: "Notes (optional)"
                Accessible.name: "Notes"
                wrapMode: TextEdit.Wrap
                textFormat: TextEdit.PlainText
                readOnly: dialog.busy
                font.family: Theme.sans
                font.variableAxes: Theme.labelAxes
                font.pixelSize: 15
                color: Theme.paper
                placeholderTextColor: Theme.muted
                selectionColor: Theme.lamp
                selectedTextColor: Theme.ink
            }
            background: Rectangle {
                radius: 10
                color: Theme.ink
                border.color: notes.activeFocus ? Theme.lamp : Theme.rimHover
            }
        }
        Text {
            id: status
            width: parent.width
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            maximumLineCount: 2
            elide: Text.ElideRight
            text: dialog.busy ? "Opening document…" : dialog.error || (dialog.removing
                ? "This deletes your notes and saved copy. Recent history is separate."
                : dialog.saving ? "The text, source, notes and your place stay on this device."
                : "A web page, PDF, Markdown or text file, from a link or this device.")
            color: dialog.busy ? Theme.lamp : dialog.error || dialog.removing ? Theme.ember : Theme.muted
            font.family: Theme.sans
            font.variableAxes: Theme.labelAxes
            font.pixelSize: 14
        }
        Item {
            width: parent.width
            height: 40
            ActionButton {
                text: dialog.editing ? "Remove" : dialog.file.toString() ? "Clear file" : "Choose file"
                glyph: dialog.editing ? "" : "folder"
                enabled: !dialog.busy
                visible: !dialog.removing && (!dialog.key || dialog.editing)
                onClicked: {
                    if (dialog.editing) { dialog.removing = true; return }
                    if (dialog.file.toString()) { dialog.file = ""; address.clear(); return }
                    const file = backend.chooseFile()
                    if (!file.toString() || !dialog.opened) return
                    dialog.file = file
                    address.text = file.toString()
                    if (dialog.saving) titleField.forceActiveFocus()
                    else dialog.submit()
                }
            }
            Row {
                anchors.right: parent.right
                spacing: 8
                ActionButton {
                    text: "Cancel"
                    onClicked: if (dialog.removing) dialog.removing = false; else dialog.close()
                }
                ActionButton {
                    text: dialog.removing ? "Remove" : dialog.saving ? "Save" : "Read"
                    glyph: dialog.removing ? "" : dialog.saving ? "bookmark" : "play"
                    primary: true
                    enabled: !dialog.busy && (!!dialog.key || !!address.text.trim())
                    onClicked: dialog.submit()
                }
            }
        }
    }
}
