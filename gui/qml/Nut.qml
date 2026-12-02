// Developed by @davdxpx
import QtQuick
import PeanutsBuilder 1.0

// The peanut on its round card. It cracks as `open` goes up, and knocks twice every turn while something runs.
Rectangle {
    id: nut

    property real open: 0
    property bool knocks: false

    radius: width / 2
    color: Look.card
    border.color: Look.bananaDeep
    border.width: 3

    Peanut {
        id: art
        anchors.fill: parent
        anchors.margins: parent.width * 0.04
        open: shown
        property real shown: nut.open
        property real clock: 0
        Behavior on shown { enabled: !Look.still; NumberAnimation { duration: 500; easing.type: Easing.OutCubic } }
        NumberAnimation on clock {
            running: nut.knocks && nut.visible && !Look.still
            from: 0; to: 2 * Math.PI; duration: 1600; loops: Animation.Infinite
            onRunningChanged: if (!running) art.clock = 0
        }
        transform: Rotation {
            origin.x: art.width / 2
            origin.y: art.height * 0.86
            angle: Math.sin(art.clock * 3) * Math.max(0, Math.sin(art.clock)) * 3.5
        }
    }
}
