import QtQuick
import Quickshell.Io

Item {
    id: root
    property string omarchyPath: ""
    property var shell: null
    property var manifest: null
    property bool offered: false

    onManifestChanged: {
        if (manifest && !offered) {
            offered = true
            offer.running = true
        }
    }

    Process {
        id: offer
        command: ["/usr/bin/python3", "-I",
                  decodeURIComponent(String(Qt.resolvedUrl("switcher.py")).replace(/^file:\/\//, "")),
                  "offer"]
    }
}
