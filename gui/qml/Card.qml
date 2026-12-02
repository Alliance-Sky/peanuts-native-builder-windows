// Developed by @davdxpx
import QtQuick

// A card: rounded, a hairline edge. Its children stand in a column; a list card lets its rows reach close to its edges.
Rectangle {
    id: card

    default property alias content: column.data
    property int pad: 18
    property alias spacing: column.spacing

    radius: Look.cardRadius
    color: Look.card
    border.color: Look.cardStroke
    border.width: 1
    implicitHeight: column.implicitHeight + 2 * pad
    implicitWidth: 400

    Column {
        id: column
        x: card.pad
        y: card.pad
        width: card.width - 2 * card.pad
    }
}
