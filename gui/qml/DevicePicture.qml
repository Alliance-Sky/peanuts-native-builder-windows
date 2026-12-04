// Developed by @davdxpx
import QtQuick
import QtQuick.Window

// A device's drawing on its tile: a handheld or a phone, faded while the device is away.
Rectangle {
    property string name: "phone"
    property int side: 64
    property bool away: false

    width: side
    height: side
    radius: side * 0.28
    color: Look.tint
    Image {
        anchors.centerIn: parent
        width: parent.side * 0.86
        height: width
        opacity: parent.away ? 0.45 : 1
        sourceSize: Qt.size(Math.round(width * Screen.devicePixelRatio), Math.round(width * Screen.devicePixelRatio))
        source: "image://art/" + (parent.name || "phone")
    }
}
