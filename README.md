# rom

Python app to find and download games, with a terminal interface and an SDL
controller GUI for the Anbernic RG34XX.

> English-language version of the original Portuguese project by
> [sostenesapollo](https://github.com/sostenesapollo/rom-cli). Thanks to the
> original author for the base work — this fork translates the interface and
> docs to English and tracks the upstream fixes.

## RG34XX app

The native app targets Anbernic Stock OS on the RG34XX. It uses the console's
Python, SDL2, and Pillow runtime, reads the built-in controls, and saves games
into the mounted `Roms` tree. The package includes the SDL2 Python binding used
by Stock OS apps.

To install directly to a mounted card, pass its existing `Roms` directory:

```bash
./package-device.sh "/path/to/card/Roms"
```

The script writes `APPS/ROM Shelf.sh`, `APPS/rom-shelf/`, and
`APPS/Imgs/ROM Shelf.png` under that directory. To build a package in the repo
instead, use `./package-device.sh device/ROMS`, then copy `device/ROMS/APPS`
into the card's `Roms` directory.

Controls: use the D-pad to move, **A** to browse/select, **Y** to search, and
**B** to go back. In the QWERTY search screen, **R** starts the search, **L** or
the on-screen **DEL** removes the last character, and **BACK** returns to the
platform list. In results, pressing down on the last item wraps to the first.

The app saves to existing Stock OS folders when present, matching names without
case sensitivity. For example: GB → `GB`, GBA → `GBA`, NES → `FC`, SNES → `SFC`,
PS1 → `PS`, Genesis → `MD`, and Master System → `SMS`.

Startup output is saved to `Roms/APPS/rom-shelf/log.txt` for troubleshooting.
Downloaded ZIP and 7z archives are unpacked and filtered to the selected
system's supported game formats. Unrelated files are discarded and the
downloaded archive is removed after successful extraction. PlayStation CUE/BIN
images keep their cue sheet and all referenced tracks together; launch the CUE
file. Unsupported game formats produce an on-screen error and leave the
archive in place. 7z extraction needs `7zz`, `7z`, `7za`, `7zr`, or `bsdtar` on
the device; ZIP extraction uses Python's standard library. Arcade/MAME ZIPs stay
compressed because the emulator loads those ZIPs directly.
The separate `rom-gui` utility serves a browser interface and accepts artwork
only from direct URLs to an already 282×216, 32-bit RGBA PNG; artwork import is
not part of the native Stock OS screen yet.

## Requirements

- Python 3.8+ for the CLI; the RG34XX package uses the Python runtime provided
  by Stock OS
- macOS or Linux
- `textual` (`install.sh` installs it into its own venv)

## Installation

```bash
git clone https://github.com/danisiber/rom-cli.git
cd rom-cli
./install.sh
```

This creates a venv in `~/.venvs/rom`, installs `textual`, and publishes `rom`
(and `rom-remote`) into `~/bin`. Use `PREFIX=/usr/local ./install.sh` for a
different destination.

## Usage

```bash
rom                          # opens the platform picker and browses
rom -p switch                # opens straight into the Switch catalog
rom -p switchports           # only the Switch ports/homebrew
rom "metroid"                # searches every source
rom -y -p gba "pokemon"      # downloads the best match without asking
rom --list "metroid"         # lists only, does not download
rom --print-url -p switch …  # prints the direct link (aria2/curl)
rom -l                       # lists the platforms
rom --index                  # builds/prints the catalog index
rom --refresh                # rebuilds the index (ignores the cache)
```

With no query, `rom` opens the **platform picker**; once you pick one, it lists
that platform's whole catalog (pages of 300, `n`/`b` to move) — so you can
browse without typing anything. Typing in the field and pressing `Enter` goes
back to searching.

In the UI: `↑↓` navigate, `space` mark, `d` download (the marked ones or the
current one), `p` switch platform, `n`/`b` page, `ctrl+b` options palette,
`ctrl+a` select all, `ctrl+n` clear, `q` quit.

| Flag | Description |
|------|-------------|
| `-p, --platform` | platform (switch, snes, gba, ps2, nds, wii…) |
| `-y, --yes` | download the best match without the menu |
| `--list` | list only |
| `--print-url` | resolve and print the direct link only |
| `--refresh` | rebuild the catalog index |
| `--index` | download/print the index and exit |
| `-n, --number` | how many results to show (default 15) |
| `-o, --out` | destination folder (default `~/Downloads/roms` or `$ROM_DIR`) |
| `-l, --platforms` | list platforms |

Platforms: `switch`, `switchports`, `ps5`, `ps4`, `ps3`, `psv`, `ps2`, `ps1`,
`psp`, `nds`, `gba`, `snes`, `pc`, `nes`, `gb`, `gbc`, `n64`, `3ds`, `gc`, `wii`,
`genesis`, `mastersystem`, `dreamcast`, `saturn`, `arcade`.

The CLI uses `ROM_DIR` when set, otherwise `~/ROMS` (or the detected device ROM
tree). Files are saved under the platform's conventional folder name.

## How it works

- **Switch**: the dlarchive index (`files_api.php`). The nsp-roms page embeds
  links with a token that expires; here `rom` resolves through the index and
  grabs a direct, token-free URL. It also works for NDS, GBA, SNES and PC.
- **Switch ports**: the `switchports` platform merges two sources — the dlarchive
  catalog and an Archive.org scan (`switch port` / `homebrew port` / `nsp`+`port`),
  with a 7-day cache. Around 35 ports (GTA, Halo, Simpsons Hit & Run, SM64 NX,
  Twilight Princess, Cave Story, Pizza Tower, Max Payne, Hello Neighbor, Diablo...).
- **PS3 and PS Vita**: NoPayStation — downloads `.pkg` straight from Sony's CDN
  (`zeus.dl.playstation.net`), no token needed.
- **PS2, PS1 and PSP**: RomsGames (search + a POST that returns the file).
- **PS4 and PS5**: dlpsgame (search via WP REST). The direct download works when
  the post links a supported host (mediafire, Google Drive, 1fichier); when it
  doesn't, `rom` shows the page so you can grab the link yourself.
- **Best sellers first**: while browsing a platform, the best-selling titles
  (Wikipedia lists, 30-day cache) come first with ★; the rest follow alphabetically.
  Platforms without a full listing (PS4/PS5) are browsed through that best-seller
  list itself.
- **Fallback**: Archive.org on platforms with a thin catalogue.
- The catalog index is cached (`~/.cache/rom-cli/dlarchive.json`, 12h TTL) —
  which makes searches instant. `--refresh` rebuilds it.
- Ranking is by title match, with a penalty for hacks/translations/betas and a
  preference for `Base` over `Update`/`DLC`.
- Files are validated before being written (zip, 7z, `PFS0` for `.nsp`, and
  `PKG`/`CNT` for `.pkg`).
- Downloads are resumable (`.part` + `Range`).

## Remote mode (`rom-remote`)

Runs on the Mac worker (`ssh mac`) and brings the files back. Useful when this
Mac's network blocks the download hosts.

```bash
rom-remote -p switch "mario kart"    # opens the UI on the worker
rom-remote -y -p snes "metroid"      # downloads there and syncs back here
```

Tune it with `ROM_REMOTE_HOST`, `ROM_REMOTE_DIR` and `ROM_DIR`.

## Notice

Only use what you have the right to.
