// Developed by @davdxpx
import QtQuick

// Game files that landed in a watched folder (Build page, Devices tab): an update for a game in the library, or a new game.
Card {
    id: notice

    readonly property var offer: backend.watched.notice

    visible: !!offer.title
    pad: 16
    Accessible.role: Accessible.AlertMessage
    Accessible.name: heading.text + ". " + detail.text

    Item {
        width: parent.width
        implicitHeight: Math.max(tile.height, words.implicitHeight, end.implicitHeight)

        Rectangle {
            id: tile
            width: 42
            height: 42
            radius: 12
            color: Look.tint
            anchors.verticalCenter: parent.verticalCenter
            Pic { anchors.centerIn: parent; name: "download"; size: 22; kernel: Look.accent }
        }
        Column {
            id: words
            anchors.left: tile.right
            anchors.leftMargin: 14
            anchors.right: end.left
            anchors.rightMargin: 14
            anchors.verticalCenter: parent.verticalCenter
            spacing: 4
            Words { id: heading; width: parent.width; style: "label"; text: notice.offer.title || ""; Accessible.ignored: true }
            Words { id: detail; width: parent.width; style: "small"; text: notice.offer.detail || ""; elide: Text.ElideMiddle; maximumLineCount: 2; Accessible.ignored: true }
        }
        Row {
            id: end
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            spacing: 8
            Push {
                kind: "primary"
                pic: "build"
                text: notice.offer.copy ? "Build and copy" : "Build"
                onClicked: notice.offer.copy ? backend.watched.buildAndCopy() : backend.watched.build()
            }
            Push { kind: "quiet"; text: "Not now"; onClicked: backend.watched.dismiss() }
        }
    }
}
