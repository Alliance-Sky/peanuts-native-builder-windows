// Developed by @davdxpx
import QtQuick

// A short fact about the game.
Rectangle {
    property alias text: words.text
    property string pic: ""
    property bool warn: false

    implicitHeight: 30
    implicitWidth: row.implicitWidth + 24
    radius: 15
    color: warn ? Look.warnTint : Look.tint

    Row {
        id: row
        anchors.centerIn: parent
        spacing: 7
        Pic { name: pic; visible: pic !== ""; size: 16; ink: Look.text2; anchors.verticalCenter: parent.verticalCenter }
        Words { id: words; style: "chip"; font.pixelSize: 13; color: Look.text; anchors.verticalCenter: parent.verticalCenter; wrapMode: Text.NoWrap }
    }
}
