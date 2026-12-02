// Developed by @davdxpx
import QtQuick

// A choice of a few words side by side in one track, the picked one on banana yellow.
Rectangle {
    id: track

    property var choices: []
    property string picked: ""

    signal pick(string choice)

    implicitHeight: 46
    implicitWidth: 100 * choices.length + 6
    radius: Look.buttonRadius
    color: Look.tint
    border.color: Look.cardStroke
    border.width: 1

    Rectangle {
        readonly property int at: Math.max(0, track.choices.indexOf(track.picked))
        y: 3
        x: 3 + at * width
        width: (track.width - 6) / Math.max(1, track.choices.length)
        height: track.height - 6
        radius: 11
        color: Look.banana
        Behavior on x { enabled: !Look.still; NumberAnimation { duration: Look.enter; easing.type: Easing.BezierSpline; easing.bezierCurve: Look.ease } }
    }
    Row {
        x: 3
        y: 3
        Repeater {
            model: track.choices
            Tap {
                required property string modelData
                width: (track.width - 6) / track.choices.length
                height: track.height - 6
                radius: 11
                text: modelData
                dips: false
                Accessible.role: Accessible.RadioButton
                Accessible.checked: track.picked === modelData
                onClicked: track.pick(modelData)
                contentItem: Words {
                    text: modelData
                    style: "label"
                    font.pixelSize: 14
                    font.weight: Font.Bold
                    color: track.picked === modelData ? Look.bananaInk : Look.text2
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    Accessible.ignored: true
                }
            }
        }
    }
}
