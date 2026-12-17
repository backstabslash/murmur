import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import QtQuick.Window

Window {
    id: reader
    title: "murmur"
    readonly property bool expanded: backend.article && backend.display.articles && backend.display.lines > 0
    width: Math.min(Screen.desktopAvailableWidth, expanded ? Math.max(760, backend.display.width) : backend.display.width)
    height: 2 * stage.anchors.margins + (viewport.visible ? viewport.frameHeight + (expanded ? 24 : 40) : 7) + deck.height + 7
    color: "transparent"
    // a tool window keeps it off the Windows taskbar; on macOS it would hide whenever another app is active
    flags: (Qt.platform.os === "windows" ? Qt.Tool : Qt.Window) | Qt.FramelessWindowHint
           | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
           // macOS would outline the shadow drawn below with one of its own
           | Qt.NoDropShadowWindowHint
    visible: false

    readonly property bool shown: backend.readerShown
    readonly property string st: backend.state
    // the voice name and speed make way for download progress and errors
    readonly property string eta: {
        const left = backend.total - backend.elapsed
        const minutes = Math.round(left / 60)
        return left <= 0 ? "" : minutes < 1 ? "<1 min left" : minutes < 60 ? "~" + minutes + " min left"
            : "~" + Math.floor(minutes / 60) + " h " + minutes % 60 + " min left"
    }
    readonly property bool busy: st === "downloading" || st === "loading" || st === "error"
    // Wayland compositors place windows themselves, KDE's from the rule and script setup writes
    property bool pinned: false

    function pin() {
        if (pinned) {
            const area = backend.screenArea()
            x = area.x + area.width - width - 8
            y = area.y + area.height - height - 8
        } else if (visible && Qt.platform.pluginName !== "wayland") {
            // a long article grows a dragged reader, so keep it on its screen
            x = Math.max(Screen.virtualX, Math.min(x, Screen.virtualX + Screen.width - width))
            y = Math.max(Screen.virtualY, Math.min(y, Screen.virtualY + Screen.height - height))
        }
    }
    // the size settles after showing, so the corner holds until the reader is dragged
    onWidthChanged: pin()
    onHeightChanged: pin()

    onShownChanged: {
        if (shown) {
            exit.stop()
            if (!visible && Qt.platform.pluginName !== "wayland") {
                pinned = true
                pin()
            }
            visible = true
            enter.restart()
        } else {
            enter.stop()
            exit.restart()
        }
    }

    ParallelAnimation {
        id: enter
        NumberAnimation { target: stage; property: "opacity"; from: 0; to: 1; duration: Theme.motion ? 260 : 0; easing.type: Easing.OutCubic }
        NumberAnimation { target: lift; property: "y"; from: 12; to: 0; duration: Theme.motion ? 220 : 0; easing.type: Easing.OutCubic }
    }
    SequentialAnimation {
        id: exit
        ParallelAnimation {
            NumberAnimation { target: stage; property: "opacity"; to: 0; duration: Theme.motion ? 180 : 0; easing.type: Easing.OutCubic }
            NumberAnimation { target: lift; property: "y"; to: 6; duration: Theme.motion ? 180 : 0; easing.type: Easing.OutCubic }
        }
        ScriptAction { script: reader.visible = false }
    }

    Item {
        id: stage
        anchors.fill: parent
        anchors.margins: 14
        opacity: 0
        transform: Translate { id: lift }

        HoverHandler { id: hover }
        DragHandler {
            target: null
            onActiveChanged: if (active) { reader.pinned = false; reader.startSystemMove() }
        }
        TapHandler { acceptedButtons: Qt.RightButton; onTapped: backend.openSettings() }

        Rectangle {
            id: plate
            anchors.fill: parent
            radius: 21
            color: Theme.page
            border.color: Theme.pageRim
        }
        MultiEffect {
            source: plate
            anchors.fill: plate
            z: -1
            shadowEnabled: true
            shadowColor: "#9907040c"
            shadowBlur: 0.6
            shadowVerticalOffset: 4
        }

        ReadingText {
            id: viewport
            passage: true
            visible: backend.display.lines > 0
            // large text with many lines would run past the bottom of a small or scaled-up screen
            lines: Math.max(1, Math.min(reader.expanded ? 15 : backend.display.lines,
                                        Math.floor((Screen.desktopAvailableHeight - 200) / (lineHeight || 30))))
            y: reader.expanded ? 16 + Math.max(0, Math.round((frameHeight - height) / 2)) : 20
            width: parent.width
            text: backend.text
            wordStart: backend.wordStart
            wordEnd: backend.wordEnd
            onJump: (pos) => backend.jumpToPosition(pos)
        }

        Rectangle {
            id: deck
            opacity: backend.display.controls && viewport.visible && !hover.hovered && reader.st === "speaking" ? 0 : 1
            Behavior on opacity { enabled: Theme.motion; NumberAnimation { duration: 200 } }
            anchors.bottom: parent.bottom
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottomMargin: 7
            width: parent.width - 14
            height: 90
            radius: 15
            gradient: Gradient {
                GradientStop { position: 0; color: Theme.deckTop }
                GradientStop { position: 1; color: Theme.deckBottom }
            }
            border.color: Theme.deckRim

            Text {
                id: elapsed
                x: 18
                anchors.verticalCenter: wave.verticalCenter
                text: Theme.clock(wave.preview >= 0 ? wave.preview : backend.elapsed)
                color: Theme.deckLit
                font.family: Theme.sans
                font.pixelSize: 13
                font.features: { "tnum": 1 }
            }
            Waveform {
                id: wave
                y: 3
                anchors.left: elapsed.right
                anchors.right: duration.left
                anchors.margins: 14
                height: 34
                envelope: backend.envelope
                step: backend.envelopeStep
                elapsed: backend.elapsed
                total: backend.total
                onSeek: (f) => backend.seek(f)
            }
            Text {
                id: duration
                anchors.right: parent.right
                anchors.rightMargin: 18
                anchors.verticalCenter: wave.verticalCenter
                text: Theme.clock(backend.total)
                color: Theme.deckSoft
                font: elapsed.font
            }

            Row {
                x: 18
                anchors.verticalCenter: controls.verticalCenter
                spacing: 9
                readonly property real labelSpace: controls.x - x - 8 - speedLabel.implicitWidth
                                                   - (status.text ? status.implicitWidth + spacing : 0)
                // one baseline for every label, with capitals centered on the sigil
                readonly property real labelBaseline: height / 2 + Math.round(nameMetrics.capitalHeight / 2)
                FontMetrics { id: nameMetrics; font: voiceName.font }
                Sigil {
                    visible: voiceName.visible && parent.labelSpace >= width + voiceName.implicitWidth + 2 * parent.spacing
                    width: 32; height: 32
                    anchors.verticalCenter: parent.verticalCenter
                    points: {
                        if (!Theme.motion) return []
                        return backend.levels.map(v => 0.35 + 0.65 * v)
                    }
                    lit: true
                    core: Theme.deckCore
                    glow: Theme.deckLit
                    edge: Theme.deckLitEnd
                    pulse: Theme.motion && reader.st === "speaking" ? backend.level : 0
                    Behavior on pulse { NumberAnimation { duration: 100 } }
                }
                Text {
                    id: voiceName
                    anchors.baseline: parent.top
                    anchors.baselineOffset: parent.labelBaseline
                    visible: !reader.busy && parent.labelSpace >= implicitWidth + parent.spacing
                    text: backend.voice.slice(3, 4).toUpperCase() + backend.voice.slice(4)
                    color: Theme.deckText
                    font.family: Theme.sans
                    font.pixelSize: 16
                    font.weight: Font.DemiBold
                }
                Text {
                    id: speedLabel
                    anchors.baseline: parent.top
                    anchors.baselineOffset: parent.labelBaseline
                    visible: !reader.busy
                    text: backend.speed.toFixed(backend.speed * 10 % 1 ? 2 : 1) + "×"
                    color: Theme.deckLit
                    font.family: Theme.sans
                    font.pixelSize: 14
                }
                Text {
                    id: status
                    anchors.baseline: parent.top
                    anchors.baselineOffset: parent.labelBaseline
                    text: ({
                        downloading: "Downloading voice " + Math.round(backend.download * 100) + "%",
                        loading: "Loading voice",
                        thinking: "Preparing audio",
                        speaking: reader.eta,
                        paused: reader.eta ? "Paused, " + reader.eta : "Paused",
                        error: backend.error
                    })[reader.st] || ""
                    color: reader.st === "error" ? Theme.deckLitEnd : Theme.deckSoft
                    font.family: Theme.sans
                    font.pixelSize: 14
                    elide: Text.ElideRight
                    wrapMode: Text.Wrap
                    maximumLineCount: 2
                    lineHeight: 0.95
                    width: Math.max(0, controls.x - parent.x - x - 8)
                    HoverHandler { id: statusHover }
                    Tip {
                        visible: statusHover.hovered && status.truncated
                        width: Math.min(implicitWidth, reader.width - 40)
                        text: status.text
                    }
                }
            }

            Row {
                id: controls
                anchors.right: parent.right
                anchors.rightMargin: 9
                anchors.bottom: parent.bottom
                anchors.bottomMargin: 9
                spacing: 3
                IconButton {
                    deck: true
                    visible: backend.canResume
                    icon: "history"
                    tip: "Return to previous reading"
                    onClicked: backend.resume()
                }
                IconButton {
                    deck: true
                    visible: backend.canSkim && reader.st !== "error"
                    icon: "skim"
                    accent: backend.skimming
                    Accessible.checkable: true
                    Accessible.checked: backend.skimming
                    tip: backend.skimming ? "Read in full from here" : "Skim paragraph openings"
                    onClicked: backend.toggleSkim()
                }
                IconButton { deck: true; visible: reader.st !== "error"; icon: "previous"; tip: "Previous sentence"; onClicked: backend.sentence(-1) }
                IconButton { deck: true; visible: reader.st !== "error"; icon: "repeat"; tip: "Repeat sentence"; onClicked: backend.sentence(0) }
                IconButton { deck: true; visible: reader.st !== "error"; icon: "next"; tip: "Next sentence"; onClicked: backend.sentence(1) }
                IconButton { deck: true; visible: reader.st === "error"; icon: "repeat"; tip: "Try again"; onClicked: backend.retry() }
                IconButton { deck: true; icon: "tune"; tip: "Settings"; onClicked: backend.openSettings() }
                IconButton { deck: true; icon: "stop"; tip: "Stop"; onClicked: backend.stop() }
                IconButton {
                    deck: true
                    icon: reader.st === "paused" ? "play" : "pause"
                    tip: reader.st === "paused" ? "Resume" : "Pause"
                    accent: true
                    visible: reader.st !== "error"
                    onClicked: backend.togglePause()
                }
            }
        }
    }
}
