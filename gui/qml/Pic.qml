// Developed by @davdxpx
import QtQuick
import QtQuick.Window

// One of the Peanuts icons: a shell in the ink colour with a kernel in the accent.
Image {
    property string name
    property color ink: Look.text
    property color kernel: Look.accent
    property int size: 22

    width: size
    height: size
    sourceSize: Qt.size(Math.round(size * Screen.devicePixelRatio), Math.round(size * Screen.devicePixelRatio))
    source: name ? "image://icon/" + name + "/" + Look.hex(ink) + "/" + Look.hex(kernel) : ""
}
