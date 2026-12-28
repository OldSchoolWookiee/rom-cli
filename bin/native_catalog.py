"""Reviewed native game catalog; no generic ROM search or third-party scraping."""
import hashlib
import http.client
import json
import os
import re
import tempfile
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

SOURCE = "legal-catalog"
POSITIVE_TTL = 6 * 3600
NEGATIVE_TTL = 2 * 60
VERSION = 1
CACHE_VERSION = 2
PROBE_BYTES = 512
PLATFORMS = ("gb", "gba", "gbc", "nes", "snes", "n64", "ps1",
             "genesis", "mastersystem", "arcade")
FORMATS = {
    "gb": {"gb", "zip"}, "gba": {"gba", "zip"}, "gbc": {"gbc", "zip"},
    "nes": {"nes", "zip"}, "snes": {"sfc", "smc", "zip"},
    "n64": {"z64", "n64", "v64", "zip"},
    "ps1": {"chd", "iso", "pbp", "zip"},
    "genesis": {"bin", "md", "gen", "smd", "zip"},
    "mastersystem": {"sms", "zip"}, "arcade": {"zip"},
}


def https_url(value):
    try:
        p = urllib.parse.urlsplit(value)
        return p.scheme == "https" and bool(p.hostname) and not p.username and not p.password
    except (ValueError, TypeError, AttributeError):
        return False


def normalize(title):
    return " ".join(re.sub(r"[^\w]+", " ", unicodedata.normalize("NFKC", title).casefold()).split())


def valid_entry(e):
    if not isinstance(e, dict):
        return False
    for field in ("title", "author", "platform", "filename", "url", "permission", "evidence", "digest"):
        if not isinstance(e.get(field), str) or not e[field].strip():
            return False
    alternatives = e.get("alternate_urls", [])
    if not isinstance(alternatives, list) or not all(https_url(url) for url in alternatives):
        return False
    ext = e["filename"].rsplit(".", 1)[-1].lower()
    return (e["platform"] in FORMATS and ext in FORMATS[e["platform"]]
            and e["filename"] not in (".", "..") and "/" not in e["filename"]
            and "\\" not in e["filename"] and https_url(e["url"]) and https_url(e["evidence"])
            and type(e.get("size")) is int and e["size"] >= 1024
            and bool(re.fullmatch(r"(sha256:[0-9a-f]{64}|git-sha1:[0-9a-f]{40})", e["digest"])))


def file_key(e):
    # A source change (including size or digest) invalidates any cached probe.
    return hashlib.sha256(json.dumps(e, sort_keys=True).encode()).hexdigest()


def _diagnostic(message):
    print("[native-catalog] " + message, file=sys.stderr, flush=True)


def _urls(e, preferred=None):
    urls = list(dict.fromkeys([e["url"]] + e.get("alternate_urls", [])))
    if preferred in urls:
        urls.remove(preferred)
        urls.insert(0, preferred)
    return urls


def _binary_prefix(head):
    # Raw-file hosts sometimes label binary downloads text/plain. Require
    # actual binary bytes if the MIME type or total length is inconclusive.
    try:
        head.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return any(b < 32 and b not in (9, 10, 13) for b in head)


