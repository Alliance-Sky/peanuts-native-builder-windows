<!-- Developed by @davdxpx -->
# Transfers: copying to and from devices

**What the user gains:** copies send only what changed and carry on where they stopped after a pulled cable. They never leave a game half copied, so the app never sees a broken one.

Part of 1.1.

## Where things go on the device

- **The game and its pack.** The PC uses the places upstream's `push-pack.py` uses, so the app finds them as it does today:
  - the `.nup` and its icon PNG go in the app's game folder (`status.json` › `app.folders.game`, otherwise `/sdcard/Peanut Roms`);
  - the pack goes in `<that folder>/<TITLE ID>-work/android-pack`.
  - Dump folders go as `push-pack.py` sends them: `base/exefs`, `updates/<V>` and `dlc`, without RomFS.
- **When the app keeps its packs elsewhere.** The app starts its own pack of a game (in its folder, `files/packs/<TITLE ID>`, or in its build folder, `<build folder>/<TITLE ID>/pack`; see `AppStorage.pack` upstream) before one beside the game. The PC therefore replaces the folder the app's `pack` row names. A new pack beside the game would not be used.
- **Telling the app.** When a device's copies are done, the PC sends the app's `scan`, so a new game shows up in its library.

## How a copy runs

1. **Check the device path.** It must be absolute, at least 3 names deep, with no `.` or `..` part and no control character. These are `push-pack.py`'s rules, and they apply to every path the PC writes or removes.
2. **Check the space.** The device needs room for the new files plus 5 %. Otherwise the copy stops with "Needs 2.1 GB more on the Thor".
3. **See what is there already.**
   - The PC keeps a list of each copy it made: file, size, time and SHA-256, in `devices/<serial>/copies.json`.
   - A file on the device with the same size and time as in that list counts as the same.
   - For any other file of equal size, the PC hashes it on the device (`sha256sum`) and compares.
4. **Copy into `<target>.tmp`.**
   - When an older version is on the device, `<target>.tmp` starts as a copy of it made on the device (`cp -a`, fast and without USB). Then only the files that differ are sent, and files the new pack no longer has are removed from `.tmp`.
   - A `.tmp` left by a stopped copy is kept and checked the same way, so the copy carries on where it stopped.
   - The device needs room for the old and the new pack at the same time, as it does today.
5. **Check.** The size of every file, and the SHA-256 of every file that was sent.
6. **Swap.** One shell call replaces the target: `rm -rf <target> && mv <target>.tmp <target>`, as in `push-pack.py`. A `.nup` goes to `<name>.nup.tmp` first and is then moved.

- **How files are sent.** Through the adb server's `sync:` service (`SEND` with the file's time, `STAT`, `LIST`, `RECV`), not the `adb` program ([devices.md](devices.md)). The task shows the speed and the time left.
  - Checked on an AYN Thor (Android 13) on a USB 2 link (`high-speed`): a first client with 64 KiB blocks sent 256 MiB at 16 MiB/s and fetched them at 29 MiB/s, with the right SHA-256 and the PC's file time on the device. On the device, `sha256sum` and `cp -a` of the same file ran above 1 GB/s (the file was still in memory; reading flash is slower).
  - The client must be at least as fast as `adb push` on the same link. Where the device offers adb's `sendrecv_v2` feature, the client uses it, with zstd compression. It sends many files through one `sync:` connection, and its data goes out in 1 MiB writes.
  - Checked on an AYN Thor (Android 13), on the same USB 2 link: the client sent a 256 MiB file at 25 to 29 MiB/s, where `adb push` managed 14 to 17 MiB/s. It fetched the file at 34 to 36 MiB/s, as fast as `adb pull`. A 517 MiB pack of 41 files took 26 s for a first copy, where `adb push` of the same folder took 29 s, and 0.2 s when nothing had changed.
- **Files the PC writes in the app's folder** belong to `shell` with the group `ext_data_rw`, and the app reads and writes them. Save folders made over adb in a test app's folder were used by its games on an AYN Thor.
- **A pulled cable.** The task waits for the device to come back and carries on, because step 4 picks up the `.tmp`.
- **Battery.** A copy of more than 1 GB to a device below 20 % that is not charging asks first.

## Removing on a device

- **What can be removed.** Only what the user confirmed ([tasks.md](tasks.md)). Each item is removed by its exact path, never by a pattern, and only inside the folders the PC manages.
- **What is never removed.** A save, or the app's folder as a whole.

## Move to the PC

- **Game files the PC does not have.** These are `.nsp`, `.xci`, `.nsz` and `.xcz` files on the device. **Move to the PC** works like this:
  1. It pulls them into the PC's folder for moved games: Settings › Devices › Where moved games go, by default `Moved from devices` beside the library's packs.
  2. It checks the SHA-256 on both sides and adds the files to the library.
  3. Only then does it ask "Remove 14.2 GB of game files from the Thor? The PC has a checked copy."
  4. A file whose check fails stays on the device.
  5. If the PC has no room, the move stops before it begins, with "Needs 14.2 GB more on the PC". The PC never deletes game files it has no checked copy of.
- **Game files the PC already has.** When the PC has the same file (same name, size and SHA-256), the item says **Remove from the device**, and it asks first.

## Records

- **What is kept.** `devices/<serial>/copies.json` holds, for each game, the list of files of the last copy. It is written whole and replaced.
- **When it is dropped.** When the inventory finds that game gone from the device.

## Done when

- **Tests** against the fake adb server, with a temporary folder as the device:
  - a first copy;
  - a second copy that sends only the changed files;
  - a stopped copy that carries on;
  - a copy where the app uses its own pack;
  - not enough space;
  - a refused device path;
  - a move to the PC whose check fails keeps the file;
  - `scan` is sent after the copies.
- **On a real device:** a pack copy, and a second copy after a profile change. The times go in the pull request.
