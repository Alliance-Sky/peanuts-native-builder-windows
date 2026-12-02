// Developed by @davdxpx
import QtQuick
import QtQuick.Controls.Basic

// What the tools print, closed by default, as the app's Details. It follows the last line until it is scrolled up.
Card {
    id: card

    property bool open: false

    pad: 6

    Setting {
        pic: "log"
        title: "Log"
        value: card.open ? backend.log.count + " lines" : "What the tools print."
        onChosen: card.open = !card.open
        trailing: Row {
            spacing: 8
            Push { visible: card.open; text: "Copy log"; kind: "quiet"; implicitHeight: 38; onClicked: backend.copyLog() }
            Pic { name: "chevron-down"; size: 18; ink: Look.text2; rotation: card.open ? 180 : 0; anchors.verticalCenter: parent.verticalCenter }
        }
    }
    Rectangle {
        visible: card.open
        width: parent.width
        height: 280
        radius: 14
        color: Look.bg

        ListView {
            id: lines
            property bool follow: true

            anchors.fill: parent
            anchors.margins: 12
            clip: true
            model: backend.log
            acceptedButtons: Qt.NoButton
            boundsBehavior: Flickable.StopAtBounds
            reuseItems: true
            ScrollBar.vertical: Scroller {}
            onMovementEnded: follow = atYEnd
            onCountChanged: if (follow) Qt.callLater(positionViewAtEnd)
            onVisibleChanged: if (visible) Qt.callLater(positionViewAtEnd)
            WheelHandler { onWheel: event => { lines.follow = event.angleDelta.y < 0 && lines.contentY + lines.height >= lines.contentHeight - 60; event.accepted = false } }

            delegate: Text {
                required property string line
                required property string tone
                width: lines.width - 10
                text: line
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
                font.family: Look.mono
                font.pixelSize: 12
                lineHeight: 1.2
                color: tone === "bad" ? Look.danger : tone === "warn" ? Look.accent : tone === "quiet" ? Look.text2 : Look.text
            }
        }
    }
}
