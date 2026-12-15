import QtQuick

QtObject {
    id: root
    property Reader reader: Reader {}
    property Component settingsPage: Component { Settings {} }
    property var settings: null

    property Connections bridge: Connections {
        target: backend
        function onSettingsRequested() {
            if (!root.settings)
                root.settings = root.settingsPage.createObject(null)
            root.settings.show()
            root.settings.raise()
            root.settings.requestActivate()
            backend.setSettingsOpen(true)
        }
    }
}
