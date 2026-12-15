import QtQuick

// The reading's real loudness as bars; spoken bars fill with lamp light, unsynthesized time is a dotted line
Canvas {
    id: wave
    property var envelope: []
    property real elapsed: 0
    property real total: 1
    property real step: 0.08
    readonly property real preview: area.containsMouse ? total * area.mouseX / width : -1
    signal seek(real fraction)

    onEnvelopeChanged: requestPaint()
    onElapsedChanged: requestPaint()
    onTotalChanged: requestPaint()
    onWidthChanged: requestPaint()
    readonly property int scheme: Theme.scheme
    onSchemeChanged: requestPaint()

    onPaint: {
        const ctx = getContext("2d")
        ctx.reset()
        const bar = 2, gap = 2
        const slots = Math.floor((width + gap) / (bar + gap))
        const steps = Math.max(1, total / step)
        const played = total > 0 ? elapsed / total : 0
        const mid = height / 2
        const lit = ctx.createLinearGradient(0, 0, width, 0)
        lit.addColorStop(0, Theme.deckLit)
        lit.addColorStop(1, Theme.deckLitEnd)
        for (let i = 0; i < slots; i++) {
            const a = Math.floor(i * steps / slots)
            const b = Math.max(a + 1, Math.floor((i + 1) * steps / slots))
            const x = i * (bar + gap)
            if (a >= envelope.length) {
                ctx.fillStyle = i % 2 ? "transparent" : Theme.deckIdle
                ctx.fillRect(x, mid - 1, bar, 2)
                continue
            }
            let v = 0
            for (let k = a; k < b && k < envelope.length; k++) v = Math.max(v, envelope[k])
            const h = Math.max(2, Math.pow(v, 0.65) * (height - 14))
            const spoken = (i + 0.5) / slots <= played
            ctx.fillStyle = spoken ? lit : Theme.deckIdle
            ctx.beginPath()
            ctx.roundedRect(x, mid - h / 2, bar, h, 1, 1)
            ctx.fill()
        }
    }

    // playhead: with idle bars bright enough to see, color alone no longer separates played from unplayed
    Rectangle {
        visible: wave.preview < 0 && wave.total > 0
        x: Math.round(wave.width * Math.min(1, wave.elapsed / wave.total)) - 1
        anchors.verticalCenter: parent.verticalCenter
        width: 2; height: parent.height - 10; radius: 1
        color: Theme.deckText
    }
    Rectangle {
        visible: wave.preview >= 0
        x: Math.round(area.mouseX) - 1
        anchors.verticalCenter: parent.verticalCenter
        width: 2; height: parent.height - 6; radius: 1
        color: Theme.deckText
    }

    MouseArea {
        id: area
        hoverEnabled: true
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        onClicked: (m) => wave.seek(m.x / width)
    }
}
