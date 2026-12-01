# Peanuts Native Builder for Windows

Standalone Windows desktop builder for [Peanuts Native](https://github.com/igawa6/peanuts-native) with a macOS-inspired Light/Dark interface, bundled packer environment, and one-click profile updates.

## Features
- **Zero manual setup**: Bundles Python 3.14, Capstone 5, `lz4`, `zbic`, `spirv-val`, .NET 10 runtime, `nximport_cli.exe`, and the locked shader translator.
- **macOS-inspired UI**: Clean rounded cards, Light / Dark / System appearance toggle, live build console, and phone export.
- **Always up-to-date game profiles**:
  - Click **Update Profiles** inside the app to pull the latest game profiles from `igawa6/peanuts-native` (`dev`) whenever `dmsh_chain.lock` is compatible.
  - GitHub Actions automatically publishes a new portable `.zip` and Windows installer `.exe` whenever `igawa6/peanuts-native` publishes a new main release.

## Download
Grab the latest `PeanutsBuilder-Windows-Portable.zip` or `PeanutsBuilder-Setup.exe` from [Releases](https://github.com/Alliance-Sky/peanuts-native-builder-windows/releases).
