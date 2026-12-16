import QtQuick
import QtQuick.Controls.Basic

Item {
    id: library
    signal addRequested()
    signal editRequested(var item)
    signal syncRequested()
    readonly property bool saved: section.current === 0
    readonly property bool collection: saved && filter.current === 3
    function duration(seconds) {
        const minutes = Math.floor(seconds / 60)
        if (!minutes) return "<1 min"
        if (minutes < 60) return minutes + " min"
        return Math.floor(minutes / 60) + " h" + (minutes % 60 ? " " + minutes % 60 + " min" : "")
    }
    function day(seconds) {
        const date = new Date(seconds * 1000)
        return date.toLocaleDateString(Qt.locale("en_US"), date.getFullYear() === new Date().getFullYear() ? "MMM d" : "MMM d, yyyy")
    }
    function eta(chars) {
        // about 13 characters a second at 1x, and the voice speeds up a bit less than the dial says
        const minutes = Math.round(chars / 13 / Math.pow(backend.speed, 0.8) / 60)
        return minutes < 1 ? "<1 min" : minutes < 60 ? "~" + minutes + " min"
            : "~" + Math.floor(minutes / 60) + " h " + minutes % 60 + " min"
    }
    function showSaved() { section.current = 0; filter.current = 0; refresh() }
    property var rows: []
    function refresh() {
        const places = backend.places
        const size = row => (places[row.id] || {}).size || 0
        let next = backend.saved.filter(row => {
            const place = places[row.id] || {}
            const started = place.position || row.id === backend.currentKey
            return !filter.current || filter.current === (place.completed != null ? 3 : started ? 2 : 1)
        })
        if (filter.current === 3) {
            next.sort((a, b) => places[b.id].completed - places[a.id].completed)
            let previous = ""
            next = next.map(row => {
                const stamp = places[row.id].completed
                const date = stamp ? day(stamp) : "Earlier"
                const heading = date === previous ? "" : date
                previous = date
                return Object.assign({}, row, { heading })
            })
        } else if (order.current === 1) next.reverse()
        else if (order.current === 2) next.sort((a, b) => a.title.localeCompare(b.title))
        else if (order.current === 3) next.sort((a, b) => size(a) - size(b))
        // reassigning rebuilds the list, which would lose its scroll and focus on every autosave
        if (JSON.stringify(next) !== JSON.stringify(rows)) rows = next
    }
    Component.onCompleted: refresh()
    Connections {
        target: backend
        function onLibraryChanged() { library.refresh() }
        function onPlacesChanged() { library.refresh() }
        function onHistoryChanged() { library.refresh() }
    }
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
    Item {
        id: status
        y: 41
        width: parent.width
        height: 40
        readonly property bool syncOn: library.saved && backend.syncConfig.bucket !== ""
        property real now: Date.now() / 1000
        Timer {
            interval: 20000
            running: library.visible && status.syncOn
            repeat: true
            triggeredOnStart: true
            onTriggered: status.now = Date.now() / 1000
        }
        Connections { target: backend; function onSyncChanged() { status.now = Date.now() / 1000 } }
        SyncMark {
            id: mark
            // the cloud's outline lines up with the lamp outline of the pills above and below
            x: 2
            visible: status.syncOn && !backend.libraryError
            anchors.verticalCenter: parent.verticalCenter
        }
        Text {
            anchors.left: mark.visible ? mark.right : parent.left
            anchors.leftMargin: mark.visible ? 8 : 0
            anchors.right: syncButton.visible ? syncButton.left : parent.right
            anchors.rightMargin: syncButton.visible ? 12 : 0
            anchors.verticalCenter: parent.verticalCenter
            textFormat: Text.PlainText
            text: backend.libraryError
                || (!library.saved ? (backend.keepHistory ? "The last ten readings are stored on this device."
                                                          : "Recent readings disappear when murmur quits.")
                : !status.syncOn ? "Available offline on this device."
                : backend.syncing ? "Syncing with " + backend.syncConfig.bucket + "…"
                : backend.syncError ? "Couldn't sync. Open Cloud sync to see why."
                : backend.syncedAt ? "Synced " + Theme.ago(backend.syncedAt, status.now) + ", and available offline."
                : "Available offline, and syncs through " + backend.syncConfig.bucket + ".")
            font.family: Theme.sans
            font.variableAxes: Theme.labelAxes
            font.pixelSize: 14
            color: backend.libraryError || (status.syncOn && backend.syncError && !backend.syncing) ? Theme.ember : Theme.muted
            elide: Text.ElideRight
        }
        ActionButton {
            id: syncButton
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            visible: library.saved
            text: "Cloud sync"
            glyph: status.syncOn ? "" : "cloud"
            onClicked: library.syncRequested()
        }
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
    Flow {
        id: controls
        y: backend.currentKey ? 126 : 84
        width: parent.width
        spacing: 8
        visible: library.saved && backend.saved.length > 0
        Segmented {
            id: filter
            options: ["All", "New", "Started", "Finished"]
            label: "Show"
            pad: 20
            onChosen: i => { current = i; library.refresh() }
        }
        Segmented {
            id: order
            visible: !library.collection
            options: ["Newest", "Oldest", "A–Z", "Shortest"]
            label: "Sort by"
            pad: 20
            onChosen: i => { current = i; library.refresh() }
        }
    }
    component ListeningTime: Row {
        required property real seconds
        property real estimate: 0
        property bool summary: false
        baselineOffset: label.y + label.baselineOffset
        readonly property string timeText: (estimate ? "~" : "") + library.duration(seconds + estimate)
        spacing: 4
        Icon {
            anchors.verticalCenter: parent.verticalCenter
            name: "headphones"
            color: label.color
            scale: 0.8
        }
        Text {
            id: label
            anchors.verticalCenter: parent.verticalCenter
            text: parent.seconds || parent.estimate ? parent.timeText + (parent.summary ? " listened" : "")
                                                   : "No time recorded"
            font.family: Theme.sans
            font.variableAxes: Theme.labelAxes
            font.pixelSize: parent.summary ? 15 : 14
            color: parent.summary ? "#d4c7cf" : Theme.muted
        }
    }
    Component {
        id: summary
        Rectangle {
            width: list.width - 8
            height: 94
            radius: 14
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0; color: "#392a2b" }
                GradientStop { position: 1; color: Theme.dusk }
            }
            property date today: new Date()
            Timer {
                interval: 60000
                running: library.visible
                repeat: true
                triggeredOnStart: true
                onTriggered: parent.today = new Date()
            }
            readonly property var totals: {
                const monday = new Date(today)
                monday.setHours(0, 0, 0, 0)
                monday.setDate(monday.getDate() - (monday.getDay() + 6) % 7)
                const places = backend.places
                let full = 0, skims = 0, week = 0, seconds = 0, estimate = 0
                for (const row of library.rows) {
                    const p = places[row.id]
                    if (!p || p.completed == null) continue
                    seconds += p.listened
                    estimate += p.estimated_seconds
                    if (p.skimmed) skims++
                    else {
                        full++
                        if (p.completed * 1000 >= monday.getTime()) week++
                    }
                }
                return { full, skims, week, seconds, estimate }
            }
            Column {
                id: counts
                x: 18
                anchors.verticalCenter: parent.verticalCenter
                spacing: 5
                Text {
                    text: totals.full ? totals.full + (totals.full === 1 ? " reading finished" : " readings finished")
                                      : totals.skims + (totals.skims === 1 ? " reading skimmed" : " readings skimmed")
                    font.family: Theme.serif
                    font.pixelSize: 24
                    color: Theme.paper
                }
                Row {
                    spacing: 18
                    Text {
                        visible: totals.full > 0
                        text: totals.week + " this week"
                        font.family: Theme.sans
                        font.pixelSize: 15
                        color: Theme.lamp
                    }
                    Text {
                        visible: totals.full > 0 && totals.skims > 0
                        text: totals.skims + " skimmed"
                        font.family: Theme.sans
                        font.pixelSize: 15
                        color: "#d4c7cf"
                    }
                    ListeningTime { seconds: totals.seconds; estimate: totals.estimate; summary: true }
                }
            }
            Image {
                anchors.right: parent.right
                anchors.rightMargin: 18
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(122, Math.max(0, parent.width - counts.width - 44))
                height: 70
                visible: width >= 48
                fillMode: Image.PreserveAspectFit
                source: "../data/finished.svg"
            }
        }
    }
    ListView {
        id: list
        anchors.fill: parent
        anchors.topMargin: controls.visible ? controls.y + controls.height + 12 : backend.currentKey ? 126 : 86
        anchors.bottomMargin: library.saved ? 22 : 68
        spacing: 8
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        model: library.saved ? library.rows : backend.history
        ScrollBar.vertical: ScrollBar {}
        header: library.collection && count ? summary : null
        Text {
            anchors.centerIn: parent
            visible: !list.count
            text: !library.saved ? "Your recent readings will appear here."
                : !backend.saved.length ? "Add a link or file to listen later."
                : ["", "Nothing new to start.", "Nothing half-finished.", "Finish a saved reading to start your collection."][filter.current]
            font.family: Theme.sans
            font.variableAxes: Theme.labelAxes
            font.pixelSize: 16
            color: Theme.muted
        }
        delegate: Item {
            id: row
            required property var modelData
            required property int index
            readonly property bool current: modelData.id === backend.currentKey
            readonly property var place: (library.saved ? backend.places[modelData.id] : modelData) || {}
            readonly property bool done: place.completed != null
            readonly property bool engaged: hit.containsMouse || edit.hovered || mark.hovered || activeFocus
            readonly property string badge: place.skimmed ? "Skimmed" : "Finished"
            readonly property string added: place.added ? "Added " + day(place.added) : ""
            readonly property string finishDate: !library.collection && place.completed ? " (" + day(place.completed) + ")" : ""
            readonly property real progress: done ? 1 : (place.position || 0) / Math.max(1, place.size || 0)
            readonly property int inset: dateLabel.text ? 40 : 0
            width: ListView.view.width - 8
            height: inset + (library.collection ? 70 : 82) + (note.visible ? note.height + 4 : 0) + (meta.visible ? 20 : 0)
            Row {
                x: 16
                width: parent.width - 32
                height: row.inset
                spacing: 14
                visible: row.inset > 0
                component Rule: Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    width: Math.max(0, (parent.width - dateLabel.width) / 2 - parent.spacing)
                    height: 1
                    color: "#433945"
                }
                Rule {}
                Text {
                    id: dateLabel
                    anchors.verticalCenter: parent.verticalCenter
                    text: library.collection ? row.modelData.heading || "" : ""
                    color: "#c4b8ce"
                    font.family: Theme.sans
                    font.variableAxes: Theme.labelAxes
                    font.pixelSize: 14
                }
                Rule {}
            }
            Rectangle {
                anchors.fill: parent
                anchors.topMargin: row.inset
                radius: 12
                color: hit.containsMouse ? Theme.haze : Theme.dusk
                border.color: row.activeFocus ? Theme.lamp : row.done ? Qt.alpha(Theme.lamp, 0.2) : Theme.rim
                Behavior on color { ColorAnimation { duration: Theme.fast } }
            }
            activeFocusOnTab: true
            Accessible.role: Accessible.Button
            Accessible.name: action.text + " " + modelData.title
            Accessible.description: row.added + (listening.visible ? " " + listening.timeText + " listened" : "")
            function play() {
                if (library.saved) backend.playSaved(modelData.id)
                else backend.openReading(index)
            }
            Accessible.onPressAction: play()
            Keys.onReturnPressed: play()
            Keys.onSpacePressed: play()
            Column {
                x: 16; y: row.inset + 11
                width: parent.width - 32
                spacing: 4
                Text {
                    width: parent.width - edit.width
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
                    width: parent.width - edit.width
                    text: (row.modelData.notes || "").replace(/\n\s*\n/g, "\n")
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    maximumLineCount: 6
                    elide: Text.ElideRight
                    font.family: Theme.sans
                    font.variableAxes: Theme.labelAxes
                    font.pixelSize: 14
                    color: "#bcb5c9"
                }
                Row {
                    width: parent.width - (row.done ? 0 : edit.width)
                    height: 20
                    spacing: 10
                    Rectangle {
                        id: seal
                        visible: row.done
                        width: 18; height: 18; radius: 9
                        anchors.verticalCenter: parent.verticalCenter
                        color: row.place.skimmed ? "transparent" : Theme.lamp
                        border.color: Theme.lamp
                        Icon {
                            anchors.centerIn: parent
                            name: row.place.skimmed ? "skim" : "tick"
                            color: row.place.skimmed ? Theme.lamp : Theme.ink
                            scale: row.place.skimmed ? 0.6 : 0.8
                        }
                    }
                    Text {
                        id: action
                        anchors.verticalCenter: parent.verticalCenter
                        text: {
                            if (backend.syncWaiting === row.modelData.id) return "Checking for a newer place…"
                            if (row.done && !row.engaged) return row.badge + row.finishDate
                            const mode = row.place.skim ? " skim" : ""
                            if (row.current) return (backend.state === "paused" ? "Resume" : "Current") + mode
                            if (row.done) return (row.place.position ? "Resume replay" : "Replay") + mode
                            return (row.place.position || !library.saved ? "Resume" : "Listen") + mode
                        }
                        color: Theme.lamp
                        font.family: Theme.sans
                        font.variableAxes: Theme.labelAxes
                        font.pixelSize: 14
                    }
                    Text {
                        anchors.baseline: action.baseline
                        width: Math.max(0, parent.width - action.width - 10 - (seal.visible ? seal.width + 10 : 0)
                                        - (listening.visible ? listening.width + 10 : 0)
                                        - (addedDate.visible ? addedDate.width + 10 : 0))
                        text: (row.modelData.source || "").replace(/^https?:\/\/([^/]+).*/, "$1").split(/[\\/]/).pop()
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        color: Theme.muted
                        font.family: Theme.sans
                        font.variableAxes: Theme.labelAxes
                        font.pixelSize: 14
                    }
                    Text {
                        id: addedDate
                        visible: row.done && !!text
                        text: row.added
                        color: Theme.muted
                        font.family: Theme.sans
                        font.variableAxes: Theme.labelAxes
                        font.pixelSize: 14
                        anchors.baseline: action.baseline
                    }
                    ListeningTime {
                        id: listening
                        anchors.baseline: action.baseline
                        visible: library.collection && (seconds > 0 || estimate > 0)
                        seconds: row.place.listened || 0
                        estimate: row.place.estimated_seconds || 0
                    }
                }
                Item {
                    id: meta
                    visible: !row.done
                    width: parent.width - (mark.visible ? edit.width : 0)
                    height: 16
                    Text {
                        text: eta(row.place.left || 0) + (row.place.position ? " left" : "")
                        color: Theme.muted
                        font.family: Theme.sans
                        font.variableAxes: Theme.labelAxes
                        font.pixelSize: 13
                    }
                    Text {
                        anchors.right: parent.right
                        text: row.added
                        color: Theme.muted
                        font.family: Theme.sans
                        font.variableAxes: Theme.labelAxes
                        font.pixelSize: 13
                    }
                }
            }
            Rectangle {
                visible: !library.collection
                x: 16; y: parent.height - 15
                width: parent.width - 32
                height: 3; radius: 2
                color: Theme.rimHover
                Rectangle {
                    width: parent.width * row.progress
                    height: 3; radius: 2
                    gradient: Gradient {
                        orientation: Gradient.Horizontal
                        GradientStop { position: 0; color: Theme.lamp }
                        GradientStop { position: 1; color: row.done ? Theme.ember : Theme.lamp }
                    }
                }
            }
            MouseArea {
                id: hit
                anchors.fill: parent
                anchors.topMargin: row.inset
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: row.play()
            }
            ActionButton {
                id: edit
                anchors.right: parent.right
                anchors.rightMargin: 8
                y: row.inset + 8
                compact: true
                text: library.saved || backend.saved.some(s => s.id === row.modelData.id) ? "Edit" : "Save"
                Accessible.name: text + " " + row.modelData.title
                onClicked: library.edit(row.modelData)
            }
            IconButton {
                id: mark
                anchors.horizontalCenter: edit.horizontalCenter
                anchors.top: edit.bottom
                width: 28; height: 28
                visible: !row.done && !row.current && row.engaged
                icon: "tick"
                tip: "Mark as finished"
                onClicked: backend.markFinished(row.modelData.id)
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
