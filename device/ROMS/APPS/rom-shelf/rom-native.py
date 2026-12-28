#!/usr/bin/env python3
"""Controller driven SDL front end for Anbernic H700 Stock OS devices."""
import ctypes
import importlib.util
from importlib.machinery import SourceFileLoader
import os
import struct
import sys
import threading
import time
import traceback
import zipfile

APP_DIR = os.path.dirname(os.path.abspath(__file__))
for candidate in (os.path.join(APP_DIR, "sdl2.zip"),
                  "/mnt/mmc/Roms/APPS/clock/sdl2.zip",
                  "/mnt/mmc/Roms/APPS/img_browser/sdl2.zip"):
    if os.path.isfile(candidate):
        sys.path.insert(0, candidate + "/usr/lib/python3/dist-packages")
        break
os.environ.setdefault("PYSDL2_DLL_PATH", "/usr/lib")

loader = SourceFileLoader("rom_backend", os.path.join(APP_DIR, "rom"))
spec = importlib.util.spec_from_loader("rom_backend", loader)
rom = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rom)

import sdl2
from PIL import Image, ImageDraw, ImageFont

PLATFORMS = ("gb", "gba", "gbc", "nes", "snes", "n64", "ps1", "genesis", "mastersystem", "arcade")
ROM_FOLDERS = rom.ROM_FOLDERS
W, H = 720, 480
BG = (16, 23, 34)
PANEL = (29, 41, 58)
BLUE = (42, 114, 206)
TEXT = (244, 247, 251)
MUTED = (160, 176, 195)
GREEN = (87, 196, 142)
RED = (235, 105, 105)
FONT_PATH = "/mnt/vendor/bin/default.ttf"
if not os.path.isfile(FONT_PATH):
    FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"

mapping = {304: "A", 305: "B", 306: "Y", 307: "X", 308: "L1", 309: "R1",
           314: "L2", 315: "R2", 17: "DY", 16: "DX", 310: "SELECT", 311: "START"}


