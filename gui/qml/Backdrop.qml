// Developed by @davdxpx
import QtQuick
import QtQuick.Window
import PeanutsBuilder 1.0

// The app's drifting peanuts (BananaBackgroundView): a tilted grid that moves 9 across and 6 down a second. A click on one cracks it open and it
// comes back a little later. It stands still with reduced motion and while the window is not in front.
Item {
    id: back

    readonly property bool runs: !Look.still && Window.active
    readonly property int stepX: 124
    readonly property int stepY: 192
    readonly property int faint: Look.dark ? 40 : 72

    clip: true

    Item {
        id: grid
        width: Math.ceil(Math.hypot(back.width, back.height) / back.stepX + 1) * back.stepX
        height: Math.ceil(Math.hypot(back.width, back.height) / back.stepY + 1) * back.stepY
        anchors.centerIn: parent
        rotation: -14

        Image {
            id: tiles
            x: -back.stepX
            y: -back.stepY
            // the tile is drawn at twice its size and shown at half of it: sharp on every display
            width: 2 * (parent.width + back.stepX)
            height: 2 * (parent.height + back.stepY)
            scale: 0.5
            transformOrigin: Item.TopLeft
            fillMode: Image.Tile
            horizontalAlignment: Image.AlignLeft
            verticalAlignment: Image.AlignTop
            sourceSize: Qt.size(back.stepX * 2, back.stepY * 2)
            source: "image://art/tile/" + back.faint
            NumberAnimation on x { paused: !back.runs; from: -back.stepX; to: 0; duration: back.stepX / 9 * 1000; loops: Animation.Infinite }
            NumberAnimation on y { paused: !back.runs; from: -back.stepY; to: 0; duration: back.stepY / 6 * 1000; loops: Animation.Infinite }
        }
        Item { id: cracks; anchors.fill: parent }
    }

    TapHandler {
        onTapped: point => {
            if (!back.runs)
                return
            const at = grid.mapFromItem(back, point.position.x, point.position.y)
            // the two peanuts of a tile: where Art draws them, and how they lean
            for (const nut of [{ "x": 62, "y": 48, "tilt": 28 }, { "x": 0, "y": 144, "tilt": -8 }]) {
                const x = tiles.x + nut.x + Math.round((at.x - tiles.x - nut.x) / back.stepX) * back.stepX
                const y = tiles.y + nut.y + Math.round((at.y - tiles.y - nut.y) / back.stepY) * back.stepY
                if (Math.hypot(at.x - x, at.y - y) <= 34)
                    crack.createObject(cracks, { "x": x, "y": y, "tilt": nut.tilt })
            }
        }
    }

    Component {
        id: crack

        Item {
            id: cracked
            property real tilt: 0

            NumberAnimation on x { paused: !back.runs; from: cracked.x; to: cracked.x + 9 * 5.4; duration: 5400 }
            NumberAnimation on y { paused: !back.runs; from: cracked.y; to: cracked.y + 6 * 5.4; duration: 5400 }

            // covers the drawn peanut until it comes back
            Rectangle { id: hole; width: 60; height: 60; radius: 30; x: -30; y: -30; color: Look.bg }
            Peanut {
                id: nut
                width: 66
                height: 66
                x: -33
                y: -33
                rotation: cracked.tilt
                opacity: back.faint / 255
            }
            SequentialAnimation {
                running: true
                ParallelAnimation {
                    NumberAnimation { target: nut; property: "open"; from: 0; to: 1; duration: 630; easing.type: Easing.InOutQuad }
                    SequentialAnimation {
                        PauseAnimation { duration: 495 }
                        NumberAnimation { target: nut; property: "opacity"; to: 0; duration: 405 }
                    }
                }
                PauseAnimation { duration: 4100 }
                NumberAnimation { target: hole; property: "opacity"; to: 0; duration: 380 }
                ScriptAction { script: cracked.destroy() }
            }
        }
    }
}
