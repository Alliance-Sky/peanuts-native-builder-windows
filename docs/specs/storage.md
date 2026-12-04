<!-- Developed by @davdxpx -->
# Storage

**What the user gains:** a game's import and work files easily take more than 10 GB. You see what the builder's files take on disk and free it with one click, without hunting through folders.

## Where

A **Storage** section on the Tools page, under the tools. When a build stops for lack of space, or the space check on the Build page says it is tight, the message links to it ("Free space in Tools › Storage").

## What it counts

Only what the builder made:

- **Imports**: the `.nup` files the builder wrote from game files (it knows them from the library's records and from the save folder).
- **Work files**: what a build leaves in a game's `*-work` folder besides the finished pack.
- **Packs**: shown with a link to the Library, where packs are removed (storage does not delete packs).
- **Caches**: the shader translator and shader libraries the builder keeps. Deleting them is safe; the next build makes them again and takes longer.
- **Leftovers**: unfinished imports from stopped builds, temporary folders of earlier runs that were not cleaned up.
- **Logs**: the queue's build logs.
- **Save backups**: the saves the PC backed up from devices ([../plan/saves.md](../plan/saves.md)). Shown with their size, without a delete: Settings › Saves keeps them by its rule.

Each line shows its size and where it is. Per game: picture, name, and its import and work files. A total at the top: "The builder uses 38.4 GB".

## Freeing space

- Each line has **Delete**; the top has **Free 12.3 GB** for everything that can go without losing a pack (leftovers, work files, logs; caches only when ticked).
- Deleting an import says that building the game again needs the original files.
- Every delete asks first, names what goes and how much space it frees, and says it cannot be undone. Files are deleted for good (the Recycle Bin would not free the space).
- Deleting runs on a thread with progress and can be stopped between files. A file in use is skipped and named afterwards.

## Safety

- Only paths the builder made are listed: known names (`*.nup` it wrote, `*-work`, its cache and temporary folders) under known places (the save folder, the folders next to game files it imported, `core.data_dir()`, the builder's own folder).
- Never: the user's game files (`.nsp`, `.xci`, `.nsz`, `.xcz`, dump folders), `prod.keys`, anything outside those places. Junctions and links are never followed.
- Nothing is deleted while a build or the queue runs.

## Done when

- Tests (in temporary folders only) cover: counting each kind; a game file and `prod.keys` next to an import are never listed; a junction is not followed; **Free** leaves packs alone; a file in use is skipped; nothing is deleted during a build.
- Pictures for the pull request: the section with a few games (wide and 900 px), the confirmation, the freed result.
