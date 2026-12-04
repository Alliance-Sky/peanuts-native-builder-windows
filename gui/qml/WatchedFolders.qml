// Developed by @davdxpx
import QtQuick

// Settings › Library › Watched folders: the folders whose new game files are offered, Add folder, Remove, and Downloads in one tap.
Card {
    id: card

    readonly property var w: backend.watched

    signal addWanted()

    pad: 6

    Setting {
        live: false
        pic: "search"
        title: "Watched folders"
        value: card.w.folders.length > 0 ? "A game file that lands here is offered to build, and an update to the devices that have the game."
             : "None yet. A game file you download is offered once its folder is watched."
        trailing: Push { text: "Add folder"; kind: "soft"; pic: "add"; implicitHeight: 38; onClicked: card.addWanted() }
    }
    Setting {
        visible: card.w.folders.length === 0
        live: false
        sub: true
        pic: "download"
        title: "Downloads"
        value: "The folder your browser saves to."
        trailing: Push { text: "Watch Downloads"; kind: "tonal"; implicitHeight: 38; onClicked: card.w.watchDownloads() }
    }
    Repeater {
        model: card.w.folders
        Setting {
            id: folderRow
            required property var modelData
            live: false
            sub: true
            pic: "folder"
            title: modelData.path
            value: modelData.words
            trailing: Push {
                text: "Remove"
                kind: "quiet"
                implicitHeight: 38
                Accessible.name: "Remove " + folderRow.modelData.path
                onClicked: card.w.removeFolder(folderRow.modelData.path)
            }
        }
    }
}
