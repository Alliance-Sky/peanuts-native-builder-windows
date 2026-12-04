<!-- Developed by @davdxpx -->
# On the device

**What the user gains:** while the device is plugged in, it shows what the PC is doing for it. Games that are on the PC but not on the device show up in the app's library, and one tap brings them over.

Part of 1.3. Needs the app additions in [app-additions.md](app-additions.md). The builder's side is listed at the end.

## The PC bar

- **Where.** A slim bar at the top of the app's library, in the app's own look.
  - Its text comes from `pc.json` › `bar`, for example "Copying Zelda (2 of 5)" with a progress line.
  - With `hold`, it adds "Do not unplug".
- **When it is done.** It says "3 games updated" for 5 s, then goes.
- **On devices with two screens** (AYN Thor), the bar is a card on the bottom screen, and the top screen stays as it is.
- **While a game runs.** Nothing shows. The PC waits anyway.
- **Not over other apps.** It shows only inside the app. A window over every app needs Android's "display over other apps" permission, which this plan does not ask for.

## On your PC

- **The shelf.** A shelf at the end of the library, "On your PC", shows the offers of kind `new`: each game's cover, name and size, and **Get it**.
  - **Get it** adds a request. The card then shows "The PC is getting it ready", and progress once the copy runs.
- **Updates.** An offer of kind `update` shows on that game's page as **Get the update from the PC**.
- **When it shows.** The shelf shows only while `pc.json` is fresh, that is, while the PC is connected. It does not show at other times, and it does not ask the user to plug the device in.

## The builder's side

- **Writing `pc.json`.** While a device is connected and no game runs on it, the builder writes it at least every 30 s, and at once when something changes. While a game runs it writes nothing, following the rule in [README.md](README.md#rules-for-every-change); the file goes stale and the bar goes away, which is what a player wants. What it writes:
  - the bar, from the running device tasks;
  - the offers: games in the library that are not on this device and fit, plus updates the PC has (from the inventory);
  - the handled requests.
- **Taking requests.** It reads `pc_requests` from `status.json` and plans them as tasks for that device ([tasks.md](tasks.md)). It never deletes anything for a request.
- **Leaving.** When the device leaves, the builder writes nothing more, and the file goes stale by itself.
- **Older apps.** With an app that does not read `pc.json`, the builder still writes it, and nothing happens.

## Done when

- **In the app:** pictures of the bar (phone portrait, phone landscape, the AYN Thor's bottom screen), the shelf, and a game's page with the update button. The bar's states are tested.
- **In the builder:**
  - tests: `pc.json` is written whole, with every field;
  - a request becomes a task;
  - nothing is written once the device has left.
- **Together on a device:** **Get it** on the phone leads to a build on the PC, a copy, and the game in the library.
