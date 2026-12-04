<!-- Developed by @davdxpx -->
# Inventory: what is on a device

**What the user gains:** for every game on a device you see whether it is ready to play, has an update waiting on the PC, needs a build, or uses an older pack than the PC could make. You also see what takes up space for nothing.

Part of 1.1. Only reads; nothing on the device changes.

## What the PC reads

- **The app's own view.** The PC sends `status` (not while a game runs, [devices.md](devices.md)) and reads `ctl/status.json` from the app's folder (`/sdcard/Android/data/<package>/files`). The app's library rows give each game's:
  - `title_id` and `name`;
  - `state`: `ready`, `build`, `building` or `not_in_app`. `ready` means the pack really starts the game; it is the check Play makes, with the app's own tools.
  - `game`: the `.nup`, dump or file;
  - `pack`: the pack folder the app uses.

  `app.folders` gives the game folder (`game`, with its free space) and the others. While a game runs, no `status` is sent; the file the app keeps writing is read as it is.
- **The packs.** For each listed pack, the PC reads `pack.tsv`. The rows it uses are `version`, the `build` rows, `shaders`, `packer` (the Peanuts Native commit that made it) and `made_by`.
  - A pack the app built says `made_by` `app 0.1.11` (seen on an AYN Thor). `peanuts_build.py` writes no such row, so from 1.1 on the builder passes `--made-by "Peanuts Native Builder <version>"` to `pack_android.py`. The inventory can then tell which packs the PC made.
  - The pack the app uses can be in three places: beside the game (`<TITLE ID>-work/android-pack`), in the app's folder (`files/packs/<TITLE ID>`), or in the build folder set in the app (`<build folder>/<TITLE ID>/pack`, Settings › Library › Build folder). On the AYN Thor all six packs were in the build folder. The library row's `pack` says which one is used.
- **What the app does not list.** These come from a search with `find` in `/storage/emulated/0/` and on each SD card (`/storage/<id>/`), at most 8 folders deep, skipping `Android/` and hidden folders. The search starts at `/storage/emulated/0/`, not at `/sdcard`: that is a link, and `find` does not follow it. On an AYN Thor used for play, a search 8 deep took 0.5 s and found 6 `.nup` files, 6 packs and 17 `.nsp` files; the games sat 6 folders deep, so a shallower search misses them. It looks for:
  - `*.tmp` files and folders left by copies that stopped;
  - `<TITLE ID>-work` folders with no game beside them;
  - `.nsp`, `.xci`, `.nsz` and `.xcz` files.
- **Space.** Free space comes from `df` of internal storage and of each SD card. The size of each game's `.nup`, pack and leftovers comes from toybox `du -s`.
- **Saves.** The size and last change of `files/saves/<TITLE ID>` are read. [saves.md](saves.md) uses them, and setup uses them for "played last".
- **Battery.** `dumpsys battery` gives the battery level and whether it is charging, for [transfers.md](transfers.md).

## The state of a game

The PC checks these in order and shows the first that fits:

| State | When | What the user can do |
|---|---|---|
| **Copying** | A task for this game runs for this device. | Watch it, or stop it. |
| **Update the app first** | The app's version is not the Peanuts Native version this builder makes packs for. | **Update Peanuts Native on the device**: in the app's Settings › Updates, or from the PC in 1.2. |
| **Needs a build** | The app says `build`: there is no pack, or the pack would not start this game. | **Build and copy**. |
| **Update on the PC** | The PC has a newer update of this game than the device's `.nup` (from the library and [watch-folders.md](watch-folders.md)). | **Build and copy the update**. |
| **A newer build is possible** | The app says `ready`, but the pack's `packer` commit or shader library is not what this builder writes now, for example after a newer profile. The pack still starts. | **Build and copy**. The row says that the game runs as it is. |
| **Ready** | None of the above. | — |
| **Only the device can build it** | The PC refuses the game (`core.phone_only_reason`: shaders made while the game runs, or Unreal shader archives). | **Copy the game**, then build it in the app. The app builds only with `prod.keys` and firmware added (`Library.startBuild` upstream), so the row says so when `status.json` › `app.keys` or `app.firmware` is false. |

- **Who decides.** The app decides whether a pack starts. The PC adds only what it knows better: the updates it has, and what a fresh build would change. It never shows Ready when the app says `build`.
- **Why "Update the app first" comes first.** A pack the builder makes is for its own Peanuts Native version. Copying it to a different app version may give a pack the app does not start.

## Leftovers

Leftovers are listed under the device's games, with their sizes.

- **Removed by Clean up** (it asks first and lists every file):
  - `*.tmp` from stopped copies. Only inside the game folder and the app's folder, the places the PC copies to.
  - A pack (`<TITLE ID>-work/android-pack`) whose game is gone.
  - A second pack of a game that the app does not use (beside the game, in its folder or in the build folder). The app's `pack` row shows which one it starts.
- **Moved, not deleted.** Game files the device no longer needs: `.nsp`, `.xci`, `.nsz` and `.xcz` next to a game the app lists as `ready`. **Clean up** never deletes these. They get **Move to the PC** ([transfers.md](transfers.md)): they are copied to the PC and checked, and only then, after asking, removed from the device.

## When it is read

- **When:**
  - when a device connects;
  - after each task for it;
  - when the user taps **Look again**;
  - and while the device stays connected, every 2 minutes, but only `status.json`.
- **Kept while away.** The result is kept in the device's record. While the device is away, the Devices tab shows it marked "As of 3 days ago".
- **If something cannot be read.** A read that fails or takes too long keeps the last inventory and says "Could not read everything".

## Done when

- **Tests**, using the fake adb server from [devices.md](devices.md) with a temporary folder as the device's storage. They cover:
  - each state in the table;
  - the app's `build` wins over anything the PC thinks;
  - each kind of leftover;
  - game files next to a game that is not ready are not offered for moving;
  - the search skips `Android/`;
  - a timeout keeps the last inventory.
- **On a real device:** reading a device with 30 games takes less than 10 s over USB. The time goes in the pull request.
- **Pictures:**
  - a device's games with every state;
  - the leftovers with Clean up's question;
  - at 900 px and wide.
