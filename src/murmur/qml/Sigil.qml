import QtQuick

// A voiceprint: rays whose lengths come from the style dimensions where Kokoro's voices differ most
Canvas {
    id: sigil
    property var points: []
    property bool lit: false
    property real pulse: 0
    property color core: "#ffd9b0"
    property color glow: Theme.lamp
    property color edge: Theme.ember
    property color dim: Theme.paper
    onPointsChanged: requestPaint()
    onGlowChanged: requestPaint()
    onDimChanged: requestPaint()
    onLitChanged: requestPaint()
    onPulseChanged: requestPaint()

    onPaint: {
        const ctx = getContext("2d")
        ctx.reset()
        const cx = width / 2, cy = height / 2, R = Math.min(width, height) / 2 - 1.5
        const n = points.length || 22
        const inner = R * 0.3
        ctx.lineCap = "round"
        ctx.lineWidth = Math.max(1.6, R / 9)
        const g = ctx.createRadialGradient(cx, cy, inner, cx, cy, R)
        g.addColorStop(0, core)
        g.addColorStop(0.5, glow)
        g.addColorStop(1, edge)
        ctx.strokeStyle = lit ? g : Qt.alpha(dim, points.length ? 0.34 : 0.1)
        for (let i = 0; i < n; i++) {
            const a = i / n * Math.PI * 2 - Math.PI / 2
            const v = points.length ? points[i] : 0.5
            const wobble = pulse * 0.22 * (i % 3 === 0 ? 1 : 0.45)
            const r = inner + (R - inner) * Math.min(1, v * (1 + wobble))
            ctx.beginPath()
            ctx.moveTo(cx + Math.cos(a) * inner, cy + Math.sin(a) * inner)
            ctx.lineTo(cx + Math.cos(a) * r, cy + Math.sin(a) * r)
            ctx.stroke()
        }
        ctx.fillStyle = lit ? glow : Qt.alpha(dim, 0.3)
        ctx.beginPath()
        ctx.arc(cx, cy, inner * 0.45, 0, Math.PI * 2)
        ctx.fill()
    }
}
