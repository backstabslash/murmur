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
                headphones: "M3 15v-5a7 7 0 0 1 14 0v5 M2 11q0-1 1-1h2q1 0 1 1v5q0 1-1 1H3q-1 0-1-1Z M14 11q0-1 1-1h2q1 0 1 1v5q0 1-1 1h-2q-1 0-1-1Z",
                cloud: "M6 15.5h8.5a3.25 3.25 0 0 0 .3-6.5a5 5 0 0 0-9.6.3a3.1 3.1 0 0 0 .8 6.2Z",
                bookmark: "M5 3.5Q5 2.5 6 2.5H14Q15 2.5 15 3.5V17L10 13.5L5 17Z",
                folder: "M2 6V5q0-1.5 1.5-1.5H8L10 6h6.5Q18 6 18 7.5v7q0 1.5-1.5 1.5h-13Q2 16 2 14.5Z M2 8.5h16",
                link: "M8 12l4-4 M7 8l-2 2a4 4 0 0 0 5.6 5.6l2-2 M13 12l2-2a4 4 0 0 0-5.6-5.6l-2 2",
                pause: "M6 4.5 h2.4 a0.8 0.8 0 0 1 0.8 0.8 v9.4 a0.8 0.8 0 0 1 -0.8 0.8 h-2.4 a0.8 0.8 0 0 1 -0.8 -0.8 v-9.4 a0.8 0.8 0 0 1 0.8 -0.8 z M11.6 4.5 h2.4 a0.8 0.8 0 0 1 0.8 0.8 v9.4 a0.8 0.8 0 0 1 -0.8 0.8 h-2.4 a0.8 0.8 0 0 1 -0.8 -0.8 v-9.4 a0.8 0.8 0 0 1 0.8 -0.8 z",
                play: "M7 5 q0 -1.2 1.1 -0.6 l7.4 4.9 q1 0.7 0 1.4 l-7.4 4.9 q-1.1 0.6 -1.1 -0.6 z",
                stop: "M6.4 5 h7.2 a1.4 1.4 0 0 1 1.4 1.4 v7.2 a1.4 1.4 0 0 1 -1.4 1.4 h-7.2 a1.4 1.4 0 0 1 -1.4 -1.4 v-7.2 a1.4 1.4 0 0 1 1.4 -1.4 z",
                previous: "M5 4v12 M15 5l-7 5 7 5z",
                next: "M15 4v12 M5 5l7 5-7 5z",
                history: "M7.5 4 L4 7.5 L7.5 11 M4 7.5 H12 a4.25 4.25 0 0 1 0 8.5 H8",
                skim: "M3 4h14 M3 8h7 M3 12h7 M3 16h14 M13 8l3 2-3 2",
                repeat: "M4 9a6.3 6.3 0 1 1 1.1 5 M4 4v5h5",
                tune: "M4 6 h7 M15 6 h1 M13 4 v4 M4 14 h2 M10 14 h6 M8 12 v4",
                close: "M5.5 5.5 L14.5 14.5 M14.5 5.5 L5.5 14.5",
                check: "M4 5q0-1.5 1.5-1.5h9Q16 3.5 16 5v10q0 1.5-1.5 1.5h-9Q4 16.5 4 15Z M7 10l2.2 2.2L13.2 8",
                tick: "M5 10.5l3.4 3.4L15 7.3",
                uncheck: "M4 5q0-1.5 1.5-1.5h9Q16 3.5 16 5v10q0 1.5-1.5 1.5h-9Q4 16.5 4 15Z"
            })[icon.name] || ""
        }
    }
}
