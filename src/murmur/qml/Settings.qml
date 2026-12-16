import QtQuick
import QtQuick.Shapes
import QtQuick.Window

Window {
    id: page
    title: "murmur settings"
    // the panels scroll, so the window can shrink to fit scaled-up small screens
    width: Math.min(1040, Screen.desktopAvailableWidth)
    height: Math.min(870, Screen.desktopAvailableHeight - 40)
    minimumWidth: Math.min(920, Screen.desktopAvailableWidth)
    minimumHeight: Math.min(560, Screen.desktopAvailableHeight - 40)
    color: Theme.ink

    property int accent: 0
    property int gender: 0
    // previews never show the reader, so their download, loading and errors show here
    readonly property string status: ({
        downloading: "Downloading the voice, " + Math.round(backend.download * 100) + "%",
        loading: "Loading the voice",
        error: backend.error
    })[backend.state] || ""
    readonly property var shortcutText: backend.shortcutList.length && backend.shortcutList[0].combo
                                        ? backend.keyText(backend.shortcutList[0].combo).replace(/\+/g, " ") : ""

    onClosing: {
        document.close()
        cloud.close()
        backend.setSettingsOpen(false)
    }
    OpenDocument {
        id: document
        onSaved: { tabs.current = 3; library.showSaved() }
    }
    CloudSync { id: cloud }
    Shortcut { sequences: [StandardKey.Open]; enabled: !document.visible && !cloud.visible; onActivated: document.start(false, null) }
    Shortcut { sequence: "Esc"; enabled: !document.visible && !cloud.visible; onActivated: page.close() }
    onActiveFocusItemChanged: {
        const item = activeFocusItem
        if (!item) return
        for (let parent = item.parent; parent; parent = parent.parent) {
            if (!(parent instanceof Flickable)) continue
            const top = item.mapToItem(parent.contentItem, 0, 0).y
            if (top < parent.contentY)
                parent.contentY = Math.max(0, top - 8)
            else if (top + item.height > parent.contentY + parent.height)
                parent.contentY = Math.min(parent.contentHeight - parent.height, top + item.height - parent.height + 8)
            break
        }
    }

    function previewSpeed() { if (!backend.readerShown) backend.preview(backend.voice) }

    // faint lamp light falling from the top-left corner of the page
    Shape {
        anchors.fill: parent
        ShapePath {
            strokeColor: "transparent"
            fillGradient: RadialGradient {
                centerX: 60; centerY: 20; centerRadius: 560
                focalX: 60; focalY: 20
                GradientStop { position: 0; color: Qt.rgba(244 / 255, 183 / 255, 126 / 255, 0.09) }
                GradientStop { position: 0.5; color: Qt.rgba(244 / 255, 183 / 255, 126 / 255, 0.025) }
                GradientStop { position: 1; color: Qt.rgba(244 / 255, 183 / 255, 126 / 255, 0) }
            }
            PathRectangle { width: page.width; height: page.height }
        }
    }

    Item {
        id: header
        x: 44; y: 26
        width: parent.width - 88
        height: 82
        Sigil {
            id: mark
            width: 46; height: 46
            anchors.verticalCenter: title.verticalCenter
            points: (backend.voices.find(v => v.id === backend.voice) || {}).sigil || []
            lit: true
            pulse: Theme.motion && backend.previewing ? backend.level : 0
            RotationAnimation on rotation { running: Theme.motion && backend.previewing !== ""; from: 0; to: 360; duration: 9000; loops: Animation.Infinite }
        }
        Text {
            id: title
            x: 62
            text: "murmur"
            color: Theme.paper
            font.family: Theme.sans
            font.pixelSize: 38
            font.weight: Font.Bold
            font.letterSpacing: -1.2
        }
        Text {
            x: 62
            width: tabs.x - header.x - x - 16
            anchors.top: title.bottom
            anchors.topMargin: 2
            wrapMode: Text.Wrap
            maximumLineCount: 2
            elide: Text.ElideRight
            text: page.status || (page.shortcutText ? "Select text anywhere and press " + page.shortcutText + ". Press it again to stop."
                                  : Qt.platform.os === "osx" ? "Select text anywhere and choose Read with murmur from the Services menu."
                                  : "Select text anywhere and run murmur selection.")
            color: backend.state === "error" ? Theme.ember : page.status ? Theme.lamp : Theme.muted
            font.family: Theme.sans
            font.variableAxes: Theme.labelAxes
            font.pixelSize: 15
        }
    }

    Row {
        x: header.x + title.x + title.width + 17
        y: header.y + (title.height - height) / 2
        spacing: 4
        Rectangle {
            anchors.verticalCenter: parent.verticalCenter
            width: 1; height: 18
            color: Theme.rimHover
        }
        ActionButton {
            text: "Open"
            compact: true
            glyph: "folder"
            onClicked: document.start(false, null)
        }
        ActionButton {
            text: "Resume"
            compact: true
            glyph: "play"
            visible: backend.canResume
            onClicked: backend.resume()
        }
    }

    Segmented {
        id: tabs
        anchors.right: side.right
        y: 38
        options: ["Reader", "Display", "Voices", "Library"]
        label: "Settings section"
        height: 42
        pad: 32
        onChosen: (i) => current = i
    }

    ReaderSettings {
        anchors.fill: voices
        visible: page.visible && tabs.current < 2
        displayOptions: tabs.current === 1
    }

    Library {
        id: library
        anchors.fill: voices
        visible: tabs.current === 3
        onAddRequested: document.start(true, null)
        onEditRequested: item => document.start(true, item)
        onSyncRequested: cloud.start()
    }

    // voices
    Item {
        id: voices
        visible: tabs.current === 2
        x: 44
        anchors.top: header.bottom
        anchors.topMargin: 18
        anchors.bottom: parent.bottom
        width: parent.width - 88 - side.width - 36

        Text {
            id: voiceTitle
            text: "Voice"
            color: Theme.paper
            font.family: Theme.sans
            font.pixelSize: 20
            font.weight: Font.DemiBold
            font.letterSpacing: -0.3
        }
        Text {
            anchors.left: voiceTitle.right
            anchors.leftMargin: 12
            anchors.baseline: voiceTitle.baseline
            text: "Click one to hear it"
            color: Theme.muted
            font.family: Theme.sans
            font.variableAxes: Theme.labelAxes
            font.pixelSize: 13
        }
        Row {
            anchors.top: voiceTitle.bottom
            anchors.topMargin: 14
            spacing: 10
            Segmented { label: "Accent"; options: ["All", "American", "British"]; current: page.accent; onChosen: (i) => page.accent = i }
            Segmented { label: "Voices of"; options: ["Anyone", "Women", "Men"]; current: page.gender; onChosen: (i) => page.gender = i }
        }

        Flickable {
            id: grid
            anchors.top: voiceTitle.bottom
            anchors.topMargin: 62
            anchors.bottom: parent.bottom
            width: parent.width + 8
            x: -4
            contentHeight: flow.height + 40
            clip: true
            boundsBehavior: Flickable.StopAtBounds

            Flow {
                id: flow
                x: 4; y: 6
                width: grid.width - 8
                spacing: 12
                move: Transition { NumberAnimation { properties: "x,y"; duration: Theme.medium; easing.type: Easing.OutCubic } }
                Repeater {
                    model: backend.voices.filter(v =>
                        (page.accent === 0 || v.accent === ["", "American", "British"][page.accent]) &&
                        (page.gender === 0 || v.gender === ["", "Female", "Male"][page.gender]))
                    VoiceCard {
                        width: flow.width < 540 ? (flow.width - 12) / 2 : (flow.width - 24) / 3
                        voice: modelData
                        selected: backend.voice === modelData.id
                        playing: backend.previewing === modelData.id
                        onPicked: { backend.setVoice(modelData.id); backend.preview(modelData.id) }
                    }
                }
            }
        }
        Rectangle {
            anchors.bottom: parent.bottom
            width: parent.width; height: 36
            gradient: Gradient {
                GradientStop { position: 0; color: Qt.rgba(23 / 255, 20 / 255, 31 / 255, 0) }
                GradientStop { position: 1; color: Theme.ink }
            }
        }
    }

    // pace, volume, shortcuts, memory
    Rectangle {
        id: side
        anchors.right: parent.right
        anchors.rightMargin: 44
        anchors.top: header.bottom
        anchors.topMargin: 14
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 24
        width: 316
        radius: 22
        gradient: Gradient {
            GradientStop { position: 0; color: "#2b2634" }
            GradientStop { position: 1; color: "#211d29" }
        }
        border.color: Theme.rim
        Rectangle { x: 22; y: 1; width: parent.width - 44; height: 1; color: Qt.rgba(1, 1, 1, 0.06) }

        Flickable {
            anchors.fill: parent
            anchors.margins: 24
            contentHeight: column.height
            clip: true
            boundsBehavior: Flickable.StopAtBounds

            Column {
                id: column
                width: parent.width
                spacing: 0

                Text { text: "Pace"; color: Theme.muted; font.family: Theme.sans; font.variableAxes: Theme.labelAxes; font.pixelSize: 13 }
                Row {
                    spacing: 3
                    Text {
                        id: speedNumber
                        text: pace.value.toFixed(pace.value * 10 % 1 > 0.01 ? 2 : 1)
                        color: Theme.lamp
                        font.family: Theme.sans
                        font.pixelSize: 46
                        font.weight: Font.Bold
                        font.letterSpacing: -1.6
                        font.features: { "tnum": 1 }
                    }
                    Text {
                        anchors.baseline: speedNumber.baseline
                        text: "×"
                        color: Theme.muted
                        font.family: Theme.sans
                        font.variableAxes: Theme.labelAxes
                        font.pixelSize: 24
                    }
                }
                Text {
                    text: "About " + Math.round(165 * pace.value / 5) * 5 + " words a minute"
                    color: Theme.muted
                    font.family: Theme.sans
                    font.variableAxes: Theme.labelAxes
                    font.pixelSize: 13
                }
                Item { width: 1; height: 14 }
                Dial {
                    id: pace
                    Accessible.name: "Pace, " + speedNumber.text + " times"
                    width: parent.width
                    from: 0.7; to: 2.5; stepSize: 0.05
                    ticks: 18
                    mark: 1.0
                    value: backend.speed
                    onReleased: (v) => { backend.setSpeed(v); page.previewSpeed() }
                }

                Item { width: 1; height: 14 }
                Text { text: "Pauses"; color: Theme.muted; font.family: Theme.sans; font.variableAxes: Theme.labelAxes; font.pixelSize: 13 }
                Item { width: 1; height: 10 }
                Segmented {
                    readonly property var values: ["natural", "short", "tight"]
                    options: ["Natural", "Short", "Tight"]
                    label: "Pauses"
                    current: Math.max(0, values.indexOf(backend.pauses))
                    onChosen: (i) => { backend.setPauses(values[i]); page.previewSpeed() }
                }

                Item { width: 1; height: 14 }
                Item {
                    width: parent.width; height: 20
                    Text { text: "Volume"; color: Theme.muted; font.family: Theme.sans; font.variableAxes: Theme.labelAxes; font.pixelSize: 13 }
                    Text {
                        anchors.right: parent.right
                        text: Math.round(vol.value * 100) + "%"
                        color: Theme.paper
                        font.family: Theme.sans
                        font.variableAxes: Theme.labelAxes
                        font.pixelSize: 13
                        font.features: { "tnum": 1 }
                    }
                }
                Dial {
                    id: vol
                    Accessible.name: "Volume, " + Math.round(value * 100) + "%"
                    width: parent.width
                    from: 0; to: 1; stepSize: 0.05
                    ticks: 10
                    value: backend.volume
                    onMoved: (v) => backend.setVolume(v)
                }

                Item { width: 1; height: 14; visible: backend.hasShortcuts }
                Rectangle { width: parent.width; height: 1; color: Theme.rim; visible: backend.hasShortcuts }
                Item { width: 1; height: 12; visible: backend.hasShortcuts }
                Text {
                    visible: backend.hasShortcuts
                    text: "Shortcuts"; color: Theme.muted; font.family: Theme.sans; font.variableAxes: Theme.labelAxes; font.pixelSize: 13
                }
                Item { width: 1; height: 10; visible: backend.hasShortcuts }
                Repeater {
                    model: backend.shortcutList
                    ShortcutRow { shortcut: modelData; width: column.width }
                }

                Item { width: 1; height: 8 }
                Rectangle { width: parent.width; height: 1; color: Theme.rim }
                Item { width: 1; height: 16 }
                Text { text: "Stay loaded after reading"; color: Theme.muted; font.family: Theme.sans; font.variableAxes: Theme.labelAxes; font.pixelSize: 13 }
                Item { width: 1; height: 10 }
                Segmented {
                    readonly property var minutes: [5, 10, 30, 0]
                    options: ["5 min", "10 min", "30 min", "Always"]
                    label: "Stay loaded after reading"
                    pad: 16
                    current: Math.max(0, minutes.indexOf(backend.idleMinutes))
                    onChosen: (i) => backend.setIdleMinutes(minutes[i])
                }
                Item { width: 1; height: 10 }
                Text {
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: "Keeping the voice ready uses about 700 MB. Restarting takes a second or two."
                    color: "#bcb5c9"
                    font.family: Theme.sans
                    font.variableAxes: Theme.labelAxes
                    font.pixelSize: 13
                    lineHeight: 1.25
                }
                Item { width: 1; height: 12 }
                Text {
                    text: "Quit murmur now"
                    activeFocusOnTab: true
                    Accessible.role: Accessible.Button
                    Accessible.name: text
                    Accessible.onPressAction: backend.quit()
                    Keys.onReturnPressed: backend.quit()
                    Keys.onSpacePressed: backend.quit()
                    color: quit.containsMouse ? Theme.ember : Theme.muted
                    font.family: Theme.sans
                    font.variableAxes: Theme.labelAxes
                    font.pixelSize: 13
                    font.underline: activeFocus || quit.containsMouse
                    MouseArea { id: quit; anchors.fill: parent; anchors.margins: -6; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: backend.quit() }
                }
            }
        }
    }
}
