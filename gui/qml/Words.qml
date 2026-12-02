// Developed by @davdxpx
import QtQuick

// Text in the app's styles: title, heading, body, small, section, label, chip.
Text {
    property string style: "body"

    readonly property var styles: ({
        "title": [24, Font.ExtraBold, Look.display], "name": [22, Font.ExtraBold, Look.display], "heading": [18, Font.Bold, Look.display],
        "label": [15, Font.DemiBold, Look.sans], "body": [15, Font.Normal, Look.sans], "small": [13, Font.Normal, Look.sans],
        "section": [12, Font.Bold, Look.sans], "chip": [12, Font.DemiBold, Look.sans]
    })

    font.pixelSize: styles[style][0]
    font.weight: styles[style][1]
    font.family: styles[style][2]
    font.capitalization: style === "section" ? Font.AllUppercase : Font.MixedCase
    font.letterSpacing: style === "section" ? 1 : style === "title" || style === "name" ? -0.2 : 0
    color: style === "small" || style === "section" || style === "chip" ? Look.text2 : Look.text
    wrapMode: Text.Wrap
    textFormat: Text.PlainText
    Accessible.role: Accessible.StaticText
    Accessible.name: text
}
