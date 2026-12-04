# Peanuts Native Builder for Windows

Standalone Windows desktop builder for [Peanuts Native](https://github.com/igawa6/peanuts-native) in the app's own look, with a bundled packer environment and one-click profile updates.

| Drop a game | Ready to build | Building |
|---|---|---|
| ![The start in the light look](docs/builder-start.png) | ![A game recognised from its files](docs/builder-ready.png) | ![A build with its steps](docs/builder-building.png) |

## Features
- **Drop a game, see the game**: drop `.nsp`, `.xci`, `.nsz`, `.xcz` or `.nup` files or a dump folder on the window. It shows the game's picture, version and DLC, and says before the build whether this version is supported, whether it has to be built on the device, and whether there is enough space.
- **Zero manual setup**: Bundles Python 3.14, Capstone 5, `lz4`, `zbic`, `spirv-val`, .NET 10 runtime, `nximport_cli.exe`, `adb`, and the locked shader translator.
- **The look of Peanuts Native**: its colours by day and by night, its icons, its drifting peanuts, and the peanut that cracks open while a build runs. Light, Dark or the Windows setting. Motion follows Windows' animation setting and can be reduced.
- **To the phone**: copy the pack over USB debugging after the build, or export a ready folder to the phone or an SD card.
- **Always up-to-date game profiles**:
  - **Games** lists every game with a profile. **Update profiles** pulls the latest ones from `igawa6/peanuts-native` (`dev`) whenever `dmsh_chain.lock` is compatible.
  - GitHub Actions automatically publishes a new portable `.zip` and Windows installer `.exe` whenever `igawa6/peanuts-native` publishes a new main release.

## Download
Grab the latest `PeanutsBuilder-Windows-Portable.zip` or `PeanutsBuilder-Setup.exe` from [Releases](https://github.com/davdxpx/peanuts-native-builder-windows/releases). Each release is titled with the builder's own version and the Peanuts Native version it is based on, for example **Peanuts Native Builder 1.0.0 – based on Peanuts Native 0.1.11**. A new Peanuts Native release brings a new builder release by itself.

## Development
`gui/peanuts_gui_win.py` is everything without a window, `gui/builder_app.py` the window's state, `gui/qml` what it draws (`Look.qml` has the colours, type and motion). Put the portable release's `env`, `tools` and `upstream` folders beside `gui` and start `env\python.exe gui\peanuts_gui_win.py`.

```bat
env\python.exe -m unittest discover -s tests -v
```

The window is made with [Qt for Python](https://doc.qt.io/qtforpython-6/) (LGPL-3.0). The icons and the peanut are from Peanuts Native.
