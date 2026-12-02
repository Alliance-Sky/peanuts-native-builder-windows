// Developed by @davdxpx
import QtQuick

// A row whose tap flips its switch. What on and off mean is said under its title.
Setting {
    id: row

    property bool on: false
    property string onText: ""
    property string offText: ""

    signal flipped(bool to)

    value: on ? onText : offText
    Accessible.role: Accessible.CheckBox
    Accessible.checkable: true
    Accessible.checked: on
    onChosen: flipped(!on)

    trailing: Rectangle {
        width: 46
        height: 26
        radius: 13
        anchors.verticalCenter: parent ? parent.verticalCenter : undefined
        color: row.on ? Look.banana : Look.tint
        border.color: row.on ? Look.bananaDeep : Look.cardStroke
        border.width: 1.5
        Behavior on color { ColorAnimation { duration: Look.enter } }

        Rectangle {
            width: 18
            height: 18
            radius: 9
            y: 4
            x: row.on ? 24 : 4
            color: row.on ? Look.bananaInk : Look.text2
            Behavior on x { enabled: !Look.still; NumberAnimation { duration: Look.enter; easing.type: Easing.BezierSpline; easing.bezierCurve: Look.ease } }
            Behavior on color { ColorAnimation { duration: Look.enter } }
        }
    }
}