def probe(e, opener=urllib.request.urlopen):
    """Inspect a bounded response, tolerating legitimate CDN header variations."""
    def fail(reason):
        host = urllib.parse.urlsplit(e["url"]).hostname
        _diagnostic(f'{e["platform"]}: {e["title"]} via {host}: {reason}')
        return False

    # A server that explicitly doesn't support Range may serve a normal GET.
    # Only read the initial bytes even if it sends the entire file.
    for ranged in (True, False):
        headers = {
            "User-Agent": "ROM-Shelf/1.1 (Anbernic catalog client)",
            "Accept-Encoding": "identity", "Accept": "application/octet-stream,*/*",
        }
        if ranged:
            headers["Range"] = f"bytes=0-{PROBE_BYTES - 1}"
        request = urllib.request.Request(e["url"], headers=headers)
        try:
            with opener(request, timeout=10) as response:
                if not https_url(response.geturl()):
                    return fail("non-HTTPS redirect")
                status = response.status
                if status in (400, 405, 416) and ranged:
                    continue
                mime = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                if "json" in mime or "html" in mime or "xml" in mime:
                    return fail(f"unexpected Content-Type {mime}")
                encoding = response.headers.get("Content-Encoding", "").strip().lower()
                if encoding not in ("", "identity"):
                    return fail(f"unexpected Content-Encoding {encoding}")

                wanted = PROBE_BYTES
                length_header = response.headers.get("Content-Length")
                if status == 206:
                    match = re.fullmatch(r"bytes\s+0-(\d+)/(\d+|\*)",
                                         response.headers.get("Content-Range", "").strip(), re.I)
                    if not match:
                        # Some CDNs don't provide a usable range header.
                        if ranged:
                            continue
                        return fail("missing or invalid Content-Range")
                    end, total = int(match[1]), match[2]
                    if end >= e["size"] or end + 1 < 192:
                        return fail("invalid range length")
                    if total != "*":
                        if int(total) != e["size"]:
                            return fail(f"range size {total} != {e['size']}")
                    wanted = min(end + 1, PROBE_BYTES)
                    if length_header is not None and int(length_header) != end + 1:
                        return fail("inconsistent range Content-Length")
                elif status == 200:
                    if length_header is not None:
                        if int(length_header) != e["size"]:
                            return fail(f"file size {length_header} != {e['size']}")
                else:
                    return fail(f"HTTP {status}")

                head = response.read(wanted)
                if len(head) != wanted:
                    return fail(f"short response ({len(head)}/{wanted} bytes)")
                stripped = head[3:].lstrip().lower() if head.startswith(b"\xef\xbb\xbf") else head.lstrip().lower()
                if stripped.startswith((b"<", b"{", b"[")) and not _binary_prefix(head):
                    return fail("text/HTML/JSON response instead of a ROM")
                if stripped.startswith((b"<html", b"<!doctype", b"<?xml")):
                    return fail("HTML/XML response instead of a ROM")

                ext = e["filename"].rsplit(".", 1)[-1].lower()
                signature_ok = False
                if ext == "zip":
                    signature_ok = head.startswith(b"PK\x03\x04")
                elif ext == "nes":
                    signature_ok = head.startswith((b"NES\x1a", b"UNIF"))
                elif ext in ("z64", "n64", "v64"):
                    signature_ok = head[:4] in (b"\x80\x37\x12\x40", b"\x40\x12\x37\x80", b"\x37\x80\x40\x12")
                if ext in ("zip", "nes", "z64", "n64", "v64") and not signature_ok:
                    return fail("unexpected file signature")
                if ext == "gba" and len(head) >= 192:
                    # GBA fixed header byte and complement checksum; useful
                    # evidence for text/plain or chunked binary responses.
                    signature_ok = head[0xb2] == 0x96 and (
                        (-sum(head[0xa0:0xbd]) - 0x19) & 0xff) == head[0xbd]
                if not (signature_ok or _binary_prefix(head)):
                    return fail("response lacks evidence of binary data")
                return True
        except urllib.error.HTTPError as error:
            error.close()
            if ranged and error.code in (400, 405, 416):
                continue
            return fail(f"HTTP {error.code}")
        except (OSError, ValueError, http.client.HTTPException) as error:
            return fail(f"{type(error).__name__}: {error}")
    return fail("could not obtain a binary response")


def _read_cache(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("version") == CACHE_VERSION and isinstance(data.get("checks"), dict):
            return data["checks"]
    except (OSError, ValueError, AttributeError):
        pass
    return {}


def _write_cache(path, checks):
    tmp = None
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                                         dir=os.path.dirname(path), delete=False) as f:
            tmp = f.name
            json.dump({"version": CACHE_VERSION, "checks": checks}, f)
        os.replace(tmp, path)
    except OSError:
        pass  # Read-only card/cache must not prevent use of the catalog.
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


