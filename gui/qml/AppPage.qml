// Developed by @davdxpx
import QtQuick
import QtQuick.Controls.Basic

// A page under the window's bar: a column across the whole width that scrolls, faded in when it is picked.
Item {
    id: page

    default property alias content: column.data
    property bool shown: false
    property alias flick: flick
    readonly property real usable: Math.min(width - 2 * Look.gutter, 1560)

    property bool started: false   // the first page is there at once; only a page picked later fades in
    Component.onCompleted: started = true

    visible: opacity > 0
    opacity: shown ? 1 : 0
    Behavior on opacity { enabled: page.started && page.shown; NumberAnimation { duration: Look.enter } }

    Flickable {
        id: flick
        anchors.fill: parent
        contentHeight: column.height + 48
        clip: true
        acceptedButtons: Qt.NoButton
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: Scroller {}

        Column {
            id: column
            x: Math.round((flick.width - width) / 2)
            y: page.shown ? 22 : 30
            Behavior on y { enabled: page.started && page.shown && !Look.still; NumberAnimation { duration: Look.enter; easing.type: Easing.BezierSpline; easing.bezierCurve: Look.ease } }
            width: page.usable
            spacing: 12
        }
    }
    Rectangle {   // what scrolls under the bar fades, it is not cut
        anchors.top: flick.top
        width: parent.width
        height: 18
        opacity: Math.min(1, flick.contentY / 18)
        visible: opacity > 0
        gradient: Gradient {
            GradientStop { position: 0; color: Look.bg }
            GradientStop { position: 1; color: Qt.rgba(Look.bg.r, Look.bg.g, Look.bg.b, 0) }
        }
    }
}
