// Developed by @davdxpx
import QtQuick

// One line of a plan with its tick: the game (or its saves), what happens to it and its size, or why it cannot be ticked.
Tap {
    id: tick

    property var line: ({})

    signal flip(string key, bool on)

    width: parent ? parent.width : 400
    implicitHeight: Math.max(58, words.implicitHeight + 18)
    radius: 12
    enabled: line.can === true
    text: (line.name || "") + ", " + (line.words || "")
    Accessible.role: Accessible.CheckBox
    Accessible.checkable: true
    Accessible.checked: line.ticked === true
    onClicked: flip(line.key, !line.ticked)
    contentItem: Item {
        Rectangle {
            id: box
            x: 10
            width: 24
            height: 24
            radius: 7
            anchors.verticalCenter: parent.verticalCenter
            color: tick.line.ticked ? Look.banana : "transparent"
            border.color: tick.line.ticked ? Look.bananaDeep : Look.cardStroke
            border.width: 1.5
            opacity: tick.line.can ? 1 : 0.4
            Pic { anchors.centerIn: parent; visible: tick.line.ticked === true; name: "check"; size: 16; ink: Look.bananaInk }
        }
        Column {
            id: words
            anchors.left: box.right
            anchors.leftMargin: 14
            anchors.right: parent.right
            anchors.rightMargin: 10
            anchors.verticalCenter: parent.verticalCenter
            spacing: 2
            Words { width: parent.width; style: "label"; text: (tick.line.name || "") + (tick.line.version ? "  ·  " + tick.line.version : "") }
            Words { width: parent.width; style: "small"; text: tick.line.words || ""; color: tick.line.can ? Look.text2 : Look.danger }
        }
    }
}
