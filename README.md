# ATT Mod Index

The community list of A Township Tale mods used by **Cheetos Mod Manager**, a Tavern launcher addon that lets players and server owners search for, install and update mods in one click.

## Add your mod

1. Put your mod in a **public** GitHub repo.
2. Make a release and attach your `.dll`, or a `.zip` with the `.dll` inside. To install files into `Plugins` or `UserLibs` too, put them in folders with those names inside the zip.
3. [Submit it here](../../issues/new?template=submit-mod.yml), or use **Submit a mod** in Mod Manager.

A bot checks the submission and adds it within a minute or two. If something's wrong, the bot comments on the issue with the reason. Edit the issue and it checks again.

To change your mod's name, description, side or tags, use **⋯ → Edit listing** in Mod Manager, or submit it again. The person who added a mod and the owner of its repo can both do this. The owner of this list can edit or remove any listing.

**Tags**: pick from `gameplay`, `combat`, `crafting`, `building`, `items`, `creatures`, `quality of life`, `visual`, `server tools`, `library`, or add your own (up to 6). Mod Manager shows them as filters.

**Picture**: paste a link to a PNG, JPG, GIF or WebP, or drag a picture into the Image field (up to 8 MB). The bot saves it in `images/` as a 256×256 PNG. When editing, leave it empty to keep the current picture, or write `none` to remove it.

Mod Manager always installs your **latest release**. To ship an update, publish a new release. The list picks it up within an hour.

## Remove your mod

[Open a removal request](../../issues/new?template=remove-mod.yml), or use **⋯ → Remove from the list** in Mod Manager. Only the person who added a mod, or the owner of its GitHub repo, can remove it. The bot checks the GitHub account that opened the request.

## Safety check

Every new release is checked automatically (`scripts/scan.py`). The bot downloads the files Mod Manager would install and reads each DLL's references without running anything. It warns about code that starts programs, edits the registry, loads hidden code (`Assembly.Load(byte[])`), uses Windows functions that change other programs' memory or watch the keyboard, mentions where browsers, Discord, Steam or crypto wallets keep logins, or contains Discord or Telegram bot links. It also warns about obfuscated or native DLLs and program or script files in zips. Internet use, deleting files, loading other DLLs and opening web pages are listed as notes.

Results go in each entry's `scan`, and each checked file's SHA-256 in `latest.assets[].sha256`. Mod Manager shows warnings before installing and refuses a file whose hash doesn't match. Nothing is blocked. The bot comments the result on your submission issue.

No automatic check can prove a mod is safe. It catches the common tricks, not a determined attacker.

## Report a mod

If a mod is broken, harmful, or was listed by someone who doesn't own it, [report it](../../issues/new?template=report-mod.yml).

## How it works

- `mods.json` is the list. Mod Manager reads it straight from this repo.
- `.github/workflows/submit.yml` checks new submission issues and adds them (`scripts/submit.py`).
- `.github/workflows/remove.yml` handles removal requests (`scripts/remove.py`). Each entry's `submitted_by` records who added it.
- `.github/workflows/refresh.yml` updates every mod's latest release once an hour, and safety checks the ones that changed (`scripts/refresh.py`).

Listed mods aren't reviewed by a person, so only install mods you trust.

## Setup notes (repo owner)

- Create the labels `submission`, `removal` and `report`. Issue forms only apply labels that exist.
- In Settings → Actions → General, set workflow permissions to "Read and write".
