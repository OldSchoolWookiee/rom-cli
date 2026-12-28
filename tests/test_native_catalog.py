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
            items = rom.ArchiveOrg().browse("gba", limit=1000)
        self.assertEqual(len(items), 250)
        pages = [parse_qs(urlsplit(c.args[0]).query)["page"][0] for c in req.call_args_list]
        self.assertEqual(pages, ["1", "2", "3"])

    def test_deduplicates_titles_and_identifiers(self):
        with patch.object(rom, "request", return_value=response([
                doc(1, "Example Title"), doc(2, "EXAMPLE title"),
                doc(1, "Alternative Title"), doc(3, "Other Title")], 4)):
            self.assertEqual([r.title for r in rom.ArchiveOrg().browse("gb", limit=1000)],
                             ["Example Title", "Other Title"])

    def test_ten_platforms_use_scoped_catalog_not_shared_index(self):
        with patch.object(rom, "request", return_value=response([doc(1)], 1)) as req, \
                patch.object(rom.DLA, "all_items", side_effect=AssertionError("shared index")), \
                patch.object(rom, "load_popular", side_effect=AssertionError("popularity")):
            for pk in PLATFORMS:
                with self.subTest(pk=pk):
                    items = rom.ArchiveOrg().browse(pk, limit=1000)
                    self.assertEqual(items[0].meta["pk"], pk)
                    query = parse_qs(urlsplit(req.call_args.args[0]).query)["q"][0]
                    self.assertIn(rom.ArchiveOrg.tags[pk][0], query)
        self.assertEqual(req.call_count, 10)

    def test_cache_hit_and_platform_isolation(self):
        with patch.object(rom, "request", return_value=response([doc(1)], 1)) as req:
            rom.ArchiveOrg().browse("gba", limit=1000)
            rom.ArchiveOrg().browse("gba", limit=1000)
            rom.ArchiveOrg().browse("snes", limit=1000)
            self.assertEqual(req.call_count, 2)

    def test_old_cache_is_not_used(self):
        path = Path(self.temp.name) / "archive-browse-gba.json"
        path.write_text(json.dumps({"version": 3, "requested_limit": 1000,
                                    "fetched_at": rom.time.time(), "items": [doc(1)]}))
        with patch.object(rom, "request", return_value=response([doc(2)], 1)) as req:
            self.assertEqual(rom.ArchiveOrg().browse("gba", limit=1000)[0].title, "Example Title 2")
            req.assert_called_once()

    def test_expired_cache_survives_failed_refresh(self):
        with patch.object(rom, "request", return_value=response([doc(1)], 1)):
            rom.ArchiveOrg().browse("gba", limit=1000)
        path = Path(self.temp.name) / "archive-browse-gba.json"
        data = json.loads(path.read_text())
        data["fetched_at"] = 0
        path.write_text(json.dumps(data))
        with patch.object(rom, "request", return_value=(503, {}, b"")):
            self.assertEqual(rom.ArchiveOrg().browse("gba", limit=1000)[0].title, "Example Title 1")
        self.assertEqual(json.loads(path.read_text()), data)

    def test_partial_refresh_does_not_create_cache(self):
        with patch.object(rom, "request", side_effect=[
                response([doc(i) for i in range(200)], 400), (503, {}, b"")]):
            self.assertEqual(len(rom.ArchiveOrg().browse("gba", limit=1000)), 200)
        self.assertFalse((Path(self.temp.name) / "archive-browse-gba.json").exists())

    def test_repeated_page_stops_without_caching(self):
        page = response([doc(i) for i in range(200)], 10000)
        with patch.object(rom, "request", return_value=page) as req:
            self.assertEqual(len(rom.ArchiveOrg().browse("gba", limit=1000)), 200)
            self.assertEqual(req.call_count, 2)
        self.assertFalse((Path(self.temp.name) / "archive-browse-gba.json").exists())

    def test_first_page_failure_without_cache_raises(self):
        with patch.object(rom, "request", return_value=(503, {}, b"")):
            with self.assertRaisesRegex(RuntimeError, "503"):
                rom.ArchiveOrg().browse("gba", limit=1000)

    def test_native_archive_query_matches_metadata_and_keeps_valid_title_words(self):
        with patch.object(rom, "request", return_value=response([
                doc(1, "Example Stones"), doc(2, "Example Homebrew"),
                doc(3, "Example complete set")], 3)) as req:
            items, cursor, _ = rom.native_archive_page("gba", 1, None)
        query = parse_qs(urlsplit(req.call_args.args[0]).query)["q"][0]
        self.assertIn('"Game Boy Advance"', query)
        self.assertIn('"GBA"', query)
        self.assertNotIn("title:", query)
        self.assertEqual([r.title for r in items], ["Example Stones", "Example Homebrew"])
        self.assertIsNone(cursor)

    def test_romsgames_catalog_only_uses_platform_links_and_next_page(self):
        html = b"""
        <a href="/gameboy-advance-rom-example/">Example Title</a>
        <a href="/gameboy-advance-rom-other/"><img alt="Other Title"></a>
        <a href="/gameboy-color-rom-other/">Wrong Platform</a>
        <a href="https://example.test/gameboy-advance-rom-external/">External</a>
        <a href="?page=2" rel="next">Next</a>"""
        start = rom.RomsGames.base + "/roms/gameboy-advance/"
        with patch.object(rom, "request", return_value=(200, {}, html)):
            items, cursor, _ = rom.native_romsgames_page("gba", start, "gameboy-advance")
        self.assertEqual([r.title for r in items], ["Example Title", "Other Title"])
        self.assertEqual(cursor, start + "?page=2")

    def test_progressive_catalog_resumes_without_total_record_cap(self):
        pk = "gba"
        spec = ("archive.org", 1, None)
        def page(_pk, number, _prefix):
            items = [rom.Result("archive.org", f"Example {i}", "GBA",
                     f"https://example.test/item/{i}", meta={"pk": pk})
                     for i in range((number-1)*200, number*200)]
            return items, number + 1 if number < 7 else None, (number,)
        with patch.object(rom, "native_archive_page", side_effect=page) as fetch, \
                patch.object(rom, "NATIVE_CATALOG_PAGES", 3):
            first, pending, _ = rom.native_source_catalog(pk, spec)
            self.assertEqual(len(first), 600)
            self.assertTrue(pending)
            second, pending, _ = rom.native_source_catalog(pk, spec)
            self.assertTrue(pending)
            self.assertEqual(len(second), 1200)
            last, pending, _ = rom.native_source_catalog(pk, spec)
            self.assertFalse(pending)
            self.assertEqual(len(last), 1400)
            rom.native_source_catalog(pk, spec)
            self.assertEqual([c.args[1] for c in fetch.call_args_list], list(range(1, 8)))

    def test_native_merges_both_sources_and_preserves_alternative(self):
        def page(_pk, _cursor, prefix):
            source = "romsgames" if prefix else "archive.org"
            title = "Example Title" if prefix else "example title"
            return [rom.Result(source, title, "GBA", f"https://example.test/{source}",
                               meta={"pk": "gba"})], None, (source,)
        with patch.object(rom, "native_archive_page", side_effect=page), \
                patch.object(rom, "native_romsgames_page", side_effect=page):
            items = rom.native_browse_items("gba")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].source, "romsgames")
        self.assertEqual(items[0].meta["catalog_alternates"][0]["source"], "archive.org")
        self.assertFalse(items.pending)

    def test_failed_secondary_does_not_hide_primary(self):
        item = rom.Result("archive.org", "Example", "GBA", "https://example.test/a")
        with patch.object(rom, "native_archive_page", return_value=([item], None, ("a",))), \
                patch.object(rom, "native_romsgames_page", side_effect=RuntimeError("403")):
            items = rom.native_browse_items("gba")
        self.assertEqual(len(items), 1)
        self.assertTrue(items.pending)
        self.assertTrue(any("403" in error for error in items.errors))

    def test_search_discoveries_are_reused_by_browse(self):
        item = rom.Result("romsgames", "Search discovery", "GBA", "https://example.test/s")
        with patch.object(rom, "search", return_value=[item]):
            rom.native_search("discovery", "gba")
        with patch.object(rom, "native_archive_page", return_value=([], None, ())), \
                patch.object(rom, "native_romsgames_page", side_effect=RuntimeError("503")):
            items = rom.native_browse_items("gba")
        self.assertEqual([r.title for r in items], ["Search discovery"])
        self.assertFalse(rom.native_read_cache(rom.native_search_path("gb")))

    def test_resolution_failure_uses_alternate_without_changing_stock_folder(self):
        primary = rom.Result("romsgames", "Example", "GBA", "https://example.test/primary",
                             meta={"pk": "gba"})
        alternate = rom.Result("archive.org", "Example", "GBA", "https://example.test/alternate",
                               meta={"pk": "gba", "exts": ["gba"]})
        primary.meta["catalog_alternates"] = [rom.native_result_record(alternate)]
        payload = bytes(range(256)) * 8
        def fake_stream(_url, _referer, _cb, dest):
            Path(dest).write_bytes(payload)
        with patch.object(rom.SOURCES["romsgames"], "resolve", side_effect=RuntimeError("403")), \
                patch.object(rom.SOURCES["archive.org"], "resolve",
                             return_value=("https://example.test/file", "example.gba")) as resolve, \
                patch.object(rom, "stream", side_effect=fake_stream):
            path = Path(rom.download(primary, self.temp.name))
        self.assertEqual(path.parent.name, "GBA")
        self.assertEqual(path.read_bytes(), payload)
        resolve.assert_called_once()

    def test_native_source_specs_cover_ten_platforms(self):
        for pk in PLATFORMS:
            specs = rom.native_source_specs(pk)
            self.assertEqual(specs[0][0], "archive.org")
            self.assertTrue(any(name.startswith("romsgames-") for name, *_ in specs))

    def test_native_saved_page_survives_failure(self):
        spec = ("archive.org", 1, None)
        item = rom.Result("archive.org", "Example", "GBA", "https://example.test/a")
        with patch.object(rom, "native_archive_page", side_effect=[
                ([item], 2, ("a",)), RuntimeError("offline")]):
            records, pending, error = rom.native_source_catalog("gba", spec)
        self.assertEqual(len(records), 1)
        self.assertTrue(pending)
        self.assertEqual(error, "offline")
        with patch.object(rom, "native_archive_page", return_value=([], None, ())) as fetch:
            records, pending, _ = rom.native_source_catalog("gba", spec)
        self.assertEqual(fetch.call_args.args[1], 2)
        self.assertEqual(len(records), 1)
        self.assertFalse(pending)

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
