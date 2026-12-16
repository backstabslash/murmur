pragma Singleton
import QtQuick

QtObject {
    readonly property color ink: "#17141f"
    readonly property color dusk: "#201c29"
    readonly property color haze: "#2b2636"
    readonly property color rim: Qt.rgba(1, 1, 1, 0.07)
    readonly property color rimHover: Qt.rgba(1, 1, 1, 0.13)
    readonly property color paper: "#ece6da"
    readonly property color muted: "#9a93a8"
    readonly property color spent: "#6a637a"
    readonly property color lamp: "#f4b77e"
    readonly property color ember: "#e58a5e"
    readonly property color shade: "#07060a"

    readonly property int scheme: backend.display.theme
    readonly property color page: [ink, "#202224", "#f7edd9", "#000000"][scheme]
    readonly property color type: ["#e6e1ea", "#eeeef0", "#30271e", "#ffffff"][scheme]
    readonly property color emphasis: ["#ffca94", "#94e6d5", "#863200", "#ffef49"][scheme]
    readonly property color pageRim: [rimHover, rimHover, Qt.rgba(0, 0, 0, 0.12), Qt.rgba(1, 1, 1, 0.45)][scheme]
    readonly property bool motion: backend.display.motion === 1

    // the reader's player deck, matched to the page color
    readonly property color deckTop: ["#2b2634", "#2d3033", "#eee2c9", "#111111"][scheme]
    readonly property color deckBottom: ["#211d29", "#25272a", "#e7d8bb", "#000000"][scheme]
    readonly property color deckRim: [rim, rim, Qt.rgba(0, 0, 0, 0.08), Qt.rgba(1, 1, 1, 0.45)][scheme]
    readonly property color deckText: [paper, "#eeeef0", "#30271e", "#ffffff"][scheme]
    readonly property color deckSoft: ["#bcb5c9", "#b6b9bf", "#6a5a48", "#e8e8e8"][scheme]
    readonly property color deckIcon: [muted, "#9b9fa6", "#7a6853", "#ffffff"][scheme]
    readonly property color deckIdle: ["#7a7290", "#767b82", "#887352", "#8c8c8c"][scheme]
    readonly property color deckCore: ["#ffd9b0", "#c9f5ec", "#c8682a", "#fff7a8"][scheme]
    readonly property color deckLit: [lamp, "#94e6d5", "#983b06", "#ffef49"][scheme]
    readonly property color deckLitEnd: [ember, "#5fcbb6", "#7f2c00", "#ffef49"][scheme]
    readonly property color deckLitHover: ["#ffd4a6", "#b8f2e6", "#ad4a10", "#fff7a8"][scheme]
    readonly property color deckLitInk: [ink, "#10201c", "#fff6e6", "#000000"][scheme]
    readonly property color deckHover: scheme === 2 ? "black" : "white"

    readonly property string serif: "Literata"
    readonly property string sans: "Bricolage Grotesque"

    readonly property var labelAxes: ({ "wght": 500, "opsz": 16 })

    readonly property int fast: motion ? 140 : 0
    readonly property int medium: motion ? 240 : 0
    readonly property int slow: motion ? 420 : 0

    function ago(stamp, now) {
        const minutes = Math.floor((now - stamp) / 60)
        if (minutes < 1) return "just now"
        if (minutes < 60) return minutes + " min ago"
        return "at " + Qt.formatTime(new Date(stamp * 1000), "hh:mm")
    }

    function clock(seconds) {
        const s = Math.max(0, Math.round(seconds))
        return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0")
    }
}
