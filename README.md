# Peanuts Native Builder for Windows

Standalone Windows desktop builder for [Peanuts Native](https://github.com/igawa6/peanuts-native) in the app's own look, with a bundled packer environment and one-click profile updates.

| Drop a game | Ready to build | Building |
|---|---|---|
| ![The start in the light look](docs/builder-start.png) | ![A game recognised from its files](docs/builder-ready.png) | ![A build with its steps](docs/builder-building.png) |

| Bring a device up to date | Builds and copies in one list | Every pack you built |
|---|---|---|
| ![The plan for two devices, with sizes, times and ticks](docs/builder-plan.png) | ![Tasks: a build, copies beside it and a device that waits](docs/builder-tasks.png) | ![The library with a pack's details](docs/builder-library.png) |

## Features
- **Drop a game, see the game**: drop `.nsp`, `.xci`, `.nsz`, `.xcz` or `.nup` files or a dump folder on the window. It shows the game's picture, version and DLC, and says before the build whether this version is supported, whether it has to be built on the device, and whether there is enough space.
- **The update a game is missing**: when a version is not supported, the Build page names the update the profile wants and finds it next to the base file, in the watched folders or in the library. **Add update or DLC** adds a game's update or DLC and refuses files of another game; **In this game** lists the game's files and takes one out again.
- **Zero manual setup**: Bundles Python 3.14, Capstone 5, `lz4`, `zbic`, `spirv-val`, .NET 10 runtime, `nximport_cli.exe`, `adb`, and the locked shader translator.
- **The look of Peanuts Native**: its colours by day and by night, its icons, its drifting peanuts, and the peanut that cracks open while a build runs. Light, Dark or the Windows setting. Motion follows Windows' animation setting and can be reduced.
- **Several games in a row**: drop several games, or a folder of them, and they build one after another in **Tasks**, each with its own log, the taskbar showing the progress, and the list kept across a restart.
- **Devices**: plug in a phone or a handheld, or pair it over Wi-Fi, and the builder knows it, also while it is away. For every game on it you see whether it is ready to play, has an update waiting on the PC, needs a build or could get a newer one, and what takes up space for nothing. Copies send only what changed, carry on after a pulled cable and never leave a game half copied.
- **Bring it up to date**: one button on a device, or on all of them, makes a plan from what each device has: what to build, what to copy, what fits and how long it takes. Each game is built once and copied to every device that needs it, two devices at a time, beside the build. Tasks for a device that is away wait until it is plugged in, tasks for a device whose game is running wait until it is closed, and the app is told to look for the new games.
- **Set up a device**: plug in a new phone or handheld and press **Set up**. It installs the official Peanuts Native, checked against its SHA-256, shows what to pick in the app's first start, copies the games that fit and brings your saves. **Like my Thor** takes the games you played last on another device. A save the device has is never replaced, and an app signed with another key is never uninstalled.
- **Saves**: each time a device connects, and after a game on it is closed, the saves that changed are backed up on the PC. Next to each game, **Saves** lists the backups from every device: put an earlier save back, or take one to another device. The device's own save is backed up first, and the new one is checked before it is swapped in. Backups stay on the PC; Settings › Saves shows their space and what is kept.
- **When a game stops on a device**: the next time the device is plugged in, the builder fetches the game's log, and the game's row says when it stopped. **Make a report** puts the log, the device, the app and the pack into one folder, with your folders and the device's serial number left out, for you to read and post yourself. Testers can follow the device's live log.
- **On the device**: while a device is plugged in and no game runs on it, the builder tells its Peanuts Native what the PC is doing for it and which games on the PC it can fetch. A game the player asks for in the app is built if needed and copied, from the Tasks list. Nothing is deleted for it, and an app that does not show this yet just ignores it.
- **Library**: every pack you built, with the builder and Peanuts Native that made it, its size, and whether it is out of date. Copy it to the phone, export it or build it again from its card.
- **Watched folders**: pick folders such as Downloads in **Settings › Library**. A game file that lands there counts once it has stopped growing. An update or DLC for a game in the library is offered to every device that has the game with **Build and copy**, and a new game with **Build**.
- **To the phone**: copy the pack over USB debugging after the build, or export a ready folder to the phone or an SD card.
- **Storage**: **Tools › Storage** shows what the builder's own files take on disk and frees them with one click. Your game files and `prod.keys` are never touched.
- **Updates itself**: once a day it looks for a new builder, downloads it, checks it and installs it, never during a build.
- **Always up-to-date game profiles**:
  - **Games** lists every game with a profile. **Update profiles** pulls the latest ones from `igawa6/peanuts-native` (`dev`) whenever `dmsh_chain.lock` is compatible.
  - Every new `igawa6/peanuts-native` main release gets a builder release with a new portable `.zip` and Windows installer `.exe`.

## Download
Grab the latest `PeanutsBuilder-Windows-Portable.zip` or `PeanutsBuilder-Setup.exe` from [Releases](https://github.com/davdxpx/peanuts-native-builder/releases). Each release is titled with the builder's own version and the Peanuts Native version it is based on, for example **Peanuts Native Builder 1.0.0 – based on Peanuts Native 0.1.11**. Every new Peanuts Native version gets a builder release of its own. From 1.0 on, an installed builder updates itself.

What comes next is planned in [docs/plan](docs/plan/README.md): the PC looks after every device that plays Peanuts Native.

## Development
`gui/peanuts_gui_win.py` is everything without a window, `gui/builder_app.py` the window's state, `gui/qml` what it draws (`Look.qml` has the colours, type and motion). Put the portable release's `env`, `tools` and `upstream` folders beside `gui` and start `env\python.exe gui\peanuts_gui_win.py`.

```bat
env\python.exe -m unittest discover -s tests -v
```

The window is made with [Qt for Python](https://doc.qt.io/qtforpython-6/) (LGPL-3.0). The icons and the peanut are from Peanuts Native.
