<!-- Developed by @davdxpx -->
# The PC that looks after your devices: plan after 1.0

After 1.0 the builder does more than build packs on a PC. It looks after every device that plays Peanuts Native. When you plug in a phone or a handheld, the PC sees what is on it, builds what it needs, copies it over and cleans up. The device keeps only what it plays: each game's `.nup`, its pack and its saves. Each device you set up makes the next one quicker.

Each file in this folder is one spec, and each spec is one pull request unless it says otherwise. The 1.0 specs are in [../specs](../specs).

## Who does what

- **The PC is the workshop and the archive.** Game files, `prod.keys`, built packs, save backups and the record of every device live here. Building happens here.
- **A device is a console.** It keeps the `.nup`, the pack and the saves of the games it plays. It needs no `prod.keys`: only the app's own import and build read them, and a pack built on the PC needs neither on the device. The game fonts ship with the app.
- **The PC remembers each device while it is unplugged.** It keeps what was on the device, its app and its free space. Work you plan for an unplugged device waits until it is back.

## The app already has a door for this

Since Peanuts Native 0.1.10 the app has a control interface over adb, described in `peanuts/docs/CONTROL.md` upstream:

- **Commands:** `adb shell am start -n <package>/dev.peanuts.ctl.Command -e cmd …`, guarded by Android's `DUMP` permission, so only adb gets in.
- **Status:** a `files/ctl/status.json` the app keeps current. It holds:
  - the app's version and folders, and whether keys and firmware are there;
  - its library: every game, its `.nup` or dump, the pack it uses, and whether that pack really starts (the check Play makes);
  - whether a game runs now.

The plan builds on that door instead of a new one. 1.1 and 1.2 need nothing new in the app. 1.3 proposes a few additions to that interface ([app-additions.md](app-additions.md)), and the app's maintainers decide on those.

## Milestones

| Version | Spec | What the user gains | Needs the app changed |
|---|---|---|---|
| 1.1 Devices | [devices.md](devices.md) | Plug in a device and the PC knows it by name. A panel says what it needs. | no |
| | [inventory.md](inventory.md) | For every game on the device: ready, update waiting on the PC, needs a build, and the leftovers that waste space. | no |
| | [tasks.md](tasks.md) | One button, **Bring it up to date**, builds each missing pack once and copies it to every device that needs it. | no |
| | [transfers.md](transfers.md) | Copies send only what changed, carry on after a pulled cable and never leave a game half copied. | no |
| 1.2 Setup | [setup.md](setup.md) | A new device ready in one go, with the app, the games that fit and your saves. | no |
| | [saves.md](saves.md) | Every time you plug a device in, its saves are backed up. Go back to an earlier save or take it to another device. | no |
| | [watch-folders.md](watch-folders.md) | Download an update and the PC offers it to every device that has the game. | no |
| | [problem-report.md](problem-report.md) | A game stopped on the device: the PC fetches its log and puts the report together. | no |
| 1.3 Together | [app-additions.md](app-additions.md) | Small additions to the app's control interface: a bar for the PC's work, games on the PC in the app's library, picked save folders. | yes |
| | [on-the-device.md](on-the-device.md) | The device shows what the PC is doing for it, and you can fetch a game from the PC with one tap. | yes |
| | [saves.md](saves.md#continue-on-another-device-13) | Continue a game on another device. | no |
| later | [later.md](later.md) | Settings and mods per device, Wi-Fi without developer options, shared pipeline caches. | partly |

## Rules for every change

The rules in [../specs/README.md](../specs/README.md#rules-for-every-10-change) still apply: the look, the words, every window size, work off the window's thread, never losing the user's data, tests, and marking new files. For devices, add these:

- **The device belongs to the user.** The PC deletes nothing on a device without asking first, and it names the files and their size when it asks.
  - It writes only in the folders it manages: the app's game folder, where it copies games, and the app's own folder, for packs and saves.
  - It checks every device path before it writes, as `push-pack.py` does: absolute, deep enough, no `.` or `..` part.
- **Nothing while a game runs.** While a game runs (`status.json` › `game.running`), the PC reads `status.json` and nothing else: no command, no copy, no restore. Those wait, and the device's card says why.
- **Never uninstall the app.** Uninstalling also deletes the app's folder, with its saves and packs. If the app cannot be updated in place, for example because another key signed it, the PC says so and leaves it as it is.
- **Do not disturb other adb users.** The PC talks to the adb server that is already running. It starts its own only when none runs, and it never stops one.
- **Without a device, nothing changes.** Everything that works today without a device works the same.

## Not planned, and why

- **Copying `prod.keys` to devices:** a device that plays packs built on the PC does not need them. Games only the device can build (see [inventory.md](inventory.md)) are the exception, and there the user adds the keys in the app.
- **A window over other apps on the device** (Android's "display over other apps"): it needs a special permission for little gain. A bar inside the app does the job ([on-the-device.md](on-the-device.md)).
- **A room server on the PC for Peanuts Local:** on a home network the devices already find each other, and a PC in the middle only adds a hop.
- **Linux and macOS versions of this builder:** this repository is the Windows builder. The Peanuts Native repository has its own launchers for building on Linux and macOS.
- **Running only at night, or pausing on a laptop's battery:** the task list already runs for as long as it needs. A battery rule is a setting to add when someone asks for it.
- **Settings suggested from frame-rate logs:** there is no data to base them on yet.

## Check on a device before 1.1 starts

1. `adb shell` can read and write `/sdcard/Android/data/<package>/files` (`ctl/`, `saves/`, `packs/`, `logs/`) on every Android version in use. `CONTROL.md` reads `status.json` there on an AYN Thor; check at least Android 14 to 16 as well.
2. The device has toybox's `sha256sum`, `cp -a`, `du` and `stat -c`. Time hashing a 2 GB pack on the device.
3. Whether Wireless debugging is still on after a restart and on another network, on each device.
4. Whether **Prepare** in the app (`ctl prepare`) builds a pack from a `.nup` without `prod.keys`. This decides whether games only the device can build need keys on the device.
5. Measure the adb copy speed over USB 2 and USB 3. The time estimates use these numbers.

## Decisions

1. **When a device connects, the PC shows what it needs.** It does not start on its own. People also plug a device in just to charge it, and a surprise 25-minute build or a 10 GB copy at that moment is not wanted. **Bring it up to date without asking** stays a setting for those who want it ([devices.md](devices.md)).
2. **Game files on a device are only ever moved to the PC.** The PC never deletes them outright. A `.nsp` on the phone may be the only copy, and deleting it cannot be undone. The PC removes such a file only after it holds a copy it has checked ([transfers.md](transfers.md)). If there is no room on the PC, the move stops and says how much is needed. Anyone who wants the file gone anyway can delete it on the device.
3. **The app additions go to the app's maintainers once 1.1 is released.** 1.1 and 1.2 do not need them. A released 1.1 that already works through the control interface shows what the additions are for, and the proposal can then be made from real use ([app-additions.md](app-additions.md)).
4. **The PC installs only the official Peanuts Native release of the builder's own version.** Its packs fit that version, and that APK's hash is in the builder's `release.json`. An app signed with another key cannot be updated in place anyway. Developers install their test builds with adb as before ([setup.md](setup.md)).
5. **The name stays "Peanuts Native Builder" through 1.2.** Renaming touches the installer's AppId (which self-update relies on), the data folder (`%LOCALAPPDATA%\PeanutsNativeBuilder`), the release titles and the repository. It is looked at again once 1.2 is out ([later.md](later.md#a-name-of-its-own)).
