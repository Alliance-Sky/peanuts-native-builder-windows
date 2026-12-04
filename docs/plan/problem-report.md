<!-- Developed by @davdxpx -->
# Problem report

**What the user gains:** when a game stops on the device, the PC fetches its log the next time you plug the device in. With one click it puts together a report you can read and post yourself.

Part of 1.2. Uses the app's control interface; needs nothing new in the app.

## What the PC fetches

- **Game logs.** When a device connects, the PC copies new logs from `files/logs` in the app's folder into `devices/<serial>/logs/`. It keeps the newest 30 for each device. Each run's log is `<TITLE ID>-<date>-<time>.log`, and the app writes its own summary beside it as `.digest.txt` (seen on an AYN Thor); the PC fetches both.
- **How a run ended.** `status.json` › `game` names the last run's `log` and `ended_as`, the last state the game wrote. When that state is not a normal end, the game's row in the device view says "Stopped on 3 Dec at 21:14", with **Make a report**.
- **Build logs.** For a game the device built itself, the app's `share_build_log` command writes the build log as a `.zip` into `ctl/build-logs/`, and the PC fetches it.

## The report

**Make a report** makes a folder, `reports/<game>-<time>/`, next to the device's logs, and opens it. The folder holds:

- the game's log and its `.digest.txt`, and the build log when there is one;
- a `report.md` with:
  - the device: model, Android version, GPU;
  - the app's version and commit;
  - the game's name, title ID and version;
  - the pack's `pack.tsv`, and who built the pack (this builder and its version, or the device);
  - the last 40 lines of the log;
  - the template's headings for "What happened" and "What you expected", left empty for the user.

**Copy text** puts `report.md` on the clipboard. The PC never posts anything itself.

Paths in the report that name the user's own folders become `<your folder>`. The report holds no serial number.

## Live log for testers

- **Turning it on.** Settings › Devices › Show the device's live log (off by default).
- **What it shows.** While a device is connected, a panel shows its live log: `logcat` for the app's tags (`peanuts`, `peanuts-ctl`) and the game's own. It has Pause, Clear and Save.

## Done when

- **Tests:**
  - new logs are fetched, and old ones are not fetched again;
  - a run that did not end normally gives the row and the report;
  - the report hides the user's folder names and the serial;
  - only the newest 30 logs are kept.
- **On a real device:** check what `ended_as` says after a normal close, after `ctl game -e do stop -e confirm true`, and after the game's process is killed. The pull request records the three values, and the row uses them.
- **Pictures:** the device's game with "Stopped on…", the report folder, and the live log panel.