class Shelf:
    def __init__(self, outdir):
        self.outdir = outdir
        self.page = "platforms"
        self.pk_index = 0
        self.items = []
        self.cursor = 0
        self.scroll = 0
        self.browsing = False
        self.catalog_note = ""
        self.sort_desc = False
        self.query = ""
        self.message = "A Browse   Y Search   B Exit"
        self.busy = False
        self.dirty = True
        self.lock = threading.Lock()
        self.key_row = 0
        self.key_col = 0
        self.symbols = False
        self.alpha_keyboard = [list("QWERTYUIOP"), list("ASDFGHJKL"),
                               list("ZXCVBNM") + ["DEL"], list("1234567890"),
                               ["-", "'", "SPACE", "SYM", "FIND"]]
        self.symbol_keyboard = [list("1234567890"), list("@#$%&*()!?"),
                                list(".,:;+-=_/") + ["DEL"],
                                list("[]{}<>\\|") + ["\"", "'"],
                                ["SPACE", "ABC", "FIND"]]
        self.running = True
        self.image = Image.new("RGBA", (W, H), BG + (255,))
        self.draw = ImageDraw.Draw(self.image)
        self.fonts = {s: ImageFont.truetype(FONT_PATH, s) for s in (15, 18, 20, 24, 30)}
        if sdl2.SDL_Init(sdl2.SDL_INIT_VIDEO | sdl2.SDL_INIT_EVENTS) != 0:
            raise RuntimeError("SDL init: " + sdl2.SDL_GetError().decode("utf-8", "replace"))
        self.window = sdl2.SDL_CreateWindow(b"ROM Shelf", 0, 0, 0, 0,
                    sdl2.SDL_WINDOW_FULLSCREEN_DESKTOP | sdl2.SDL_WINDOW_SHOWN)
        if not self.window:
            raise RuntimeError("SDL window: " + sdl2.SDL_GetError().decode("utf-8", "replace"))
        self.renderer = sdl2.SDL_CreateRenderer(self.window, -1, sdl2.SDL_RENDERER_ACCELERATED)
        if not self.renderer:
            self.renderer = sdl2.SDL_CreateRenderer(self.window, -1, sdl2.SDL_RENDERER_SOFTWARE)
        if not self.renderer:
            raise RuntimeError("SDL renderer: " + sdl2.SDL_GetError().decode("utf-8", "replace"))
        sdl2.SDL_SetHint(sdl2.SDL_HINT_RENDER_SCALE_QUALITY, b"0")
        self.input_file = open(self._input_path(), "rb", buffering=0)
        os.set_blocking(self.input_file.fileno(), False)

    @staticmethod
    def _input_path():
        # H700 Stock OS builds can enumerate the gamepad differently. Prefer
        # the kernel's joystick symlink and retain event1 for older images.
        by_path = "/dev/input/by-path"
        if os.path.isdir(by_path):
            for name in sorted(os.listdir(by_path)):
                if name.endswith("event-joystick"):
                    path = os.path.realpath(os.path.join(by_path, name))
                    if os.path.exists(path):
                        return path
        for path in ("/dev/input/event1", "/dev/input/event0"):
            if os.path.exists(path):
                return path
        raise RuntimeError("No controller input device found in /dev/input")

    @property
    def keyboard(self):
        return self.symbol_keyboard if self.symbols else self.alpha_keyboard

    @property
    def pk(self):
        return PLATFORMS[self.pk_index]

    def text(self, xy, value, size=20, fill=TEXT, anchor=None):
        self.draw.text(xy, str(value), fill=fill, font=self.fonts[size], anchor=anchor)

    def box(self, rect, fill, outline=None, radius=10):
        self.draw.rounded_rectangle(rect, radius=radius, fill=fill, outline=outline)

    def render(self):
        self.image = Image.new("RGBA", (W, H), BG + (255,))
        self.draw = ImageDraw.Draw(self.image)
        self.box((15, 14, W - 15, 54), PANEL)
        self.text((30, 22), "ROM SHELF", 24, BLUE)
        if self.page == "platforms":
            self._platforms()
        elif self.page == "keyboard":
            self._keyboard()
        else:
            self._results()
        self.box((15, H - 43, W - 15, H - 10), PANEL, radius=7)
        if self.page == "keyboard":
            msg = "D-pad Move   A Select   L Delete   R Find   B Back"
        elif self.page == "platforms":
            msg = "D-pad Move   A Browse   Y Search   B Exit"
        elif self.browsing and not self.busy:
            order = "Z-A" if self.sort_desc else "A-Z"
            msg = f"D-pad Move   A Download   L Sort {order}   R Page +6   B Back"
        else:
            msg = self.message[:95]
        self.text((27, H - 35), msg, 15, MUTED)
        pixels = self.image.tobytes()
        surf = sdl2.SDL_CreateRGBSurfaceWithFormatFrom(pixels, W, H, 32, W * 4, sdl2.SDL_PIXELFORMAT_RGBA32)
        texture = sdl2.SDL_CreateTextureFromSurface(self.renderer, surf)
        sdl2.SDL_FreeSurface(surf)
        ow, oh = ctypes.c_int(), ctypes.c_int()
        sdl2.SDL_GetWindowSize(self.window, ctypes.byref(ow), ctypes.byref(oh))
        rect = sdl2.SDL_Rect(0, 0, ow.value, oh.value)
        sdl2.SDL_RenderCopy(self.renderer, texture, None, rect)
        sdl2.SDL_RenderPresent(self.renderer)
        sdl2.SDL_DestroyTexture(texture)

    def _platforms(self):
        self.text((24, 68), "Choose a system", 20, MUTED)
        cols, cell_w, cell_h = 2, 330, 57
        for i, pk in enumerate(PLATFORMS):
            x = 22 + (i % cols) * 344
            y = 103 + (i // cols) * cell_h
            selected = i == self.pk_index
            self.box((x, y, x + cell_w, y + 48), BLUE if selected else PANEL, radius=8)
            self.text((x + 14, y + 12), rom.PLATFORM_LABELS.get(pk, pk.upper()), 20)
            self.text((x + cell_w - 18, y + 14), ROM_FOLDERS.get(pk, pk.upper()), 15, MUTED, "ra")

    def _keyboard(self):
        self.text((24, 68), "Search title", 20, MUTED)
        self.box((22, 96, W - 22, 137), PANEL)
        self.text((35, 105), self.query or "Enter a game name", 20, TEXT if self.query else MUTED)
        widths = {"SPACE": 150, "FIND": 85, "SYM": 78, "ABC": 78,
                  "DEL": 65, "BACK": 85}
        for row, keys in enumerate(self.keyboard):
            row_width = sum(widths.get(key, 58) for key in keys) + (len(keys) - 1) * 5
            x = (W - row_width) // 2
            y = 153 + row * 53
            for col, key in enumerate(keys):
                ww = widths.get(key, 58)
                active = row == self.key_row and col == self.key_col
                self.box((x, y, x + ww, y + 43), BLUE if active else PANEL, radius=7)
                shown = {"SPACE": "SPACE", "DEL": "DEL"}.get(key, key)
                self.text((x + ww // 2, y + 11), shown, 15, anchor="mt")
                x += ww + 5

    def _results(self):
        label = rom.PLATFORM_LABELS.get(self.pk, self.pk.upper())
        heading = f"{label}  ·  {self.query}" if self.query else f"{label} catalog"
        if self.browsing and self.catalog_note:
            heading += " · " + self.catalog_note
        self.text((24, 68), heading[:65], 20, MUTED)
        if self.busy and not self.items:
            self.box((30, 170, W - 30, 265), PANEL)
            self.text((55, 200), self.message[:70], 20)
            return
        visible = 6
        for j in range(self.scroll, min(len(self.items), self.scroll + visible)):
            r = self.items[j]
            y = 102 + (j - self.scroll) * 55
            self.box((22, y, W - 22, y + 47), BLUE if j == self.cursor else PANEL, radius=8)
            title = r.title[:58]
            self.text((34, y + 6), title, 18)
            sub = " · ".join(x for x in (r.kind, r.size, r.source) if x)[:72]
            self.text((35, y + 28), sub, 15, MUTED)
        if not self.items and not self.busy:
                detail = self.message if self.message.startswith(("Error:", "No listing")) else "No results. Press B to return."
                self.text((32, 180), detail[:70], 20, RED if detail.startswith("Error:") else MUTED)
        self.text((W - 24, H - 58), f"{self.cursor + 1}/{len(self.items)}", 15, MUTED, "ra")

    def load(self, search=False):
        if self.busy:
            return
        self.busy, self.page = True, "results"
        self.browsing, self.sort_desc = not search, False
        self.catalog_note = ""
        self.items, self.cursor, self.scroll = [], 0, 0
        self.message = "Searching the catalog…" if search else "Loading platform catalog…"
        def work():
            try:
                if search:
                    found = rom.native_search(self.query, self.pk)
                    found = rom.rank(found, self.query)
                else:
                    found = rom.native_browse_items(self.pk)
                    found.sort(key=lambda item: rom.norm(item.title))
                with self.lock:
                    self.items = found
                self.message = f"{len(found)} games · A Download · B Back"
                if not search and getattr(found, "errors", ()):
                    errors = found.errors
                    failed = []
                    if any(x.startswith("romsgames-") for x in errors):
                        failed.append("RomsGames")
                    if any(x.startswith("archive.org:") for x in errors):
                        failed.append("Archive.org")
                    self.catalog_note = " / ".join(failed) + " unavailable"
                elif not search and getattr(found, "pending", False):
                    self.catalog_note = "Reopen to load more"
                if not found and not search:
                    self.message = "No catalog entries found. Try Find instead."
                    self.dirty = True
            except Exception as e:
                with self.lock:
                    self.message = ("Error: " + str(e))[:95]
                    self.dirty = True
            finally:
                self.busy = False
                with self.lock:
                    self.dirty = True
        threading.Thread(target=work, daemon=True).start()

    def start_download(self):
        if self.busy or not self.items:
            return
        result = self.items[self.cursor]
        self.busy = True
        self.message = ("Downloading " + result.title)[:95]
        def progress(_read, _total, msg):
            with self.lock:
                self.message = msg[:95]
                self.dirty = True
        def work():
            try:
                path = rom.download(result, self.outdir, progress)
                self.message = ("Saved " + os.path.basename(path))[:95]
            except Exception as e:
                self.message = ("Download error: " + str(e))[:95]
            finally:
                self.busy = False
                with self.lock:
                    self.dirty = True
        threading.Thread(target=work, daemon=True).start()

    def key_event(self, code, value):
        if value == 0:
            return
        name = mapping.get(code)
        if name is None:
            return
        self.dirty = True
        if name == "DY":
            step = 1 if value == 1 else -1
            if self.page == "platforms":
                self.pk_index = max(0, min(len(PLATFORMS) - 1, self.pk_index + step * 2))
            elif self.page == "results" and self.items:
                self.cursor = (self.cursor + step) % len(self.items)
                if self.cursor < self.scroll: self.scroll = self.cursor
                if self.cursor >= self.scroll + 6: self.scroll = self.cursor - 5
            elif self.page == "keyboard":
                self.key_row = max(0, min(len(self.keyboard) - 1, self.key_row + step))
                self.key_col = min(self.key_col, len(self.keyboard[self.key_row]) - 1)
        elif name == "DX":
            step = 1 if value == 1 else -1
            if self.page == "keyboard":
                row_keys = self.keyboard[self.key_row]
                self.key_col = (self.key_col + step) % len(row_keys)
            elif self.page == "platforms":
                self.pk_index = max(0, min(len(PLATFORMS) - 1, self.pk_index + step))
        elif name == "B":
            if self.page == "keyboard": self.page = "platforms"
            elif self.page == "results": self.page = "platforms"
            else: self.running = False
        elif name == "L1" and self.page == "keyboard":
            self.query = self.query[:-1]
        elif name == "L1" and self.page == "results" and self.browsing and self.items:
            selected = self.items[self.cursor]
            self.sort_desc = not self.sort_desc
            self.items.sort(key=lambda item: rom.norm(item.title), reverse=self.sort_desc)
            self.cursor = self.items.index(selected)
            if self.cursor < self.scroll:
                self.scroll = self.cursor
            elif self.cursor >= self.scroll + 6:
                self.scroll = self.cursor - 5
        elif name == "R1" and self.page == "keyboard":
            if self.query.strip(): self.load(True)
        elif name == "R1" and self.page == "results" and self.browsing and self.items:
            self.scroll = min(max(0, len(self.items) - 6), self.scroll + 6)
            self.cursor = self.scroll
        elif name == "Y" and self.page == "platforms":
            self.query, self.key_row, self.key_col, self.page = "", 0, 0, "keyboard"
        elif name == "A":
            if self.page == "platforms": self.load(False)
            elif self.page == "results": self.start_download()
            elif self.page == "keyboard":
                key = self.keyboard[self.key_row][self.key_col]
                if key == "SPACE": self.query += " "
                elif key == "DEL": self.query = self.query[:-1]
                elif key == "FIND":
                    if self.query.strip(): self.load(True)
                elif key == "SYM":
                    self.symbols = True
                    self.key_row, self.key_col = 0, 0
                elif key == "ABC":
                    self.symbols = False
                    self.key_row, self.key_col = 0, 0
                else: self.query += key
        elif name == "X" and self.page == "keyboard":
            self.query += " "

    def run(self):
        self.render()
        self.dirty = False
        while self.running:
            while True:
                try:
                    data = os.read(self.input_file.fileno(), 24)
                    if len(data) != 24:
                        break
                    _sec, _usec, _type, code, value = struct.unpack("llHHI", data)
                    # The driver reports negative directions as unsigned 32-bit values.
                    self.key_event(code, 0 if value == 0 else 1 if value == 1 else -1)
                except BlockingIOError:
                    break
            with self.lock:
                if self.dirty:
                    self.render()
                    self.dirty = False
            time.sleep(0.005)
        sdl2.SDL_DestroyRenderer(self.renderer)
        sdl2.SDL_DestroyWindow(self.window)
        sdl2.SDL_Quit()


def main():
    outdir = os.path.abspath(os.path.expanduser(os.environ.get("ROM_DIR") or rom.OUT_DIR))
    os.makedirs(outdir, exist_ok=True)
    Shelf(outdir).run()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        with open(os.path.join(APP_DIR, "log.txt"), "a") as log:
            traceback.print_exc(file=log)
        raise
