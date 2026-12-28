# ROM Shelf

Python app to find and download games, with a terminal interface and an SDL
controller GUI for Anbernic Stock OS on H700 handhelds.

> English-language version of the original Portuguese project by
> [sostenesapollo](https://github.com/sostenesapollo/rom-cli). Thanks to the
> original author for the base work — this fork translates the interface and
> docs to English and tracks the upstream fixes.

## Anbernic Stock OS app

The native app was tested on the RG34XX and targets the shared H700 Stock OS
app environment used by RG35XX Plus, RG35XX H, RG35XX SP, RG35XX Pro, and
RG35XX 2024. The original non-H700 RG35XX and alternative firmware are not
covered by this compatibility target. It uses the console's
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
the on-screen **DEL** removes the last character. Select **SYM** to switch to
punctuation and **ABC** to return to letters. In results, pressing down on the
last item wraps to the first. Browse lists start in alphabetical order; **L**
toggles A–Z/Z–A and **R** moves down one screen (six entries). Search filters the same reviewed catalog by title and author.

The app saves to existing Stock OS folders when present, matching names without
case sensitivity. For example: GB → `GB`, GBA → `GBA`, NES → `FC`, SNES → `SFC`,
PS1 → `PS`, Genesis → `MD`, and Master System → `SMS`.

### Verified native catalog

Browse and Find on Stock OS use the reviewed `bin/native-games.json` catalog,
not the CLI's broader search providers. All ten existing platform slots are
unchanged. The bundled starter catalog contains 43 entries from creator or
official game-jam release pages across nine platforms; Arcade remains available
but empty until a compatible, authorized direct download is reviewed. No game
binary is bundled. Catalog size is not a promise of availability or playability.

Each entry records a platform, developer, filename, direct HTTPS download URL,
optional reviewed alternate URLs, permission rationale, evidence URL, exact file size and SHA-256 or Git blob
SHA-1. Add entries only after checking that the author or authorized publisher
offers the binary for free download; do not treat an unverified third-party
upload or the word “homebrew” as evidence. Git blob hashes are format
identifiers for integrity, not proof of authorship. Prefer SHA-256 when published.

Only the selected platform is checked in parallel (four workers maximum). A
bounded binary GET checks the response, declared size when available, and
applicable format signature. Binary responses with generic MIME types,
shorter valid ranges or chunked transfers are supported. If a reviewed URL is
unavailable, the next reviewed URL is checked. GBA Jam entries use raw files
pinned to the official repository revision and keep the original release page
file URLs as alternatives; both must match the same expected digest.
Successful availability checks are cached for six hours and failed checks for
two minutes under `$XDG_CACHE_HOME/rom-cli` (default `~/.cache/rom-cli`).
Changed entries and the new cache format invalidate previous checks; expired
positive results are never used as an offline fallback. Availability is checked
again when downloading, and the complete file's expected size and digest are
checked before extraction. Entries with unavailable links are hidden. The list is
deduplicated by normalized title/author and file digest; a working alternate
can replace a failed one. No 200-entry screen limit remains.

The CLI and browser UI are not changed by this native catalog policy. An
empty platform or search can be an expected outcome; no unreviewed sources
are silently enabled. To run the offline tests:
```bash
python3 -m unittest discover -s tests -v
```

Startup output, per-source probe rejection reasons and platform availability counts are appended to `Roms/APPS/rom-shelf/log.txt` for troubleshooting.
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

- Python 3.8+ for the CLI; the device app uses the Python runtime provided by
  H700 Stock OS
- macOS or Linux
- `textual` (`install.sh` installs it into its own venv)

## Installation

```bash
git clone https://github.com/danisiber/rom-cli.git
cd rom-cli
./install.sh
```

This creates `build/venv` and `build/bin/` inside this checkout. It installs
`textual` there and writes the `rom` and `rom-gui` launchers beside the local
build. Nothing is installed under your home directory. Run the CLI with
`./build/bin/rom`; `package-device.sh` packages the Stock OS app from this repo.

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

With no query, `rom` opens the **platform picker**. Choose a platform to browse
its available listing; some sources provide a full catalog, while others only
provide the best-selling titles. Typing a game name and pressing `Enter` starts
a search.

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

- **Device browsing**: each platform loads its own list. GBA/SNES and platforms
  without a working popularity listing use a platform-scoped Archive.org query;
  those results are cached separately for 6 hours. The old DLArchive listing
  endpoint now rejects public index requests, so device browsing no longer uses
  its shared all-platform index. GBA/SNES searches also query RomsGames, so
  short prefixes such as `POKE` can return matching titles there.
- **Switch and Switch ports**: the CLI still has the DLArchive integration and
  an Archive.org scan for ports (`switch port` / `homebrew port` / `nsp`+`port`).
  DLArchive listing requests may be unavailable; Archive.org is the fallback.
- **PS3 and PS Vita**: NoPayStation — downloads `.pkg` straight from Sony's CDN
  (`zeus.dl.playstation.net`), no token needed.
- **Classic systems**: RomsGames (search + a POST that returns the file) serves
  NES, GB/GBC, GBA/SNES, N64, PS1/PS2/PSP, 3DS, GameCube, Wii and Sega systems.
- **PS4 and PS5**: dlpsgame (search via WP REST). The direct download works when
  the post links a supported host (mediafire, Google Drive, 1fichier); when it
  doesn't, `rom` shows the page so you can grab the link yourself.
- **Best sellers**: Wikipedia popularity lists are cached per platform for 30
  days. They provide the browse list for platforms without a full listing and
  sort results when a source has a full catalog.
- The CLI caches source data under `~/.cache/rom-cli/`. `--refresh` rebuilds
  supported caches; it cannot restore a source endpoint that is unavailable.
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
