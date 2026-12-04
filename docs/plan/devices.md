<!-- Developed by @davdxpx -->
# Devices

**What the user gains:** plug in a phone or a handheld and the builder knows it. A panel comes over the window, for example "The Thor is here. 3 games need an update. Bring it up to date?" Devices you have used before keep their name and their record while they are away.

Part of 1.1. Needs nothing new in the app.

## Connecting

- **By cable first.** A device with USB debugging on shows up as soon as it is plugged in.
  - If it has not allowed this PC yet, the builder shows "Allow USB debugging on the device" with a picture of Android's prompt.
  - If it shows as offline, the builder says "Unplug it and plug it in again".
- **By Wi-Fi as an extra.** **Pair over Wi-Fi** on a device's card shows a QR code for Android's own scanner (Developer options › Wireless debugging › Pair device with QR code, Android 11 and later). Pairing uses adb's own pairing, the same as `adb pair`.
  - A paired device on the same network connects by itself while Wireless debugging is on.
  - Android turns Wireless debugging off at every restart, when Wi-Fi goes off, and when the device moves to another network or to another access point of the same network: its BSSID changes (`AdbService` and `AdbDebuggingManager` in Android 14, on devices with secure adb). Only devices without secure adb keep it on across a restart. The card then says "Turn on Wireless debugging on the device" rather than looking broken. That is why the cable is the main way.
  - For people without developer options, see [later.md](later.md).
- **One adb server for everyone.** The `adb` program stops an adb server of another version when it starts. A user with Android Studio or scrcpy open would lose their connection. So the builder never runs `adb` itself:
  - It talks to the adb server on 127.0.0.1:5037 over that server's own protocol: `host:track-devices`, `host:transport:<serial>`, `shell,v2:` (for exit codes), `sync:`.
  - It starts its bundled adb server (`adb start-server`) only when nothing answers on that port, and it never stops a server.
  - The 1.0 copy after a build moves to the same client ([transfers.md](transfers.md)).
- **One device, one card.** The builder knows a device by `ro.serialno` (`getprop`, readable from adb's shell; checked on an AYN Thor, Android 13), so the same device over cable and over Wi-Fi is one card. Its name starts as the model (`ro.product.model`) and can be renamed.

## The app on the device

- **Finding the app.** The builder looks for packages named `dev.nxnative.android.*`. Peanuts Native is `dev.nxnative.android.peanuts`; test builds use other names. It keeps the ones that answer the control interface's `status` (Peanuts Native 0.1.10 and later, `peanuts/docs/CONTROL.md` upstream). An AYN Thor used for development had three side by side: the release app and two test builds. For each it reads `status.json` › `app`: version, commit, folders, and whether keys and firmware are there.
- **Older or missing app.** A device whose app is older than 0.1.10, or has none, shows "Update Peanuts Native on the device" or "Peanuts Native is not on this device". Installing from the PC comes in 1.2 ([setup.md](setup.md)).
- **More than one app.** A device can have several Peanuts Native apps, for example the release app and a test build. Each has its own folder, saves and packs. The card looks after one of them, and **Change app** picks another. Default: the only one, otherwise the release app `dev.nxnative.android.peanuts`.
- **How commands are sent.**
  - Commands go as `am start -n <package>/dev.peanuts.ctl.Command -e cmd … -e id <token>`. The builder then reads `status.json` until `last_result.id` is its token and `pending` is false, for at most 30 s.
  - `status.json` exists only after the first command an app process took. An app that was never sent one, such as a release app that only plays, has none yet. The first contact is therefore a `status` command.
  - Whether a game runs is checked with `pidof <package>:game`, which works before the app has written any `status.json`, and with `status.json` › `game.running` once it has.
  - While a game runs, the builder sends no command and only reads files, because starting even an activity that draws nothing could pause the game. The check runs right before every command, not once per visit: a game can come to the front at any moment, for example when another app on the device is reinstalled and the game's screen is the one below it.

## The panel when a device connects

- **The panel.** When a device connects and the builder's window is open, a panel comes in over the whole window, with the window dimmed behind it. It shows:
  - the device's picture and name;
  - one line for each thing the inventory found, for example "3 games need an update", "1 new game on the PC fits" or "5.2 GB of leftovers";
  - two buttons: **Bring it up to date** ([tasks.md](tasks.md)) and **Later**.
  - While the inventory is read, the panel says "Looking at the Thor…" with the Ring.
- **Nothing to do.** The panel says "The Thor is up to date" and closes after 4 seconds.
- **A game is running.** The panel says "A game is running on the Thor. The PC waits until you close it."
- **Two devices at once.** One panel, with a row for each.
- **The window is not in front.** The taskbar button flashes (`QWindow.alert`). The builder does not take the focus.
- **Choosing what happens.** Settings › Devices › When a device connects: **Show what it needs** (default), **Bring it up to date without asking**, or **Do nothing**.

## The Devices tab

- **Where.** A new tab, **Devices**, after Library: Build, Library, Devices, Games, Tools, Settings. Ctrl+1 to Ctrl+6 follow that order.
- **One card for each device.** A card shows:
  - a picture: a drawing for models the builder knows, otherwise a plain phone;
  - the name;
  - how it is connected: "By cable", "Over Wi-Fi", or "Last seen 3 days ago";
  - the app and its version;
  - free space as a bar;
  - the state line from the inventory;
  - **Bring it up to date**.
- **Opening a device.** Selecting a card opens the device: in the right column when the window is wide, or as its own view with a back button at 900 px. It shows:
  - its games ([inventory.md](inventory.md));
  - its tasks;
  - its details: model, Android version, GPU (`ro.hardware.vulkan`, `ro.soc.model`), the apps, and storage (internal and SD card).
- **Actions.**
  - **Rename.**
  - **Forget**: removes the PC's record after asking. Nothing on the device changes.
  - **Pair over Wi-Fi.**
  - **Open Peanuts Native on the device**: `am start` of the app's launcher. Not while a game runs.
- **No devices yet.** The tab says "Plug in a device with USB debugging on", with three short steps: About phone › tap Build number seven times › Developer options › USB debugging. It adds a note for brands that need more. For example, Xiaomi devices need "Install via USB" turned on before the PC can install the app (1.2).

## Records

- **What is kept.** `devices.json` in `core.data_dir()` keeps one record for each device:
  - serial, name, model, Android version, GPU;
  - the app it looks after and that app's version;
  - first and last seen, and how it was last connected;
  - the last inventory, with the time it was read.
  It is written whole and replaced, like the 1.0 records.
- **Copy records.** Each device also has a folder, `devices/<serial>/`, for its copy records ([transfers.md](transfers.md)) and fetched logs ([problem-report.md](problem-report.md)).
- **When a record starts.** The first time a device is ready (allowed). A device that never allowed this PC gets no record.

## Done when

- **Tests**, using a fake adb server: a small socket server in the test that answers `host:track-devices`, `getprop`, `pm list packages`, `am start` and `cat` of a `status.json`. They cover:
  - one card for the same serial over cable and over Wi-Fi;
  - an unauthorized device;
  - a server that is already running is used, and when none runs the bundled one is started (patched);
  - an app older than 0.1.10;
  - two apps on one device;
  - no command is sent while `game.running` is true;
  - the panel's words for 0, 1 and 3 games;
  - rename and forget.
- **Pictures:**
  - the panel over the Build page;
  - the Devices tab with one device connected and one away, at 900 px and wide, light and dark.
