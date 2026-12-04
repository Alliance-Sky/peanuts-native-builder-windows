<!-- Developed by @davdxpx -->
# Tasks: one list for everything the PC does

**What the user gains:** **Bring it up to date** on a device builds what is missing, once, and copies it to every device that needs it. You see the plan first, with sizes and times. Then it runs by itself, also for devices that are not plugged in yet.

Part of 1.1. Builds on the 1.0 build queue ([../specs/build-queue.md](../specs/build-queue.md)).

## Kinds of task

- **Build**: as in 1.0.
- **Copy to a device**: a game's `.nup`, its icon and its pack, to one device ([transfers.md](transfers.md)).
- **Clean up on a device**: the leftovers the user picked ([inventory.md](inventory.md)).
- **Move to the PC**: game files from the device to the PC, checked, then removed from the device after asking ([transfers.md](transfers.md)).
- **Tell the app**: after copies to a device, the app's `scan` command, so the games show up in its library without a tap.

1.2 adds **Back up saves**, **Put a save on the device** and **Install the app**.

## Bring it up to date

1. **The plan.** The builder makes a plan from the device's inventory. For each game that is not Ready, it plans a build, if the library has no current pack of that game and version, and then a copy. A game marked "A newer build is possible" is in the plan but unticked.
2. **The plan sheet.** It opens over the window. The top line, for example "Build 2 games (about 25 min) · Copy 5 games (8.3 GB, about 6 min) · 3.1 GB free afterwards", sums up the plan. Below it each game has a line with a tick.
   - A game that does not fit is unticked, with "Needs 2.1 GB more".
   - Leftovers are offered on their own line, unticked, with their size.
   - Times come from the game's last build time in the library and the device's last copy speed. Without either, the sheet shows no time.
3. **Start.** **Start** puts the tasks in the list. A plan for several devices builds each game once.

**Bring all devices up to date** on the Devices tab makes one plan for every known device, plugged in or not.

## The list

- **One list.** The 1.0 **Up next** list becomes **Tasks**: builds and device work in one list, in the order they run. Each device task carries its device's name and picture.
- **What runs when.**
  - One build at a time, because a build uses the whole PC.
  - Copies run beside a build: one copy per device at a time, and up to two devices at once.
  - A copy waits for its build. When the build fails, its copies are marked "Not copied: the build failed" and the list moves on.
- **Waiting.**
  - A device that is not connected: its tasks wait with "Waits for the Thor" and start when it connects. That is how a plan for an away device works.
  - A game running on the device: its tasks wait with "Waits until the game is closed". The builder checks `status.json` › `game.running` every 10 s.
- **Stopping.** Stop this, and stop all, work as in 1.0. A stopped copy leaves nothing half done ([transfers.md](transfers.md)).
- **Progress.** The taskbar progress from 1.0 counts all tasks.
- **Saved across restarts.** `queue.json` keeps device tasks too, with their kind and device serial. A `queue.json` from 1.0 reads as builds.

## Safety

- **Confirmed when planned.** A task that removes anything on a device was confirmed in the plan sheet, which names the device, the files and their size. It never asks again halfway through the night, and it never removes more than was confirmed. If the device changed in the meantime, it removes only what is still exactly as it was.
- **1.0 features wait.** Self-update and storage clean-up from 1.0 wait for the whole list, device tasks included. This is the same rule as for builds.

## Done when

- **Tests:**
  - a plan from an inventory: one build for two devices; a game that does not fit; unticked lines;
  - the order and parallel rules, with fake build and copy workers;
  - waiting for a device, and waiting for a running game;
  - a failed build skips its copies;
  - a 1.0 `queue.json` reads;
  - a confirmed removal that finds the file changed leaves it alone.
- **Pictures:**
  - the plan sheet;
  - the list with builds and copies, and a device that is waiting;
  - at 900 px and wide.
