<!-- Developed by @davdxpx -->
# Build queue

**What the user gains:** drop several games at once, or keep dropping while a build runs, and they build one after another. Start five builds in the evening, find five packs in the morning.

Since 1.1 the list is **Tasks** and also holds device work: copies, clean-ups, moves to the PC and Tell the app ([tasks.md](tasks.md)). What follows holds for its builds.

## Adding games

- A drop (or **Choose files**) that holds files of more than one game becomes one entry per game: files are grouped by their base game (the importer's probe gives each title's application id), each with its updates and DLC. A `.nup` and a dump folder are one entry each.
- A dropped folder that is not a dump folder is looked through one level deep for game files (`.nsp`, `.xci`, `.nsz`, `.xcz`, `.nup`) and dump folders.
- With one game and nothing running, the Build page works as today: the game card with **Build**. A second button **Add to queue** puts it on the list without starting.
- While a build runs, or while games wait, a dropped game goes on the list (its main button reads **Add to queue**). Dropping and reading never stops the build that runs.
- Each entry keeps the options it was added with (the update to use, copy to the phone, the build options). Changing an option later changes only games added later.
- A game that cannot be built here (no profile, needs to be built on the phone, no `prod.keys`, not enough space) goes on the list marked with the reason and is skipped; it never stops the list.

## The list

- On the Build page, under or beside the running build: **Tasks** (**Up next** in 1.0), one row per game with its picture, name, version and state: Waiting, Reading, Building (with its step and percent), Ready, Copied, Stopped, Failed, Skipped (with the reason).
- Waiting rows can move up and down (buttons and Alt+Up/Down) and be removed. Finished rows open what happened: the result card of a ready game, the problem card of a failed one, with its log.
- Each build writes its whole log to `logs/<entry id>.log` in `core.data_dir()`; only the newest 50 logs are kept.
- **Start** starts the list when nothing runs; **Clear finished** removes finished rows.

## Running

- One build at a time, in list order. A failed or stopped game does not stop the list; the next one starts.
- **Stop** asks: "Stop this game" or "Stop this game and the rest of the list".
- The taskbar button shows the progress of the whole list (games done plus the share of the one running) and lights up when the list is done, not after each game.
- At the end a card sums it up: "4 ready, 1 failed", each name opening its result.
- A game set to be copied to the phone is copied after its build. If no phone is there at that moment, the pack is kept and the row says "Built, not copied: no phone found".
- `packBuilt` is sent for each built pack with the entry's own game, never the game the Build page shows at that moment.

## Closing and starting again

- Closing the window while the list runs asks: "A build runs and 3 games wait. Stop and close?"
- Waiting games are saved in `queue.json` in `core.data_dir()` whenever the list changes. The next start shows them as waiting with "3 games are still waiting" and **Start** / **Clear**; they never start by themselves.

## Done when

- Tests cover: a drop of two games' files becomes two entries; a folder drop; order changes; a failed build moves on; stop this one against stop all; the saved list after a restart; `packBuilt` naming the right game while another game is read.
- Pictures for the pull request: the list while building (wide and 900 px), the summary card, the restart notice.
