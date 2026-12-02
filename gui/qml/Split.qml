// Developed by @davdxpx
import QtQuick

// Two columns on a wide window, the right one under the left on a narrow one.
Item {
    id: split

    default property alias main: leftColumn.data
    property alias side: rightColumn.data
    property real share: 0.58
    readonly property bool wide: width >= 980
    readonly property real rightHeight: rightColumn.height

    width: parent ? parent.width : 0
    height: wide ? Math.max(leftColumn.height, rightColumn.height) : leftColumn.height + (rightColumn.height > 0 ? 12 + rightColumn.height : 0)

    Column {
        id: leftColumn
        width: split.wide ? Math.round((split.width - 24) * split.share) : split.width
        spacing: 12
    }
    Column {
        id: rightColumn
        x: split.wide ? leftColumn.width + 24 : 0
        y: split.wide ? 0 : leftColumn.height + 12
        width: split.wide ? split.width - leftColumn.width - 24 : split.width
        spacing: 12
    }
}
