"""Offline regression tests for handheld catalog browsing."""
import ast
import importlib.util
from importlib.machinery import SourceFileLoader
import json
from pathlib import Path
import tempfile
import unittest
import zipfile
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
loader = SourceFileLoader("test_rom_backend", str(ROOT / "bin" / "rom"))
spec = importlib.util.spec_from_loader(loader.name, loader)
rom = importlib.util.module_from_spec(spec)
loader.exec_module(rom)

PLATFORMS = ("gb", "gba", "gbc", "nes", "snes", "n64",
             "ps1", "genesis", "mastersystem", "arcade")


def doc(i, title=None):
    return {"identifier": f"example-{i}", "title": title or f"Example Title {i}"}


def response(docs, total):
    return 200, {}, json.dumps({"response": {"docs": docs, "numFound": total}}).encode()


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cache = patch.object(rom, "CACHE_DIR", self.temp.name)
        self.cache.start()
        self.addCleanup(self.cache.stop)

    def test_multiple_pages_even_if_first_page_is_filtered(self):
        first = [doc(i, "Example Collection") for i in range(200)]
        second = [doc(i) for i in range(200, 400)]
        third = [doc(i) for i in range(400, 450)]
        with patch.object(rom, "request", side_effect=[
                response(first, 450), response(second, 450), response(third, 450)]) as req:
            items = rom.native_browse_items("gba")
        self.assertEqual(len(items), 250)
        pages = [parse_qs(urlsplit(c.args[0]).query)["page"][0] for c in req.call_args_list]
        self.assertEqual(pages, ["1", "2", "3"])

    def test_deduplicates_titles_and_identifiers(self):
        with patch.object(rom, "request", return_value=response([
                doc(1, "Example Title"), doc(2, "EXAMPLE title"),
                doc(1, "Alternative Title"), doc(3, "Other Title")], 4)):
            self.assertEqual([r.title for r in rom.native_browse_items("gb")],
                             ["Example Title", "Other Title"])

    def test_ten_platforms_use_scoped_catalog_not_shared_index(self):
        with patch.object(rom, "request", return_value=response([doc(1)], 1)) as req, \
                patch.object(rom.DLA, "all_items", side_effect=AssertionError("shared index")), \
                patch.object(rom, "load_popular", side_effect=AssertionError("popularity")):
            for pk in PLATFORMS:
                with self.subTest(pk=pk):
                    items = rom.native_browse_items(pk)
                    self.assertEqual(items[0].meta["pk"], pk)
                    query = parse_qs(urlsplit(req.call_args.args[0]).query)["q"][0]
                    self.assertIn(rom.ArchiveOrg.tags[pk][0], query)
        self.assertEqual(req.call_count, 10)

    def test_cache_hit_and_platform_isolation(self):
        with patch.object(rom, "request", return_value=response([doc(1)], 1)) as req:
            rom.native_browse_items("gba")
            rom.native_browse_items("gba")
            rom.native_browse_items("snes")
            self.assertEqual(req.call_count, 2)

    def test_old_cache_is_not_used(self):
        path = Path(self.temp.name) / "archive-browse-gba.json"
        path.write_text(json.dumps({"version": 3, "requested_limit": 1000,
                                    "fetched_at": rom.time.time(), "items": [doc(1)]}))
        with patch.object(rom, "request", return_value=response([doc(2)], 1)) as req:
            self.assertEqual(rom.native_browse_items("gba")[0].title, "Example Title 2")
            req.assert_called_once()

    def test_expired_cache_survives_failed_refresh(self):
        with patch.object(rom, "request", return_value=response([doc(1)], 1)):
            rom.native_browse_items("gba")
        path = Path(self.temp.name) / "archive-browse-gba.json"
        data = json.loads(path.read_text())
        data["fetched_at"] = 0
        path.write_text(json.dumps(data))
        with patch.object(rom, "request", return_value=(503, {}, b"")):
            self.assertEqual(rom.native_browse_items("gba")[0].title, "Example Title 1")
        self.assertEqual(json.loads(path.read_text()), data)

    def test_partial_refresh_does_not_create_cache(self):
        with patch.object(rom, "request", side_effect=[
                response([doc(i) for i in range(200)], 400), (503, {}, b"")]):
            self.assertEqual(len(rom.native_browse_items("gba")), 200)
        self.assertFalse((Path(self.temp.name) / "archive-browse-gba.json").exists())

    def test_repeated_page_stops_without_caching(self):
        page = response([doc(i) for i in range(200)], 10000)
        with patch.object(rom, "request", return_value=page) as req:
            self.assertEqual(len(rom.native_browse_items("gba")), 200)
            self.assertEqual(req.call_count, 2)
        self.assertFalse((Path(self.temp.name) / "archive-browse-gba.json").exists())

    def test_first_page_failure_without_cache_raises(self):
        with patch.object(rom, "request", return_value=(503, {}, b"")):
            with self.assertRaisesRegex(RuntimeError, "503"):
                rom.native_browse_items("gba")

    def test_zip_validation_and_extraction_preserve_stock_os_behavior(self):
        path = Path(self.temp.name) / "example.zip"
        payload = bytes(range(256)) * 8
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("example.gba", payload)
            archive.writestr("readme.txt", "Example")
        self.assertTrue(rom.validate(str(path)))
        result = Path(rom.extract_archive(str(path), "gba"))
        self.assertEqual(result.read_bytes(), payload)
        self.assertFalse(path.exists())

    def test_arcade_zip_is_kept(self):
        path = Path(self.temp.name) / "arcade.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("fixture.bin", bytes(range(256)) * 8)
        self.assertEqual(rom.extract_archive(str(path), "arcade"), str(path))
        self.assertTrue(path.exists())

    def test_invalid_small_file_is_rejected(self):
        path = Path(self.temp.name) / "invalid.zip"
        path.write_bytes(b"not an archive")
        self.assertFalse(rom.validate(str(path)))

    def test_device_files_match_and_platform_ui_is_unchanged(self):
        device = ROOT / "device/ROMS/APPS/rom-shelf"
        for name in ("rom", "rom-native.py"):
            self.assertEqual((device / name).read_bytes(), (ROOT / "bin" / name).read_bytes())
        tree = ast.parse((device / "rom-native.py").read_text())
        platform_assignment = next(n for n in tree.body if isinstance(n, ast.Assign)
                                   and any(isinstance(t, ast.Name) and t.id == "PLATFORMS"
                                           for t in n.targets))
        self.assertEqual(ast.literal_eval(platform_assignment.value), PLATFORMS)


if __name__ == "__main__":
    unittest.main()
