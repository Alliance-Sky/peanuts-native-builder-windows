<!-- Developed by @davdxpx -->
# Problem report

**What the user gains:** when a game stops on the device, the PC fetches its log the next time you plug the device in. With one click it puts together a report you can read and post yourself.

Part of 1.2. Uses the app's control interface; needs nothing new in the app.

## What the PC fetches

- **Game logs.** When a device connects, once it was read and no game runs, the PC copies new logs from `files/logs` in the app's folder into `devices/<serial>/logs/`. It does so again when a game on it was closed. It keeps the newest 30 for each device. Each run's log is `<TITLE ID>-<date>-<time>.log`, and the app writes its own summary beside it as `.digest.txt` (seen on an AYN Thor); the PC fetches both. A log adb may not read stays on the device and is tried again the next time.
- **How a run ended.** `status.json` › `game` names the last run's `log` and `ended_as`, the last state the game wrote. When that state is not a normal end, the game's row in the device view says "Stopped on 3 Dec at 21:14", with **Make a report**. The game panel's Stop and `ctl game -e do stop -e confirm true` both write `stopped`, the normal end; a game whose process was killed leaves `running` (seen on an AYN Thor). Every other state gives the row, until a later run of that game ends normally.
- **Build logs.** For a run that did not end normally, the PC also fetches the pack's `pack.tsv`. When the device built that pack itself, the app's `share_build_log` command writes the build log as a `.zip` into `ctl/build-logs/`, and the PC fetches it.

## The report

**Make a report** makes a folder, `reports/<game>-<time>/`, next to the device's logs, and opens it. The time is the run's, so a second click opens the same folder and keeps what the user wrote in it. The folder holds:

- the game's log and its `.digest.txt`, and the build log when there is one;
- a `report.md` with:
  - the device: model, Android version, GPU;
  - the app's version and commit;
  - the game's name, title ID and version;
  - the pack's `pack.tsv`, and who built the pack (this builder and its version, or the device);
  - the last 40 lines of the log;
  - the template's headings for "What happened" and "What you expected", left empty for the user.

**Copy text** puts `report.md` on the clipboard as it is on disk, with what the user wrote in it. The PC never posts anything itself.

Paths in the report that name the user's own folders become `<your folder>`; a file keeps its name, and the app's own folder stays as it is. The report holds no serial number. The game's log and its digest in the folder get the same treatment; the build log stays as the app made it for sharing.

## Live log for testers

- **Turning it on.** Settings › Devices › Show the device's live log (off by default).
- **What it shows.** While a device is connected, a panel at the end of its view on the Devices tab shows its live log: `logcat` for the app's tags (`peanuts`, `peanuts-ctl`, `peanuts.build`) and the game's own (`nxnative`), starting with the last 200 lines. It has Pause, Clear and Save. Pause holds the lines that come until you go on; Save writes them to a file you choose.
- **During a game.** The live log is the one thing the PC reads while a game runs: `logcat` is Android's own and asks nothing of the app.

## Done when

- **Tests:**
  - new logs are fetched, and old ones are not fetched again;
  - a run that did not end normally gives the row and the report;
  - the report hides the user's folder names and the serial;
  - only the newest 30 logs are kept.
- **On a real device:** check what `ended_as` says after a normal close, after `ctl game -e do stop -e confirm true`, and after the game's process is killed. The pull request records the three values, and the row uses them.
- **Pictures:** the device's game with "Stopped on…", the report folder, and the live log panel.
