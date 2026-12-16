import QtQuick
import QtQuick.Controls.Basic

Popup {
    id: dialog
    anchors.centerIn: parent
    width: Math.min(484, parent.width - 32)
    padding: 24
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    readonly property var config: backend.syncConfig
    readonly property bool on: config.bucket !== ""
    readonly property bool edited: bucket.text.trim() !== config.bucket || folder.text.trim() !== config.folder
        || profile.text.trim() !== config.profile || endpoint.text.trim() !== config.endpoint
    property real now: Date.now() / 1000

    function start() {
        bucket.text = config.bucket
        folder.text = config.folder
        profile.text = config.profile
        endpoint.text = config.endpoint
        open()
    }
    function submit() {
        if (!bucket.text.trim() || backend.syncing) return
        backend.setSync(bucket.text, folder.text, profile.text, endpoint.text)
        backend.syncNow()
    }
    onOpened: bucket.forceActiveFocus()
    Timer {
        interval: 20000
        running: dialog.visible
        repeat: true
        triggeredOnStart: true
        onTriggered: dialog.now = Date.now() / 1000
    }
    Connections {
        target: backend
        function onSyncChanged() {
            dialog.now = Date.now() / 1000
            if (dialog.opened && !backend.syncing && backend.syncError)
                status.Accessible.announce("Couldn't sync. " + backend.syncError, Accessible.Assertive)
        }
    }

    component Label: Text {
        font.family: Theme.sans
        font.variableAxes: Theme.labelAxes
        font.pixelSize: 13
        color: Theme.muted
    }
    component Field: TextField {
        width: parent.width
        height: 44
        leftPadding: 14
        rightPadding: 14
        selectByMouse: true
        font.family: Theme.sans
        font.variableAxes: Theme.labelAxes
        font.pixelSize: 16
        color: Theme.paper
        placeholderTextColor: Theme.spent
        selectionColor: Theme.lamp
        selectedTextColor: Theme.ink
        inputMethodHints: Qt.ImhNoAutoUppercase | Qt.ImhNoPredictiveText
        background: Rectangle {
            radius: 10
            color: Theme.ink
            border.color: parent.activeFocus ? Theme.lamp : Theme.rimHover
            Behavior on border.color { ColorAnimation { duration: Theme.fast } }
        }
        onAccepted: dialog.submit()
    }
    Overlay.modal: Rectangle { color: Qt.alpha(Theme.shade, 0.7) }
    background: Rectangle {
        radius: 22
        color: Theme.dusk
        border.color: Theme.rimHover
    }
    contentItem: Column {
        spacing: 13
        Item {
            width: parent.width
            height: title.height
            Text {
                id: title
                text: "Cloud sync"
                font.family: Theme.sans
                font.pixelSize: 24
                font.weight: Font.DemiBold
                color: Theme.paper
            }
            SyncMark {
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                label: true
            }
        }
        Text {
            width: parent.width
            wrapMode: Text.Wrap
            text: "Keep saved readings, notes and your place the same on every computer, through an S3 bucket you own. Recent history stays on each computer."
            font.family: Theme.sans
            font.variableAxes: Theme.labelAxes
            font.pixelSize: 14
            lineHeight: 1.2
            color: "#bcb5c9"
        }
        Item { width: 1; height: 1 }
        Column {
            width: parent.width
            spacing: 6
            Label { text: "Bucket" }
            Field { id: bucket; placeholderText: "my-murmur-bucket"; Accessible.name: "Bucket" }
        }
        Row {
            width: parent.width
            spacing: 12
            Column {
                width: (parent.width - 12) / 2
                spacing: 6
                Label { text: "Folder" }
                Field { id: folder; placeholderText: "Whole bucket"; Accessible.name: "Folder" }
            }
            Column {
                width: (parent.width - 12) / 2
                spacing: 6
                Label { text: "AWS profile" }
                Field { id: profile; placeholderText: "default"; Accessible.name: "AWS profile" }
            }
        }
        Column {
            width: parent.width
            spacing: 6
            Label { text: "Endpoint" }
            Field { id: endpoint; placeholderText: "Only for R2, B2 or MinIO"; Accessible.name: "Endpoint" }
        }
        Text {
            id: status
            width: parent.width
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            maximumLineCount: 4
            elide: Text.ElideRight
            lineHeight: 1.2
            text: backend.syncing ? "Syncing…"
                : backend.syncError && !dialog.edited ? "Couldn't sync. " + backend.syncError
                : dialog.on && !dialog.edited && backend.syncedAt ? "Synced " + Theme.ago(backend.syncedAt, dialog.now) + "."
                : "murmur uses this profile's key from ~/.aws/credentials. It needs to list the bucket and get, put and delete files in it."
            color: backend.syncing ? Theme.lamp : backend.syncError && !dialog.edited ? Theme.ember : Theme.muted
            font.family: Theme.sans
            font.variableAxes: Theme.labelAxes
            font.pixelSize: 14
        }
        Item {
            width: parent.width
            height: 40
            ActionButton {
                text: "Turn off"
                visible: dialog.on
                enabled: !backend.syncing
                onClicked: {
                    backend.setSync("", folder.text, profile.text, endpoint.text)
                    bucket.clear()
                    bucket.forceActiveFocus()
                    status.Accessible.announce("Cloud sync is off. Your readings stay on this computer and in the bucket.")
                }
            }
            Row {
                anchors.right: parent.right
                spacing: 8
                ActionButton {
                    text: "Close"
                    onClicked: dialog.close()
                }
                ActionButton {
                    text: dialog.on && !dialog.edited ? "Sync now" : "Save and sync"
                    glyph: "cloud"
                    primary: true
                    enabled: !backend.syncing && !!bucket.text.trim()
                    onClicked: dialog.submit()
                }
            }
        }
    }
}
