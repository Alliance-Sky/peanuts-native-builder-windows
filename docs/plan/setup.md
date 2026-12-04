<!-- Developed by @davdxpx -->
# Set up a device in one go

**What the user gains:** plug in a new phone and pick "Like my Thor". It gets Peanuts Native, the games that fit and your saves. On the phone you only allow USB debugging and go through the app's first start once.

Part of 1.2. Uses adb and the app's control interface; needs nothing new in the app.

## Set up a device

**Set up** is on the card of a device with no Peanuts Native, or with no games in it. It runs these steps in one sheet; each shows a tick when it is done.

1. **The device is ready.** USB debugging is on and this PC is allowed ([devices.md](devices.md)). A short how-to with pictures, plus notes for brands that need more: Xiaomi needs Developer options › Install via USB.
2. **The app.**
   - **No app on the device.** The PC installs the APK of the Peanuts Native version this builder is based on (`PeanutsNative-<version>.apk` in that version's release). It downloads the APK once and checks it against the SHA-256 in the builder's own `release.json`: the release workflow records the APK's name and hash there ([../specs/versioning.md](../specs/versioning.md) gets a `peanuts_apk` entry).
   - **An older app.** It is updated in place.
   - **An app signed with another key.** It cannot be updated in place. The PC says so and changes nothing. It never uninstalls.
   - **Only the official release.** The PC installs nothing else. Developers install their test builds with adb as before.
3. **The app's first start.**
   - The PC opens the app. Its first start (permission to read files, a game folder) happens on the device, and the PC shows what to pick: "Allow access to all files", then "Game folder: Peanut Roms".
   - The PC waits until `status.json` › `app.folders.game` is set, then opens Settings › Library for a check (`nav -e to settings -e section Library`).
   - The app needs no `prod.keys` and no firmware for games the PC builds. If a chosen game needs the firmware's fonts (see [README.md](README.md#who-does-what)), the step says so and leaves the choice to the app's own question.
4. **The games.** Picked by hand, or from a template (below). The plan sheet from [tasks.md](tasks.md) shows what fits.
5. **The saves.** For every chosen game with a backup on the PC ([saves.md](saves.md)), **Bring my saves** is ticked when the device has no save of that game yet. A save already on the device is never replaced.
6. **Done.** For example "The Pixel is ready: 6 games, 41 GB". The device's card shows it like any other.

The work of steps 4 and 5 runs as tasks, so a setup can be left alone and the cable can be pulled and put back.

## Templates

- **What a template is.** Every known device is a template, named "Like my Thor": its app and its games.
- **Which games it picks.** The games played last come first: those whose save changed last. It adds games until 10 % of the new device's space would be left, and shows the rest unticked.
- **No extra records.** A template is the other device's last inventory.

## Update the app from the PC

When a device's app is older than the builder's Peanuts Native, the device card's **Update Peanuts Native** uses step 2 alone. This also answers "Update the app first" in the inventory.
- It waits while a game runs.
- It never runs while the app builds: `status.json` › `build.running` or a running `job`.

## Done when

- **Tests:**
  - a template plan with limited space;
  - the app step: no app, an older one, and another key, which is refused without uninstalling;
  - a downloaded APK whose SHA-256 does not match is not installed;
  - **Bring my saves** never replaces a save;
  - a setup carries on after the device comes back.
- **On a real device:** a setup from nothing. The time goes in the pull request.
- **Pictures:** the setup sheet in each step, at 900 px and wide.
