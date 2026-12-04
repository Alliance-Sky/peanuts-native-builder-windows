<!-- Developed by @davdxpx -->
<!-- The text of every release; the workflow fills in the builder version, the Peanuts Native version, the upstream commit and the checksums. -->
**Peanuts Native Builder {builder}**, based on **Peanuts Native {version}**. It builds Peanuts Native packs on a Windows PC. Everything it needs comes with it: Python, the packer, the shader translator, .NET and adb. You bring your own `prod.keys` and your own game files.

## Download

| File | What it is |
|---|---|
| **PeanutsBuilder-Setup.exe** | Installs for your user only, no admin rights needed, with a Start menu entry and a desktop icon. Over an older version it replaces the program and keeps your settings. |
| **PeanutsBuilder-Windows-Portable.zip** | Nothing to install: unpack it into its own folder and start `PeanutsBuilder.exe`. |

Windows 10 or 11, 64-bit. The space a game needs is shown before a build starts.

The files are not signed. If Windows says "Windows protected your PC", choose **More info**, then **Run anyway**.

## New: the look of Peanuts Native

| Drop a game | Ready to build | Building |
|---|---|---|
| ![The start](https://raw.githubusercontent.com/davdxpx/peanuts-native-builder-windows/main/docs/builder-start.png) | ![A game recognised from its files](https://raw.githubusercontent.com/davdxpx/peanuts-native-builder-windows/main/docs/builder-ready.png) | ![A build with its steps](https://raw.githubusercontent.com/davdxpx/peanuts-native-builder-windows/main/docs/builder-building.png) |

- **See the game before the build.** Drop the base game with its update and DLC, a `.nup` or a dump folder anywhere on the window. Within a second it shows the game's picture, name, version and DLC, and says whether this version is supported, whether it has to be built on the device, and whether `prod.keys` is missing.
- **A build that explains itself.** Each step in plain words with its time, a turning ring on the one that runs, and the peanut that cracks open as the build goes on. A build that stops says what happened and what to do.
- **To the phone.** Copy the pack over USB debugging, or export a ready folder for the phone or an SD card.
- **Games** lists every game with a profile and updates the profiles, **Tools** shows each tool's state, **Settings** has the theme (System, Light, Dark), reduced motion and the shader workers.
- The window keeps its size, asks before closing over a running build and lights its taskbar button when a build ends. A desktop icon of its own.
- Fixed: builds from v0.1.9-1 stopped at the shader step because files were missing from the download.
- Fixed: a dump folder with `exefs` at its top is recognised like one with `base/exefs`; a `.nup` keeps its version after **Update profiles**; only a real 16-digit title ID in a file name counts as one; a game whose Oodle worker you set yourself (`DM_OODLE_OOZ`) is no longer sent to the device; **Stop and close** leaves no half-written import behind.

## Three steps

1. Drop your game files on the window (or **Choose files**).
2. Check what it says about the game, then **Build**.
3. Copy the pack to the phone, or export it.

Built from [igawa6/peanuts-native@{sha}](https://github.com/igawa6/peanuts-native/commit/{sha}) (`dev`).

SHA-256:

```text
{sums}
```
