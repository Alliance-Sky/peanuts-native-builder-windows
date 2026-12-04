// Developed by @davdxpx
import QtQuick

// One device: who it is, its app, its storage, its games once they were read, and what can be done with it.
Column {
    id: details

    property var card: null
    property bool back: false   // its own view at the smallest size: a way back to the list
    readonly property var c: card || ({})
    readonly property var hub: backend.hub
    readonly property bool trouble: ["unauthorized", "offline", "broken", "noapp", "oldapp", "game"].indexOf(c.state) >= 0

    signal backWanted()
    signal renameWanted()
    signal forgetWanted()
    signal pairWanted()

    spacing: 12

    Push { visible: details.back; text: "All devices"; kind: "soft"; pic: "companion"; onClicked: details.backWanted() }

    Card {
        width: parent.width
        spacing: 14
        Row {
            width: parent.width
            spacing: 18
            DevicePicture { id: art; side: 96; name: details.c.picture || "phone"; away: !details.c.connected }
            Column {
                width: parent.width - art.width - 18
                anchors.verticalCenter: parent.verticalCenter
                spacing: 6
                Words { width: parent.width; text: details.c.name || ""; style: "name"; Accessible.role: Accessible.Heading }
                Words { width: parent.width; text: details.c.seen || ""; style: "small" }
                Chip { text: details.c.line || ""; warn: details.trouble || !details.c.connected }
            }
        }
        Notice {
            width: parent.width
            visible: details.trouble
            bad: details.c.state !== "game"
            title: details.c.line || ""
            advice: details.c.state === "oldapp" ? "Open the app's Settings › Updates. The PC talks to Peanuts Native 0.1.10 and later."
                  : details.c.state === "noapp" ? "Install Peanuts Native on the device. Then plug it in again."
                  : details.c.state === "game" ? "The PC only looks while a game runs. It sends nothing to the device."
                  : details.c.state === "unauthorized" ? "The device asks whether to allow this PC. Tick Always allow from this computer."
                  : ""
        }
    }

    Card {
        width: parent.width
        pad: 6
        Setting {
            live: false
            pic: "companion"
            title: "App"
            value: details.c.appWords || ""
            warn: details.c.state === "noapp" || details.c.state === "oldapp"
            trailing: Choice {
                visible: (details.c.apps || []).length > 1
                title: "Change app"
                choices: details.c.apps || []
                picked: details.c.app || ""
                onPick: key => details.hub.chooseApp(details.c.serial, key)
            }
        }
        Setting { live: false; pic: "storage"; title: "Storage"; value: details.c.space || "Not read yet" }
        Setting { live: false; pic: "info"; title: "Model"; value: details.modelWords() + (details.c.android ? ", Android " + details.c.android : "") }
        Setting { live: false; pic: "cores"; title: "Graphics"; value: details.c.gpu || "Unknown"; visible: details.c.gpu !== undefined }
    }

    Card {
        width: parent.width
        pad: 6
        visible: (details.c.games || []).length > 0
        Repeater {
            model: details.c.games || []
            Setting { required property var modelData; live: false; pic: "game"; title: modelData.name || ""; value: modelData.line || "" }
        }
    }

    Flow {
        width: parent.width
        spacing: 10
        Push {
            text: details.hub.busy === "open" ? "Opening" : "Open Peanuts Native"
            kind: "primary"
            pic: "play"
            enabled: details.c.connected === true && details.c.state === "ready" && details.hub.busy === ""
            tip: details.c.state === "game" ? "Not while a game runs" : ""
            onClicked: details.hub.openApp(details.c.serial)
        }
        Push { text: "Rename"; pic: "settings"; enabled: details.c.serial !== undefined; onClicked: details.renameWanted() }
        Push { text: "Pair over Wi-Fi"; pic: "link"; onClicked: details.pairWanted() }
        Push {
            text: "Forget"
            kind: "danger"
            enabled: !details.c.connected
            tip: enabled ? "" : "Unplug it first"
            onClicked: details.forgetWanted()
        }
    }

    function modelWords() {
        const maker = c.maker || "", model = c.model || ""
        return maker && !model.toLowerCase().startsWith(maker.toLowerCase()) ? maker + " " + model : model
    }
}