class Catalog:
    def __init__(self, backend, manifest=None, cache_dir=None, check=probe, clock=time.time):
        self.backend = backend
        self.manifest = manifest or os.path.join(os.path.dirname(__file__), "native-games.json")
        self.cache_dir = cache_dir or backend.CACHE_DIR
        self.check = check
        self.clock = clock

    def _available_url(self, e, preferred=None):
        for url in _urls(e, preferred):
            if self.check(dict(e, url=url)):
                return url
        return None

    def entries(self, platform, query=""):
        if platform not in PLATFORMS:
            return []
        with open(self.manifest, encoding="utf-8") as f:
            payload = json.load(f)
        if payload.get("version") != VERSION or not isinstance(payload.get("games"), list):
            raise ValueError("Invalid native catalog version")
        words = normalize(query).split()
        candidates = [e for e in payload["games"] if valid_entry(e)
                      and e["platform"] == platform
                      and all(w in normalize(e["title"] + " " + e["author"]) for w in words)]
        # Separate cache per platform; no writes from pool workers.
        path = os.path.join(self.cache_dir, "native-catalog-" + platform + ".json")
        checks = _read_cache(path)
        now = self.clock()
        def checked(e):
            key = file_key(e)
            old = checks.get(key)
            if isinstance(old, dict) and type(old.get("ok")) is bool:
                age = now - old.get("at", -1) if isinstance(old.get("at"), (int, float)) else -1
                valid_cached_url = not old["ok"] or old.get("url") in _urls(e)
                if valid_cached_url and 0 <= age < (POSITIVE_TTL if old["ok"] else NEGATIVE_TTL):
                    return key, old
            url = self._available_url(e)
            return key, {"ok": bool(url), "url": url, "at": self.clock()}
        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(checked, candidates))
        checks.update(outcomes)
        _write_cache(path, checks)
        seen_titles, seen_content, found = set(), set(), []
        for e, (_, state) in zip(candidates, outcomes):
            if not state["ok"]:
                continue
            title_key = normalize(e["title"]), normalize(e["author"])
            if title_key in seen_titles or e["digest"] in seen_content:
                continue
            seen_titles.add(title_key)
            seen_content.add(e["digest"])
            found.append(self.backend.Result(
                SOURCE, e["title"], self.backend.PLATFORM_LABELS[platform], e["evidence"],
                self.backend.human(e["size"]), meta={
                    "pk": platform, "ext": e["filename"].rsplit(".", 1)[-1].lower(),
                    "kind": "Homebrew", "catalog_entry": e, "catalog_url": state["url"],
                }))
        _diagnostic(f"{platform}: {len(found)}/{len(candidates)} available (including cached checks)")
        return sorted(found, key=lambda x: normalize(x.title))

    def resolve(self, result):
        e = result.meta.get("catalog_entry")
        if not valid_entry(e):
            raise RuntimeError("Invalid reviewed catalog entry")
        url = self._available_url(e, result.meta.get("catalog_url"))
        if not url:
            raise RuntimeError("The reviewed download is currently unavailable")
        return url, e["filename"]

    def verify(self, result, path):
        """Check exact reviewed bytes before the existing extraction pipeline."""
        e = result.meta["catalog_entry"]
        if os.path.getsize(path) != e["size"]:
            raise RuntimeError("Catalog download size mismatch")
        scheme, expected = e["digest"].split(":", 1)
        digest = hashlib.sha256() if scheme == "sha256" else hashlib.sha1()
        if scheme == "git-sha1":
            digest.update(("blob %d\0" % e["size"]).encode("ascii"))
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != expected:
            raise RuntimeError("Catalog download checksum mismatch")
