// Developed by @davdxpx
import QtQuick
import QtQuick.Window

// A game's picture with the app's round corners, or the first letter of its name on banana yellow.
Rectangle {
    id: cover

    property string picture: ""
    property string name: ""

    radius: width * 0.1
    color: picture ? "transparent" : Look.banana

    Words {
        visible: cover.picture === ""
        anchors.centerIn: parent
        text: cover.name ? cover.name.trim().charAt(0).toUpperCase() : "?"
        font.family: Look.display
        font.pixelSize: cover.width * 0.44
        font.weight: Font.ExtraBold
        color: Look.bananaInk
        Accessible.ignored: true
    }
    Image {
        anchors.fill: parent
        visible: cover.picture !== ""
        source: cover.picture ? cover.picture + "/100" : ""
        sourceSize: Qt.size(Math.round(cover.width * Screen.devicePixelRatio), Math.round(cover.width * Screen.devicePixelRatio))
    }
}
