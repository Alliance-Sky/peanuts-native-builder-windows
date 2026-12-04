<!-- Developed by @davdxpx -->
# Watched folders

**What the user gains:** download an update and the PC notices it. It offers to build the update and copy it to every device that has the game.

Part of 1.2. Needs nothing new in the app.

## Where

- **Choosing folders.** Settings › Library › Watched folders: a list with **Add folder** and **Remove**. No folder is watched until the user adds one. When the list is empty, it offers the user's Downloads folder with one tap.
- **How the builder watches.** Each folder and its subfolders are read when the builder starts, and again whenever Windows reports a change in them (`QFileSystemWatcher` on the folder and its subfolders). Above 2,000 subfolders it reads every 10 minutes instead, and says so.

## What counts

- **A game file.** A `.nsp`, `.xci`, `.nsz` or `.xcz` counts once it has not grown for 30 s, so a download still running is left alone. Its title and version come from the importer's probe, the same as on the Build page.
- **What is ignored.**
  - files the library knows already: same title, version and size;
  - files in the builder's own folders: imports, work, packs;
  - files the user dismissed (below).

## What the user sees

- **An update or DLC for a game in the library.** A notice on the Build page and on the Devices tab, for example "Update 1.2.0 for Zelda · on the Thor and the Pixel". It has two buttons:
  - **Build and copy** makes the plan from [tasks.md](tasks.md) for those devices.
  - **Not now** dismisses it for this file.
- **A new game.** "New game found: Zelda", with **Build** or **Not now**. Nothing is copied unless the user asks.
- **More than one file at once**, such as a game folder full of DLC, makes one notice with the count.
- **The update a device needs.** The inventory uses the newest update the PC knows of for "Update on the PC" ([inventory.md](inventory.md)).

## Records

- **What is kept.** `watched.json` in `core.data_dir()` holds the folders, and for each file seen its path, size, title, version and whether it was dismissed. A file that is gone drops out at the next read.

## Done when

- **Tests**, with a temporary folder:
  - a file that is still growing waits;
  - an update for a game in the library offers the right devices;
  - a known file and a dismissed one are ignored;
  - several files give one notice;
  - a removed folder stops being read.
- **Pictures:** the notice, and the settings list, empty and with folders.
