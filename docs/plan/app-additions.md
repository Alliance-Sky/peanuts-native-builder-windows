<!-- Developed by @davdxpx -->
# Additions to the app's control interface (proposal)

**What the user gains:** the device shows what the PC is doing for it, and games on the PC show up in the app's library to fetch with one tap. Games whose save is in a folder the user picked get backed up too.

Part of 1.3. This is a proposal for the Peanuts Native app. The app's maintainers decide on it, and it would go into `peanuts/docs/CONTROL.md` upstream. The builder's side is [on-the-device.md](on-the-device.md) and [saves.md](saves.md). It goes to the maintainers once 1.1 is released (decision 3 in [README.md](README.md#decisions)).

## Why only a few small additions

The control interface already does most of what the PC needs:

- `status.json` gives the app, its folders, every game with the pack it uses and whether that pack starts, and whether a game runs.
- `scan` shows newly copied games.
- `share_build_log` gives a game's build log.

Three things are missing. Each fits the interface's own rules: adb only, nothing deleted, and no command while a game runs.

## 1. A file from the PC: `ctl/pc.json`

The PC writes this file into the app's folder. It writes the whole file to `pc.json.tmp` and then renames it. Since Android 11 only the app itself and adb can write in `Android/data/<package>/`, so this file has the same gate as the `DUMP` permission.

```json
{
  "schema": 1,
  "written": 1764870000000,
  "pc": "DESKTOP-4F2K",
  "bar": {"text": "Copying Zelda (2 of 5)", "progress": 0.4, "hold": true},
  "offers": [
    {"title_id": "0100F2C0115B6000", "name": "Zelda", "version": "1.2.0", "bytes": 15032385536, "kind": "new"}
  ],
  "handled": ["r-17"]
}
```

- **How the app reads it.** It reads the file when it changes (`FileObserver` on `ctl/`) and when its launcher comes to the front. It ignores the file while a game runs.
- **When the file counts.**
  - It counts while `written` is less than 60 s old. The PC writes it at least every 30 s while connected and no game runs.
  - An older file is treated as if the PC were gone: no bar and no offers. A pulled cable therefore never leaves a bar stuck on the screen.
- **`bar`.** What the app shows in its PC bar ([on-the-device.md](on-the-device.md)). `hold: true` adds "Do not unplug". `null` means no bar.
- **`offers`.** Games the PC can bring to this device, either new ones or updates (`kind`: `new` or `update`). The app shows them only while the file counts.
- **`handled`.** The requests (below) the PC has taken. The app drops them from `status.json`.
- **Errors.** A file the app cannot read is logged once (`peanuts-ctl`) and ignored.

## 2. Requests in `status.json`

When the user taps **Get it** on an offer, or **Get the update from the PC** on a game's page, the app adds a request:

```json
"pc_requests": [
  {"id": "r-17", "title_id": "0100F2C0115B6000", "want": "copy", "time": 1764870012000}
]
```

- **`want`.** `copy` (a new game) or `update`.
- **How the PC finds it.** While connected, the PC reads `status.json` every 5 s, which is only a `cat`. It plans the work as a task ([tasks.md](tasks.md)) and lists the id in `pc.json` › `handled`.
- **Limits.** The app keeps at most 20 requests and drops any older than a day.

## 3. Where saves are, and the users

- **The save folder.** Each library row gets `save`: the folder the game's next start uses for its save (`GameActivity.saveDir`: the default `saves/<TITLE ID>` or a folder picked in Folders), with `picked`: true or false.
- **The users.** `app.users` lists the app's users (`id`, `name`), so a backup can say whose save it is.

## Not proposed

These stay with the interface's "Not offered, and why":

- deleting anything;
- restoring saves by command (the PC writes save files itself, and only after a backup);
- keys and folder setup.

## What the app would show

This is the user-facing side, in [on-the-device.md](on-the-device.md):

- a PC bar in the library while `bar` is set;
- an "On your PC" shelf for `offers`;
- **Get the update from the PC** on a game's page when an offer for it is an `update`;
- in Settings › Library, a line "Last PC: DESKTOP-4F2K, today 14:02" with **Ignore PCs**. That switch makes the app ignore `pc.json` until it is turned back on.

## Done when (in the app)

- **PC tests** (`peanuts/tests/test_ctl.py`):
  - `pc.json` is read: a fresh one counts and a stale one does not;
  - a broken file is ignored;
  - requests are added and dropped;
  - `save` and `users` appear in `status.json`.
- **On a device:**
  - the bar comes and goes with the file;
  - a stale file hides it;
  - **Get it** gives a request.
- **CONTROL.md** gets the three parts above.
