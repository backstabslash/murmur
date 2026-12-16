// Wayland clients can't move themselves, so keep the reader's bottom-right corner in place as it grows and shrinks.
let anchor = null;

function place(window) {
    const area = workspace.clientArea(KWin.PlacementArea, window);
    const g = window.frameGeometry;
    const right = Math.min(anchor.x, area.x + area.width);
    const bottom = Math.min(anchor.y, area.y + area.height);
    const x = Math.max(area.x, right - g.width);
    const y = Math.max(area.y, bottom - g.height);
    if (x !== g.x || y !== g.y)
        window.frameGeometry = { x: x, y: y, width: g.width, height: g.height };
}

function track(window) {
    if (window.resourceClass !== "murmur" || window.caption !== "murmur")
        return;
    let g = window.frameGeometry;
    let width = g.width, height = g.height;
    if (anchor === null)
        anchor = { x: g.x + g.width, y: g.y + g.height };
    place(window);
    window.frameGeometryChanged.connect(() => {
        g = window.frameGeometry;
        if (g.width === width && g.height === height) {
            anchor = { x: g.x + g.width, y: g.y + g.height };
            return;
        }
        width = g.width;
        height = g.height;
        place(window);
    });
}

workspace.windowList().forEach(track);
workspace.windowAdded.connect(track);
