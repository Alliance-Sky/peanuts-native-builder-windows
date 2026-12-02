// Developed by @davdxpx
import QtQuick

// A group's label above its card, on a patch of the page's colour so a peanut never runs through it.
Item {
    property alias text: words.text
    property bool first: false

    implicitWidth: words.implicitWidth + 20
    implicitHeight: words.implicitHeight + (first ? 4 : 14)

    Rectangle {
        anchors.fill: words
        anchors.margins: -5
        anchors.leftMargin: -8
        anchors.rightMargin: -8
        radius: 9
        color: Look.bg
        opacity: 0.8
    }
    Words { id: words; x: 6; anchors.bottom: parent.bottom; style: "section"; Accessible.role: Accessible.Heading }
}
