<!-- Developed by @davdxpx -->
# Later

These ideas come after 1.3. Each says what has to be true before it can become a spec.

## Settings per device

- **The idea.** Keep a game's settings on the PC and set them on every device, with changes for some devices. For example "1080p on the Thor, 720p on the old phone".
- **What can be done today.** The control interface's `set` already sets console mode, resolution, upscaler, frame-rate cap and overlay, per game or for all games.
- **Before:** `status.json` needs to report the current values, so the PC can show and compare them. Today `set` only writes. A device class (handheld, phone, TV) also needs a definition the user understands.

## Mods and cheats per device

- **The idea.** Turn mod kits on for each device. The PC builds them into the pack, with their own shaders, as the app does for a modded build.
- **The idea, cheats.** Keep `.mncf` cheats on the PC and copy them to devices. They are never fetched from the internet, which is the app's rule.
- **Before:** the mod kit format and where the app looks for a modded pack must be settled upstream. Building with mods on the PC must also make the same pack the app would make.

## Wi-Fi without developer options

- **The idea.** The app pairs with the PC by QR code. The code carries the PC's key; the connection is encrypted and pinned to that key, and each PC can be removed in the app. Ordinary people could then use the PC without turning on USB debugging. Setting up a phone could also start on Wi-Fi: the PC offers the APK on the home network and the phone opens the link.
- **Before:** the app would open a port on the home network. That is the app maintainers' decision, and it needs its own security review. Everything in 1.1 to 1.3 must also have run well over adb first.

## Shared pipeline caches

- **The idea.** A second device with the same GPU and driver starts a game without first-start stutter, using the driver's pipeline cache from the first device.
- **Why it may be small.** Packs already carry the shader library, which is the same on every device; it is built on the PC. Only the driver's pipeline cache differs by GPU and driver. Vulkan ignores a cache made for another GPU or driver, so a wrong one costs nothing.
- **Before:** measure how much a shared cache saves on a real second device, and where the app keeps the cache (see the "Smoother next start" work upstream).

## A name of its own

- **The idea.** Once looking after devices is most of what the builder does, it may want a name that says so.
- **Before:** 1.2 is out and used. The name needs a check that it is not taken.
