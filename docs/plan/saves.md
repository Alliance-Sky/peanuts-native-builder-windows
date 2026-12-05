<!-- Developed by @davdxpx -->
# Saves

**What the user gains:** every time you plug a device in, its saves are backed up on the PC. You can go back to any earlier save and take a save to another device.

Backup, restore and taking a save to another device are part of 1.2. Continuing a game on another device comes in 1.3 (see the end of this spec). It all needs nothing new in the app.

## Where saves are

- **The default place.** The app keeps a game's save in its own folder: `/sdcard/Android/data/<package>/files/saves/<TITLE ID>`, plus `<TITLE ID>_device` for the device save (`AppStorage.save` upstream). Saves of the app's users are kept inside, one folder per user (`Users.saveDir`).
- **A save folder picked in the app** (Folders upstream) is somewhere else, and `status.json` does not name it yet. Those games show "Save in a folder you picked: not backed up" until the app reports that folder ([app-additions.md](app-additions.md)).
- **Each app has its own saves.** The PC looks after the saves of the app the device card follows.
- **adb reaches them.** adb's shell can read and write the app's folder in `Android/data` (checked on an AYN Thor, Android 13), and games used save folders that were copied there over adb.
- **Unless the app closed a save to adb.** adb's shell reads the app's files through their group. A save folder that lost its setgid bit holds files of the app's own group, which adb may not read (seen on an AYN Thor). Such a game shows that its save cannot be backed up, the other games are backed up as usual, and no save is put in its place, since its own could not be backed up first.

## Backup

- **When.** When a device connects, after the inventory, the PC pulls every save folder that changed since the last backup. It checks the size and time of each file first, then the SHA-256 of the ones that differ.
- **Not during a game.** While a game runs, its save may be half written, so the backup comes right after the game is closed.
- **Stored by content.** Each file is kept once, as `saves/objects/<sha256>`. Each backup of a game on a device is a list of its files: `saves/<TITLE ID>/<serial>/<time>.json`, mapping each file to its hash. Files that did not change cost no space.
- **What is kept.**
  - every backup of the last 7 days;
  - after that, one a day for 30 days;
  - after that, one a month.

  Settings › Saves shows the space this takes, and the 1.0 storage section lists it, without a clean-up button.
- **Turning it off.** Settings › Devices › Back up saves when a device connects: on by default.

## Restore and take to another device

- **Picking a save.** On a device's game, **Saves** lists the backups of that game from every device, for example "Today 14:02, Thor" or "Yesterday, Pixel". **Put this save on the Thor** puts the chosen one on that device.
- **How it is put on the device.**
  1. Only when no game runs, and only when the app is not building (`status.json`).
  2. The device's current save is backed up first.
  3. The chosen save is written to `<save>.tmp` and then swapped in, as in [transfers.md](transfers.md).
- **The question first.** It asks: "Replace the Thor's save of Zelda (changed today 14:02) with the Pixel's from yesterday 21:10? The Thor's save stays in the backups."

## Safety

- **Nothing is lost.** The PC never deletes a save on a device. A restore replaces a save only after backing it up.
- **Backups stay on the PC.** They never leave it, and nothing uploads them.

## Continue on another device (1.3)

- **Keeping track.** For each device and game, the PC knows which backup it last saw or gave.
- **One device moved on.** When a device connects whose save is still the one the PC knows, and another device has a newer one, the PC offers "Continue Zelda where you left it on the Thor (today 14:02)?".
- **Both moved on.** When both saves changed, the PC shows both with their times and asks which one goes on the device. The other one stays a backup.
- **Only with a yes.** The question comes once the device is read and its saves are backed up. Nothing goes on the device until the user says yes, and never while a game runs or the app builds. A yes puts the save on as a restore does: the device's own save is backed up first.
- **Not now.** The other device's save is not offered on this device again until it changes.
- **The backup a device holds stays.** The keep rule never drops the backup a device holds now, so the PC can still tell whether its save moved on.
- **Turning it off.** Settings › Saves › Offer to continue on another device: on by default. It needs the backups of Settings › Devices.
- **Why it waits until 1.3:** the backups of 1.2 should run on real devices for a while before the PC puts saves on devices by itself.

## Done when

- **Tests**, with the fake adb server and a temporary folder as the device:
  - a first backup, and a second backup that stores only the changed files;
  - the keep rule;
  - a restore that backs up first and swaps;
  - no backup and no restore while a game runs;
  - a picked save folder is reported, not guessed;
  - the questions of "Continue on another device" for one changed save and for two.
- **On a real device:** a backup and a restore of a real game's save. The game must load the restored save, and the pull request says so.
- **Pictures:** a game's save list, the restore question, and Settings › Saves.
