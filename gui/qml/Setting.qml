// Developed by @davdxpx
import QtQuick

// One row of a list card: an icon tile, a title over its value, and a switch, a choice or a chevron at its end.
Tap {
    id: row

    property string pic: ""
    property string title: ""
    property string value: ""
    property bool warn: false
    property bool sub: false
    property bool chevron: false
    property alias trailing: end.data

    signal chosen()

    radius: 12
    text: title + (value ? ", " + value : "")
    onClicked: if (live) chosen()
    width: parent ? parent.width : implicitWidth
    implicitHeight: Math.max(sub ? 46 : 54, words.implicitHeight + 16)
    implicitWidth: 400

    contentItem: Item {
        Rectangle {
            id: tile
            x: row.sub ? 32 : 10
            width: row.sub ? 30 : 38
            height: width
            radius: row.sub ? 10 : 11
            color: row.warn ? Look.warnTint : Look.tint
            anchors.verticalCenter: parent.verticalCenter
            Pic {
                anchors.centerIn: parent
                name: row.pic
                size: row.sub ? 17 : 21
                kernel: row.warn ? Look.danger : Look.accent
            }
        }
        Column {
            id: words
            anchors.left: tile.right
            anchors.leftMargin: 13
            anchors.right: end.left
            anchors.rightMargin: 12
            anchors.verticalCenter: parent.verticalCenter
            spacing: 1
            Words {
                width: parent.width
                text: row.title
                style: "label"
                font.pixelSize: row.sub ? 14 : 15
                Accessible.ignored: true
            }
            Words {
                width: parent.width
                visible: row.value !== ""
                text: row.value
                style: "small"
                color: row.warn ? Look.danger : Look.text2
                maximumLineCount: 3
                elide: Text.ElideRight
                Accessible.ignored: true
            }
        }
        Row {
            id: end
            anchors.right: parent.right
            anchors.rightMargin: 10
            anchors.verticalCenter: parent.verticalCenter
            spacing: 8
            layoutDirection: Qt.RightToLeft
            Pic {
                visible: row.chevron
                name: "chevron-right"
                size: 18
                ink: Look.text2
                anchors.verticalCenter: parent.verticalCenter
            }
        }
    }
}
