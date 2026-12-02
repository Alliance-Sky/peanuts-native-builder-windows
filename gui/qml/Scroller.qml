// Developed by @davdxpx
import QtQuick
import QtQuick.Controls.Basic

ScrollBar {
    id: bar
    policy: ScrollBar.AsNeeded
    padding: 4
    contentItem: Rectangle {
        implicitWidth: 6
        implicitHeight: 60
        radius: 3
        color: Look.text2
        opacity: bar.pressed ? 0.8 : bar.hovered ? 0.55 : bar.active ? 0.35 : 0
        Behavior on opacity { NumberAnimation { duration: Look.enter } }
    }
    background: null
}
