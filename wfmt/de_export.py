"""Names and icons of all warframes and weapons from Digital Extremes' official public export.

The market only knows tradeable items, but the account has many that are not (Excalibur, Kuva weapons,
archwings...). DE publishes the full item list: an LZMA-compressed index on origin.warframe.com that
points to JSON manifests on content.warframe.com. Only the fields the app needs are kept on disk.
"""
from __future__ import annotations

import json
import logging
import lzma
import re
import struct
import time
from pathlib import Path
from typing import Callable

from .arsenal import DE_CATEGORIES
from .http import HttpClient

log = logging.getLogger(__name__)

INDEX_URL = "https://origin.warframe.com/PublicExport/index_ru.txt.lzma"
CONTENT_BASE = "https://content.warframe.com/PublicExport"
CACHE_FILE = "de_export.json"
CACHE_VERSION = 1
CHECK_EVERY_S = 24 * 3600
HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "*/*"}
ITEM_EXPORTS = {
    "ExportWarframes_ru.json": "ExportWarframes",
    "ExportWeapons_ru.json": "ExportWeapons",
    "ExportSentinels_ru.json": "ExportSentinels",
}
_TAG = re.compile(r"^<[^>]+>\s*")


def decode_lzma(blob: bytes) -> bytes:
    """DE writes 'LZMA alone' files with the real size in the header and no end marker,
    which Python's FORMAT_ALONE rejects; decode the raw stream instead."""
    props = blob[0]
    dict_size = struct.unpack("<I", blob[1:5])[0]
    size = struct.unpack("<Q", blob[5:13])[0]
    lc, rest = props % 9, props // 9
    filt = {"id": lzma.FILTER_LZMA1, "dict_size": dict_size, "lc": lc, "lp": rest % 5, "pb": rest // 5}
    dec = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=[filt])
    if size == 0xFFFFFFFFFFFFFFFF:
        return dec.decompress(blob[13:])
    return dec.decompress(blob[13:], max_length=size)


def parse_index(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if "!" in line:
            out[line.split("!", 1)[0]] = line
    return out


def _json(raw: bytes) -> dict:
    # DE's files contain raw control characters inside strings
    return json.loads(raw.decode("utf-8", errors="replace"), strict=False)


class DeExport:
    def __init__(self, http: HttpClient, cache_dir: Path, *, clock: Callable[[], float] = time.time):
        self.http = http
        self.cache_path = Path(cache_dir) / CACHE_FILE
        self.clock = clock
        self.items: dict[str, dict] = {}
        self.icons: dict[str, str] = {}
        self.index: dict[str, str] = {}
        self.checked_at = 0.0
        self._read_cache()

    def _read_cache(self) -> None:
        try:
            raw = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if raw.get("version") != CACHE_VERSION:
            return
        self.items, self.icons = raw.get("items", {}), raw.get("icons", {})
        self.index, self.checked_at = raw.get("index", {}), raw.get("checked_at", 0.0)

    def _write_cache(self) -> None:
        tmp = self.cache_path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"version": CACHE_VERSION, "items": self.items, "icons": self.icons,
                                   "index": self.index, "checked_at": self.checked_at}, ensure_ascii=False),
                       encoding="utf-8")
        tmp.replace(self.cache_path)

    async def _get(self, url: str) -> bytes:
        resp = await self.http.request("GET", url, headers=HEADERS)
        return resp.content

    async def load(self, force: bool = False) -> None:
        if self.items and not force and self.clock() - self.checked_at < CHECK_EVERY_S:
            return
        try:
            index = parse_index(decode_lzma(await self._get(INDEX_URL)).decode("utf-8", errors="replace"))
            wanted = list(ITEM_EXPORTS) + ["ExportManifest.json"]
            if self.items and all(index.get(k) == self.index.get(k) for k in wanted):
                self.checked_at = self.clock()
                self._write_cache()
                return
            items: dict[str, dict] = {}
            for fname, key in ITEM_EXPORTS.items():
                if fname not in index:
                    continue
                for e in _json(await self._get(f"{CONTENT_BASE}/Manifest/{index[fname]}")).get(key, []):
                    cat = DE_CATEGORIES.get(e.get("productCategory", ""))
                    if not cat or not e.get("uniqueName"):
                        continue
                    items[e["uniqueName"]] = {"name": _TAG.sub("", e.get("name", "")).strip(), "category": cat,
                                              "mr": e.get("masteryReq")}
            icons = {}
            if "ExportManifest.json" in index:
                for e in _json(await self._get(f"{CONTENT_BASE}/Manifest/{index['ExportManifest.json']}")).get("Manifest", []):
                    u, tex = e.get("uniqueName"), e.get("textureLocation")
                    if u and tex and (u in items or "Ephemera" in u):
                        icons[u] = CONTENT_BASE + tex
            for u, item in items.items():
                item["icon"] = icons.get(u)
            self.items = items
            self.icons = {u: t for u, t in icons.items() if u not in items}
            self.index = {k: index[k] for k in wanted if k in index}
            self.checked_at = self.clock()
            self._write_cache()
        except Exception as e:
            log.warning("DE item export unavailable: %s", type(e).__name__)

    def get(self, game_ref: str) -> dict | None:
        return self.items.get(game_ref)

    def icon(self, game_ref: str) -> str | None:
        item = self.items.get(game_ref)
        return item.get("icon") if item else self.icons.get(game_ref)
