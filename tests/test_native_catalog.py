import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import urllib.error
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bin"))
import native_catalog as nc
from importlib.machinery import SourceFileLoader

loader = SourceFileLoader("test_rom_backend", str(ROOT / "bin" / "rom"))
spec = importlib.util.spec_from_loader(loader.name, loader)
rom = importlib.util.module_from_spec(spec)
loader.exec_module(rom)


def record(title="Example", platform="gba", filename="game.gba", blob=b"A" * 2048):
    return {"title": title, "author": "Example Studio", "platform": platform,
            "filename": filename, "url": "https://example.test/" + filename,
            "permission": "Author's free release", "evidence": "https://example.test/license",
            "size": len(blob), "digest": "sha256:" + hashlib.sha256(blob).hexdigest()}


class Response(io.BytesIO):
    def __init__(self, data, status=200, headers=None, url="https://example.test/game.gba"):
        super().__init__(data)
        self.status = status
        self.headers = headers or {}
        self.url = url

    def geturl(self):
        return self.url


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manifest = self.root / "games.json"
        self.now = 100000
        self.calls = []
        self.bad_urls = set()
        self.catalog = nc.Catalog(rom, str(self.manifest), str(self.root / "cache"),
                                  check=self.check, clock=lambda: self.now)

    def check(self, e):
        self.calls.append(e["url"])
        return e["url"] not in self.bad_urls

    def write(self, records):
        self.manifest.write_text(json.dumps({"version": 1, "games": records}))

    def test_platforms_manifest_and_packaging(self):
        self.assertEqual(len(nc.PLATFORMS), 10)
        self.assertEqual(set(nc.PLATFORMS), set(nc.FORMATS))
        entries = json.loads((ROOT / "bin" / "native-games.json").read_text())["games"]
        self.assertTrue(entries)
        self.assertTrue(all(nc.valid_entry(e) for e in entries))
        self.assertTrue(all(e["platform"] in nc.PLATFORMS for e in entries))
        for filename in ("rom", "rom-native.py", "native_catalog.py", "native-games.json"):
            self.assertEqual((ROOT / "bin" / filename).read_bytes(),
                             (ROOT / "device/ROMS/APPS/rom-shelf" / filename).read_bytes())
        self.assertIn("native-games.json", (ROOT / "package-device.sh").read_text())

    def test_all_platforms_and_no_result_limit(self):
        records = [record("Game %03d" % i, blob=bytes([i % 256]) * 2048 + str(i).encode(),
                          filename="game-%03d.gba" % i) for i in range(250)]
        for platform, exts in nc.FORMATS.items():
            if platform != "gba":
                records.append(record(platform, platform, "game." + sorted(exts)[0]))
        self.write(records)
        self.assertEqual(len(self.catalog.entries("gba")), 250)
        for platform in nc.PLATFORMS:
            if platform != "gba":
                self.assertEqual(len(self.catalog.entries(platform)), 1)
        self.assertEqual(self.catalog.entries("unknown"), [])

    def test_filter_dedup_and_search_only_verified(self):
        dead = record("Example", filename="dead.gba")
        self.bad_urls.add(dead["url"])
        live = record("Example", filename="live.gba")
        alternate = record("EXAMPLE", filename="alternate.gba", blob=b"B" * 2048)
        same_file = record("Different title", filename="mirror.gba")
        invalid = dict(record("Missing rights", blob=b"C"*2048), permission="")
        wrong = record("Wrong format", filename="not-a-rom.exe")
        self.write([dead, live, alternate, same_file, invalid, wrong])
        found = self.catalog.entries("gba", "example")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].meta["catalog_entry"]["url"], live["url"])
        self.assertEqual(len(self.catalog.entries("gba")), 1)
        self.assertNotIn(invalid["url"], self.calls)
        self.assertNotIn(wrong["url"], self.calls)

    def test_cache_expiry_positive_and_negative(self):
        good = record("Good", filename="good.gba")
        bad = record("Bad", filename="bad.gba", blob=b"B"*2048)
        self.bad_urls.add(bad["url"])
        self.write([good, bad])
        self.assertEqual(len(self.catalog.entries("gba")), 1)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(len(self.catalog.entries("gba")), 1)
        self.assertEqual(len(self.calls), 2)
        self.now += nc.NEGATIVE_TTL + 1
        self.bad_urls.clear()
        self.assertEqual(len(self.catalog.entries("gba")), 2)
        self.assertEqual(len(self.calls), 3)
        self.now += nc.POSITIVE_TTL + 1
        self.catalog.entries("gba")
        self.assertEqual(len(self.calls), 5)

    def test_cache_corrupt_and_manifest_change(self):
        e = record()
        self.write([e])
        self.catalog.entries("gba")
        cache = self.root / "cache/native-catalog-gba.json"
        cache.write_text("{bad")
        self.catalog.entries("gba")
        self.assertEqual(len(self.calls), 2)
        self.write([dict(e, digest="sha256:" + "0"*64)])
        self.catalog.entries("gba")
        self.assertEqual(len(self.calls), 3)

    def test_probe_rejects_error_html_and_size_mismatch(self):
        e = record()
        for data, headers, expected in [
            (b"\x00A"*1024, {"Content-Length": "2048"}, True),
            (b"A"*2048, {"Content-Length": "2047"}, False),
            (b"<html>"+b"A"*2042, {"Content-Length": "2048"}, False),
            (b"A"*2048, {"Content-Length": "2048", "Content-Type": "text/html"}, False),
            (b"A"*32, {"Content-Length": "2048"}, False),
        ]:
            with self.subTest(headers=headers, expected=expected):
                self.assertEqual(nc.probe(e, lambda *_a, **_kw: Response(data, headers=headers)), expected)
        self.assertTrue(nc.probe(e, lambda *_a, **_kw:
                                Response(b"\x00A"*256, status=206, headers={"Content-Range": "bytes 0-511/2048"})))
        self.assertFalse(nc.probe(e, lambda *_a, **_kw:
                                 Response(b"A"*512, status=206, headers={"Content-Range": "bytes 1-512/2048"})))
        self.assertFalse(nc.probe(e, lambda *_a, **_kw:
                                 Response(b"A"*2048, headers={"Content-Length":"2048"}, url="http://example.test")))

    def test_binary_plain_text_and_chunked_response(self):
        blob = b"\x00A" * 1024
        e = record(blob=blob)
        for headers in (
            {"Content-Type": "text/plain; charset=utf-8", "Content-Length": "2048"},
            {"Content-Type": "application/octet-stream", "Transfer-Encoding": "chunked"},
            {"Content-Type": "text/plain", "Transfer-Encoding": "chunked"},
        ):
            with self.subTest(headers=headers):
                self.assertTrue(nc.probe(e, lambda *_a, **_kw: Response(blob, headers=headers)))
        self.assertFalse(nc.probe(e, lambda *_a, **_kw:
                                 Response(b"Access denied " * 200, headers={"Content-Type": "text/plain"})))

    def test_shorter_range_and_unknown_total(self):
        e = record()
        blob = b"\x00A" * 128
        headers = {"Content-Range": "bytes 0-255/*", "Content-Length": "256"}
        self.assertTrue(nc.probe(e, lambda *_a, **_kw: Response(blob, status=206, headers=headers)))
        mismatch = {"Content-Range": "bytes 0-255/4096"}
        self.assertFalse(nc.probe(e, lambda *_a, **_kw: Response(blob, status=206, headers=mismatch)))

    def test_unsupported_range_retries_bounded_get(self):
        e = record()
        calls = []
        def opener(request, timeout):
            calls.append(request.get_header("Range"))
            if len(calls) == 1:
                raise urllib.error.HTTPError(request.full_url, 416, "Range unsupported", {}, None)
            return Response(b"\x00A" * 1024, headers={"Content-Length":"2048"})
        self.assertTrue(nc.probe(e, opener))
        self.assertEqual(calls, ["bytes=0-511", None])

    def test_fallback_cache_and_download_rechecks_other_url(self):
        e = dict(record(), alternate_urls=["https://mirror.example.test/game.gba"])
        self.bad_urls.add(e["url"])
        self.write([e])
        result = self.catalog.entries("gba")[0]
        self.assertEqual(result.meta["catalog_url"], e["alternate_urls"][0])
        self.assertEqual(self.calls, [e["url"], e["alternate_urls"][0]])
        self.catalog.entries("gba")
        self.assertEqual(len(self.calls), 2)
        self.bad_urls.clear()
        self.bad_urls.add(e["alternate_urls"][0])
        self.assertEqual(self.catalog.resolve(result), (e["url"], e["filename"]))
        self.assertEqual(self.calls[-2:], [e["alternate_urls"][0], e["url"]])

    def test_old_cache_is_invalidated(self):
        e = record()
        self.write([e])
        cache = self.root / "cache/native-catalog-gba.json"
        cache.parent.mkdir()
        cache.write_text(json.dumps({"version": 1, "checks": {
            nc.file_key(e): {"ok": False, "at": self.now}
        }}))
        self.assertEqual(len(self.catalog.entries("gba")), 1)
        self.assertEqual(self.calls, [e["url"]])
        self.assertEqual(json.loads(cache.read_text())["version"], nc.CACHE_VERSION)

    def test_invalid_alternate_url_rejected(self):
        self.assertFalse(nc.valid_entry(dict(record(), alternate_urls=["http://example.test/rom"])))
        self.assertFalse(nc.valid_entry(dict(record(), alternate_urls="https://example.test/rom")))

    def test_gba_manifest_has_pinned_official_alternatives(self):
        entries = json.loads((ROOT / "bin/native-games.json").read_text())["games"]
        gba = [e for e in entries if e["platform"] == "gba"]
        self.assertEqual(len(gba), 28)
        for e in gba:
            self.assertRegex(e["url"], r"^https://raw\.githubusercontent\.com/gbajam21/gbajam21\.github\.io/[0-9a-f]{40}/entries/")
            self.assertEqual(len(e["alternate_urls"]), 1)
            self.assertTrue(e["alternate_urls"][0].startswith("https://gbajam21.github.io/entries/"))

    def test_resolve_rechecks_live_link_and_exact_filename(self):
        e = record()
        self.write([e])
        result = self.catalog.entries("gba")[0]
        self.assertEqual(self.catalog.resolve(result), (e["url"], e["filename"]))
        self.bad_urls.add(e["url"])
        with self.assertRaises(RuntimeError):
            self.catalog.resolve(result)

    def test_checksum_rejects_corrupted_file(self):
        e = record()
        self.write([e])
        result = self.catalog.entries("gba")[0]
        f = self.root / "file.gba"
        f.write_bytes(b"A"*2048)
        self.catalog.verify(result, f)
        f.write_bytes(b"B"*2048)
        with self.assertRaisesRegex(RuntimeError, "checksum"):
            self.catalog.verify(result, f)
        f.write_bytes(b"A")
        with self.assertRaisesRegex(RuntimeError, "size"):
            self.catalog.verify(result, f)

    def test_git_blob_checksum(self):
        blob = b"B"*2048
        e = dict(record(blob=blob), digest="git-sha1:" + hashlib.sha1(b"blob 2048\0"+blob).hexdigest())
        self.write([e])
        result = self.catalog.entries("gba")[0]
        path = self.root / "test.gba"
        path.write_bytes(blob)
        self.catalog.verify(result, path)

    def test_download_reuses_folder_and_zip_extraction(self):
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as z:
            z.writestr("game.gba", b"A" * 2048)
            z.writestr("README.txt", "Example")
        blob = archive.getvalue()
        e = record(filename="game.zip", blob=blob)
        self.write([e])
        result = self.catalog.entries("gba")[0]
        outdir = self.root / "Roms"
        (outdir / "gba").mkdir(parents=True)
        def stream(_url, _ref, _cb, dest):
            Path(dest).write_bytes(blob)
        with patch.dict(rom.SOURCES, {nc.SOURCE: self.catalog}), patch.object(rom, "stream", stream):
            path = Path(rom.download(result, str(outdir)))
        self.assertEqual(path, outdir / "gba/game.gba")
        self.assertEqual(path.read_bytes(), b"A"*2048)
        self.assertFalse((outdir / "gba/game.zip").exists())

    def test_bad_download_removed_before_extraction(self):
        self.write([record()])
        result = self.catalog.entries("gba")[0]
        outdir = self.root / "Roms"
        def stream(_url, _ref, _cb, dest):
            Path(dest).write_bytes(b"B"*2048)
        with patch.dict(rom.SOURCES, {nc.SOURCE: self.catalog}), patch.object(rom, "stream", stream):
            with self.assertRaisesRegex(RuntimeError, "checksum"):
                rom.download(result, str(outdir))
        self.assertEqual(list((outdir / "GBA").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
