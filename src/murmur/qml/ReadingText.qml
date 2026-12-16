import QtQuick

Item {
    id: view
    property bool passage: false
    function shade() {
        if (passage) backend.shadeSkim(body.textDocument, Theme.type, Qt.alpha(Theme.type, 0.53), Theme.emphasis)
    }
    property string text: ""
    property int wordStart: -1
    property int wordEnd: -1
    property int lines: 5
    readonly property int spacing: backend.display.spacing
    function spaceLines() {
        backend.spaceLines(body.textDocument, 100 + spacing * 12)
        shade()
        Qt.callLater(measure)
    }
    onSpacingChanged: Qt.callLater(spaceLines)
    Component.onCompleted: Qt.callLater(spaceLines)
    property int firstLine: 0
    property int activeLine: -1
    property int activeLines: 1
    readonly property var phrases: backend.highlight === "phrase" ? groupPhrases(text, backend.speed) : []
    property var starts: [0]
    function measure() {
        starts = backend.lineStarts(body.textDocument)
        firstLine = Math.min(firstLine, lastPage)
        activeLine = -1
        follow()
    }
    function lineAt(pos) {
        let lo = 0, hi = starts.length
        while (lo < hi) {
            const mid = (lo + hi) >> 1
            if (starts[mid] <= pos) lo = mid + 1
            else hi = mid
        }
        return Math.max(0, lo - 1)
    }
    function lineTop(line) {
        return line < 0 ? 0 : line >= starts.length || starts[line] > body.length ? body.contentHeight : body.positionToRectangle(starts[line]).y
    }
    function lineBottom(line) {
        if (line < 0 || line >= starts.length || starts[line] > body.length) return body.contentHeight
        const rect = body.positionToRectangle(starts[line])
        return rect.y + rect.height
    }
    readonly property real frameHeight: Math.ceil(Math.min(body.contentHeight, lines * lineHeight))
    readonly property int lastPage: {
        let line = Math.max(0, starts.length - lines)
        while (line < starts.length - 1 && body.contentHeight - lineTop(line) > frameHeight) line++
        return line
    }
    readonly property int pageEnd: {
        let end = Math.min(starts.length, firstLine + lines)
        while (end > firstLine + 1 && lineBottom(end - 1) - offset > frameHeight) end--
        while (end < starts.length && lineBottom(end) - offset <= frameHeight) end++
        return end
    }
    readonly property real lineHeight: body.contentHeight / Math.max(1, body.lineCount)
    readonly property real offset: lineTop(firstLine)
    signal jump(int position)
    // short texts shrink the window instead of floating in empty lines
    height: Math.ceil(lineBottom(pageEnd - 1) - offset)
    clip: true

    function follow() {
        if (wordStart < 0 || wordEnd > body.length || wordEnd <= wordStart || !lineHeight) {
            activeLine = -1
            body.deselect()
            return
        }
        let start = wordStart
        let end = wordEnd
        if (phrases.length) {
            let lo = 0, hi = phrases.length
            while (lo < hi) {
                const mid = Math.floor((lo + hi) / 2)
                if (phrases[mid].end <= wordStart) lo = mid + 1
                else hi = mid
            }
            if (lo < phrases.length) {
                start = phrases[lo].start
                end = phrases[lo].end
            }
        }
        const line = lineAt(start)
        const last = lineAt(end - 1)
        const span = last - line + 1
        const focus = span > lines ? lineAt(wordStart) : line
        if (focus !== activeLine || span !== activeLines || firstLine > lastPage) {
            activeLine = focus
            activeLines = span
            const bottom = span > lines ? focus : last
            if (!browsing.running && (focus < firstLine || bottom >= pageEnd - 1 || firstLine > lastPage))
                firstLine = Math.max(0, Math.min(lastPage, focus - Math.floor((lines - Math.min(span, lines)) / 2)))
        }
        if (backend.highlight === "line")
            body.deselect()
        else if (body.selectionStart !== start || body.selectionEnd !== end)
            body.select(start, end)
    }

    // Balance each clause across roughly one second of speech per group.
    readonly property var joiners: new Set(["a", "an", "the", "and", "or", "but", "nor", "of", "to", "in", "on", "at",
        "by", "for", "with", "from", "as", "into", "onto", "than", "that", "if", "so", "my", "your", "our", "their",
        "his", "her", "its", "this", "these", "those", "is", "are", "was", "were", "be", "not", "no"])
    function groupPhrases(text, speed) {
        const groups = []
        const target = Math.max(3, Math.round(speed * 2.7))
        const pattern = /\S+/g
        const clause = []
        function flush() {
            const count = Math.max(1, Math.round(clause.length / target))
            let first = 0
            for (let i = 0; i < count; i++) {
                let next = Math.round((i + 1) * clause.length / count)
                // a phrase never ends on "the" or "of"; the word joins the next phrase
                while (next < clause.length && next - 1 > first && joiners.has(clause[next - 1][0].toLowerCase()))
                    next--
                if (next <= first) continue
                groups.push({start: clause[first].index, end: clause[next - 1].index + clause[next - 1][0].length})
                first = next
            }
            clause.length = 0
        }
        let match
        while ((match = pattern.exec(text)) !== null) {
            clause.push(match)
            if (/[.!?]["'”’)]*$/.test(match[0]) || text[pattern.lastIndex] === "\n"
                    || (clause.length >= 2 && /[,;:]$/.test(match[0])))
                flush()
        }
        if (clause.length) flush()
        return groups
    }

    onWordStartChanged: Qt.callLater(follow)
    onWordEndChanged: Qt.callLater(follow)
    onWidthChanged: Qt.callLater(measure)
    onLinesChanged: Qt.callLater(measure)
    onTextChanged: {
        starts = [0]
        firstLine = 0
        activeLine = -1
        Qt.callLater(spaceLines)
    }
    Connections {
        target: backend
        function onSkimChanged() { Qt.callLater(view.shade) }
        function onSettingsChanged() { Qt.callLater(view.follow) }
        function onStateChanged() { if (backend.state === "speaking" && browsing.running) browsing.triggered() }
    }

    // scrolling back to re-read holds the view for a few seconds before it follows the voice again,
    // and for as long as the reading is paused
    Timer {
        id: browsing
        interval: 4000
        onTriggered: {
            if (backend.state === "paused") { restart(); return }
            stop()
            view.activeLine = -1
            view.follow()
        }
    }
    property real wheelSum: 0
    WheelHandler {
        target: null
        onWheel: (ev) => {
            view.wheelSum += ev.angleDelta.y
            const steps = Math.trunc(view.wheelSum / 120)
            if (!steps) return
            view.wheelSum -= steps * 120
            view.firstLine = Math.max(0, Math.min(view.lastPage, view.firstLine - steps))
            browsing.restart()
        }
    }

    Item {
        width: parent.width
        height: body.height
        y: Math.round(Math.max(0, (view.height - height) / 2) - view.offset)
        Behavior on y { NumberAnimation { duration: Theme.motion ? 220 : 0; easing.type: Easing.OutCubic } }

        Rectangle {
            id: band
            visible: view.activeLine >= 0
            x: 13
            y: Math.round(view.lineTop(view.activeLine))
            width: parent.width - 26
            readonly property int last: view.activeLine + (view.activeLines > view.lines ? 0 : view.activeLines - 1)
            height: {
                if (!visible || last >= view.starts.length || view.starts[last] > body.length) return 0
                const rect = body.positionToRectangle(view.starts[last])
                return rect.y + rect.height - y
            }
            radius: 6
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0; color: Qt.alpha(Theme.emphasis, 0.13) }
                GradientStop { position: 1; color: Qt.alpha(Theme.emphasis, 0.04) }
            }
            Rectangle {
                anchors.verticalCenter: parent.verticalCenter
                width: 3; height: parent.height - 12; radius: 2
                color: Theme.emphasis
            }
        }

        TextEdit {
            id: body
            text: view.text
            x: 30
            width: parent.width - 60
            readOnly: true
            selectByMouse: false
            activeFocusOnPress: false
            persistentSelection: true
            wrapMode: TextEdit.Wrap
            textFormat: TextEdit.PlainText
            font.family: backend.readerFont
            font.pixelSize: backend.readerSize
            font.variableAxes: backend.readerFont === Theme.sans ? { "wght": 450, "opsz": 16 } : {}
            font.hintingPreference: Font.PreferVerticalHinting
            font.letterSpacing: view.spacing * backend.readerSize * 0.025
            font.wordSpacing: view.spacing * backend.readerSize * 0.09
            onContentHeightChanged: Qt.callLater(view.measure)
            onLineCountChanged: Qt.callLater(view.measure)
            onFontChanged: Qt.callLater(view.spaceLines)
            color: Theme.type
            onColorChanged: Qt.callLater(view.shade)
            // a tint behind the phrase marks it without relying on hue alone
            selectionColor: Qt.alpha(Theme.emphasis, Theme.scheme === 2 ? 0.14 : 0.2)
            selectedTextColor: Theme.emphasis

            TapHandler {
                onDoubleTapped: (point) => view.jump(body.positionAt(point.position.x, point.position.y))
            }
        }

        Repeater {
            model: band.visible && backend.display.focus ? 2 : 0
            Rectangle {
                // inset so the dimming doesn't cover the window border
                x: 1
                width: parent.width - 2
                y: index ? band.y + band.height : 0
                height: Math.max(0, index ? body.height - y : band.y)
                color: Theme.page
                opacity: backend.display.focus * (Theme.scheme === 2 ? 0.15 : 0.2)
            }
        }
    }
}
