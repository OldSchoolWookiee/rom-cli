"""Reviewed native game catalog; no generic ROM search or third-party scraping."""
import hashlib
import json
import os
import re
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

SOURCE = "legal-catalog"
POSITIVE_TTL = 6 * 3600
NEGATIVE_TTL = 15 * 60
VERSION = 1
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
    ext = e["filename"].rsplit(".", 1)[-1].lower()
    return (e["platform"] in FORMATS and ext in FORMATS[e["platform"]]
            and e["filename"] not in (".", "..") and "/" not in e["filename"]
            and "\\" not in e["filename"] and https_url(e["url"]) and https_url(e["evidence"])
            and type(e.get("size")) is int and e["size"] >= 1024
            and bool(re.fullmatch(r"(sha256:[0-9a-f]{64}|git-sha1:[0-9a-f]{40})", e["digest"])))


def file_key(e):
    # A source change (including size or digest) invalidates any cached probe.
    return hashlib.sha256(json.dumps(e, sort_keys=True).encode()).hexdigest()


def probe(e, opener=urllib.request.urlopen):
    """Check actual binary response with a bounded range request (not a HEAD alone)."""
    request = urllib.request.Request(e["url"], headers={
        "User-Agent": "ROM-Shelf/1.0", "Range": "bytes=0-511",
        "Accept-Encoding": "identity", "Accept": "application/octet-stream,*/*",
    })
    try:
        with opener(request, timeout=10) as response:
            if not https_url(response.geturl()):
                return False
            content_type = response.headers.get("Content-Type", "").lower()
            if "text/" in content_type or "json" in content_type or "html" in content_type:
                return False
            if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                return False
            if response.status == 206:
                match = re.fullmatch(r"bytes 0-(\d+)/(\d+)", response.headers.get("Content-Range", ""))
                if not match or int(match[2]) != e["size"] or int(match[1]) != 511:
                    return False
            elif response.status == 200:
                if int(response.headers.get("Content-Length", "0")) != e["size"]:
                    return False
            else:
                return False
            head = response.read(512)
            if len(head) != 512 or head.lstrip().lower().startswith((b"<html", b"<!doctype", b"<?xml")):
                return False
            ext = e["filename"].rsplit(".", 1)[-1].lower()
            if ext == "zip":
                return head.startswith(b"PK\x03\x04")
            if ext == "nes":
                return head.startswith(b"NES\x1a") or head.startswith(b"UNIF")
            if ext in ("z64", "n64", "v64"):
                return head[:4] in (b"\x80\x37\x12\x40", b"\x40\x12\x37\x80", b"\x37\x80\x40\x12")
            return True
    except (OSError, ValueError, urllib.error.URLError):
        return False


def _read_cache(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("version") == VERSION and isinstance(data.get("checks"), dict):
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
            json.dump({"version": VERSION, "checks": checks}, f)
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
                if 0 <= age < (POSITIVE_TTL if old["ok"] else NEGATIVE_TTL):
                    return key, old
            return key, {"ok": bool(self.check(e)), "at": self.clock()}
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
                    "kind": "Homebrew", "catalog_entry": e,
                }))
        return sorted(found, key=lambda x: normalize(x.title))

    def resolve(self, result):
        e = result.meta.get("catalog_entry")
        if not valid_entry(e) or not self.check(e):
            raise RuntimeError("The reviewed download is currently unavailable")
        return e["url"], e["filename"]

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
