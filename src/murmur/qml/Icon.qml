import QtQuick
import QtQuick.Shapes

// Small line icons drawn in a 20x20 box so they take the palette and scale crisply
Shape {
    id: icon
    property string name: "pause"
    property color color: Theme.paper
    width: 20; height: 20
    preferredRendererType: Shape.CurveRenderer

    ShapePath {
        strokeColor: icon.name === "play" || icon.name === "stop" ? "transparent" : icon.color
        fillColor: icon.name === "play" || icon.name === "stop" || icon.name === "pause" ? icon.color : "transparent"
        strokeWidth: icon.name === "pause" ? 0 : 1.6
        capStyle: ShapePath.RoundCap
        joinStyle: ShapePath.RoundJoin
        PathSvg {
            path: ({
                pause: "M6 4.5 h2.4 a0.8 0.8 0 0 1 0.8 0.8 v9.4 a0.8 0.8 0 0 1 -0.8 0.8 h-2.4 a0.8 0.8 0 0 1 -0.8 -0.8 v-9.4 a0.8 0.8 0 0 1 0.8 -0.8 z M11.6 4.5 h2.4 a0.8 0.8 0 0 1 0.8 0.8 v9.4 a0.8 0.8 0 0 1 -0.8 0.8 h-2.4 a0.8 0.8 0 0 1 -0.8 -0.8 v-9.4 a0.8 0.8 0 0 1 0.8 -0.8 z",
                play: "M7 5 q0 -1.2 1.1 -0.6 l7.4 4.9 q1 0.7 0 1.4 l-7.4 4.9 q-1.1 0.6 -1.1 -0.6 z",
                stop: "M6.4 5 h7.2 a1.4 1.4 0 0 1 1.4 1.4 v7.2 a1.4 1.4 0 0 1 -1.4 1.4 h-7.2 a1.4 1.4 0 0 1 -1.4 -1.4 v-7.2 a1.4 1.4 0 0 1 1.4 -1.4 z",
                previous: "M5 4v12 M15 5l-7 5 7 5z",
                next: "M15 4v12 M5 5l7 5-7 5z",
                repeat: "M4 9a6.3 6.3 0 1 1 1.1 5 M4 4v5h5",
                tune: "M4 6 h7 M15 6 h1 M13 4 v4 M4 14 h2 M10 14 h6 M8 12 v4",
                close: "M5.5 5.5 L14.5 14.5 M14.5 5.5 L5.5 14.5"
            })[icon.name] || ""
        }
    }
}
