import QtQuick

Flickable {
    id: pane
    property bool displayOptions: false
    onDisplayOptionsChanged: contentY = 0
    onVisibleChanged: if (!visible) sampleTimer.stop()
    contentHeight: contents.height + 30
    clip: true
    boundsBehavior: Flickable.StopAtBounds

    component Label: Text {
        color: Theme.paper
        font.family: Theme.sans
        font.pixelSize: 17
        font.weight: Font.DemiBold
    }

    Column {
        id: contents
        width: pane.width
        spacing: 14

        Item {
            width: parent.width
            height: 38
            Label {
                anchors.verticalCenter: parent.verticalCenter
                text: "Reading preview"
                font.pixelSize: 20
            }
            Row {
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                spacing: 8
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: sampleTimer.running ? "Pause preview" : "Try highlighting"
                    color: Theme.muted
                    font.family: Theme.sans
                    font.variableAxes: Theme.labelAxes
                    font.pixelSize: 14
                }
                IconButton {
                    width: 36; height: 36
                    icon: sampleTimer.running ? "pause" : "play"
                    tip: sampleTimer.running ? "Pause preview" : "Play preview"
                    accent: true
                    onClicked: sampleTimer.running = !sampleTimer.running
                }
            }
        }

        Rectangle {
            width: parent.width
            height: 206
            radius: 19
            color: Theme.page
            border.color: Theme.pageRim

            ReadingText {
                id: sample
                anchors.centerIn: parent
                width: parent.width
                lines: Math.max(2, Math.floor(170 / (lineHeight || 30)))
                text: "It was still dark when we reached the fishing harbor. A ribbon of light stretched across the water. The first gulls circled above the boats."
                readonly property var words: text.split(" ")
                property int index: 14
                wordStart: index ? words.slice(0, index).join(" ").length + 1 : 0
                wordEnd: wordStart + words[index].length
                onJump: (pos) => index = Math.min(words.length - 1, text.slice(0, pos).split(" ").length - 1)
            }
            Timer {
                id: sampleTimer
                interval: (/[.,]$/.test(sample.words[sample.index]) ? 560 : 370) / backend.speed
                repeat: true
                onTriggered: sample.index = (sample.index + 1) % sample.words.length
            }
        }

        Column {
            width: parent.width
            visible: pane.displayOptions
            spacing: 8

            Repeater {
                model: [
                    { key: "theme", label: "Page color", choices: ["Midnight", "Charcoal", "Paper", "Contrast"] },
                    { key: "spacing", label: "Text spacing", choices: ["Standard", "Open", "Wide"] },
                    { key: "focus", label: "Dim other lines", choices: ["Off", "Soft", "Strong"] },
                    { key: "timing", label: "Highlight timing", choices: ["Earlier", "In sync", "Later"], values: [150, 0, -150] },
                    { key: "width", label: "Window width", choices: ["Narrow", "Standard", "Wide"], values: [520, 600, 760] },
                    { key: "lines", label: "Visible lines", choices: ["Audio only", "3", "5", "7"], values: [0, 3, 5, 7] },
                    { key: "articles", label: "Long articles", choices: ["Use window settings", "Expand"] },
                    { key: "controls", label: "Player controls", choices: ["Always visible", "Fade while reading"] },
                    { key: "motion", label: "Motion", choices: ["Reduced", "Full"] }
                ]
                Item {
                    width: contents.width
                    height: 41
                    Label {
                        anchors.verticalCenter: parent.verticalCenter
                        text: modelData.label
                        font.pixelSize: 15
                    }
                    Segmented {
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        height: 36
                        pad: 22
                        options: modelData.choices
                        label: modelData.label
                        current: modelData.values ? modelData.values.indexOf(backend.display[modelData.key])
                                                  : backend.display[modelData.key]
                        onChosen: (i) => backend.setDisplay(modelData.key, modelData.values ? modelData.values[i] : i)
                    }
                }
            }
        }

        Column {
            width: parent.width
            visible: !pane.displayOptions
            spacing: 14

            Label { text: "Typeface" }
            Row {
                spacing: 10
                Repeater {
                    model: [Theme.serif, Theme.sans, "OpenDyslexic"]
                    Rectangle {
                        id: fontChoice
                        readonly property bool chosen: backend.readerFont === modelData
                        width: (contents.width - 20) / 3
                        height: 94
                        radius: 14
                        color: chosen ? "#362b2d" : mouse.containsMouse ? Theme.haze : Theme.dusk
                        border.color: activeFocus ? Theme.paper : chosen ? Theme.lamp : Theme.rim
                        border.width: activeFocus ? 2 : 1
                        activeFocusOnTab: true
                        Accessible.role: Accessible.RadioButton
                        Accessible.name: modelData
                        Accessible.checked: chosen
                        Accessible.onPressAction: backend.setReaderFont(modelData)
                        Keys.onSpacePressed: backend.setReaderFont(modelData)
                        Keys.onReturnPressed: backend.setReaderFont(modelData)
                        Behavior on color { ColorAnimation { duration: Theme.fast } }
                        Text {
                            anchors.horizontalCenter: parent.horizontalCenter
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.verticalCenterOffset: -13
                            text: "Aa"
                            font.family: modelData
                            font.pixelSize: 31
                            font.variableAxes: modelData === Theme.sans ? { "wght": 450, "opsz": 16 } : {}
                            color: fontChoice.chosen ? Theme.lamp : Theme.paper
                        }
                        Text {
                            anchors.horizontalCenter: parent.horizontalCenter
                            anchors.bottom: parent.bottom
                            anchors.bottomMargin: 12
                            width: parent.width - 12
                            horizontalAlignment: Text.AlignHCenter
                            fontSizeMode: Text.HorizontalFit
                            minimumPixelSize: 10
                            text: modelData
                            font.family: Theme.sans
                            font.variableAxes: Theme.labelAxes
                            font.pixelSize: 14
                            color: fontChoice.chosen ? Theme.paper : "#bcb5c9"
                        }
                        MouseArea {
                            id: mouse
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: backend.setReaderFont(modelData)
                        }
                    }
                }
            }

            Item {
                width: parent.width
                height: 64
                Label { text: "Text size" }
                Label {
                    anchors.right: parent.right
                    text: backend.readerSize + " px"
                    color: Theme.lamp
                }
                Dial {
                    anchors.bottom: parent.bottom
                    width: parent.width
                    Accessible.name: "Text size, " + value + " pixels"
                    from: 16; to: 30; stepSize: 1
                    mark: 20
                    value: backend.readerSize
                    onMoved: (v) => backend.setReaderSize(v)
                }
            }

            Label { text: "Highlight" }
            Segmented {
                id: modes
                label: "Highlight"
                readonly property var values: ["phrase", "line", "word"]
                options: ["Phrase", "Line", "Word"]
                current: values.indexOf(backend.highlight)
                onChosen: (i) => backend.setHighlight(values[i])
                height: 38
                pad: 40
            }
            Text {
                width: parent.width
                wrapMode: Text.Wrap
                text: ["Follow a few words at a time. Faster voices highlight longer phrases.",
                       "Follow the shaded line without changing the color of individual words.",
                       "Follow each word as the narrator says it."][modes.current]
                font.family: Theme.sans
                font.variableAxes: Theme.labelAxes
                font.pixelSize: 14
                color: "#bcb5c9"
            }
        }
    }
}
