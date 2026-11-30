import json
import lzma
import struct
from datetime import datetime, timezone

import httpx
import pytest
import respx

from wfmt.arsenal import GearItem, gear_rank, parse_flavour, parse_gear
from wfmt.db import Db
from wfmt.de_export import CONTENT_BASE, INDEX_URL, DeExport, decode_lzma, parse_index
from wfmt.http import HttpClient

INV = {
    "Suits": [
        {"ItemType": "/Lotus/Powersuits/Odalisk/ProteaPrime", "XP": 900000, "Polarized": 3},
        {"ItemType": "/Lotus/Powersuits/Excalibur/Excalibur", "XP": 4000},
    ],
    "LongGuns": [
        {"ItemType": "/Lotus/Weapons/Tenno/LongGuns/PrimeSoma/PrimeSomaRifle", "XP": 450000},
        {"ItemType": "/Lotus/Weapons/Tenno/LongGuns/PrimeSoma/PrimeSomaRifle", "XP": 0},
    ],
    "Melee": [{"ItemType": "/Lotus/Weapons/Grineer/KuvaLich/Melee/KuvaGhoulsaw", "XP": 800000, "Polarized": 1}],
    "SpaceSuits": [{"ItemType": "/Lotus/Powersuits/Archwing/StandardJetPack/StandardJetPack", "XP": 1000}],
    "MiscItems": [{"ItemType": "/Lotus/Types/Items/MiscItems/Forma", "ItemCount": 3}],
    "FlavourItems": [
        {"ItemType": "/Lotus/Upgrades/Skins/Effects/Kuva/KuvaLightningEphemera"},
        {"ItemType": "/Lotus/Interface/Graphics/CustomUI/Backgrounds/BaruukBackground"},
    ],
}


def test_gear_rank_weapons_and_frames():
    assert gear_rank("warframe", 900000) == 30
    assert gear_rank("warframe", 4000) == 2
    assert gear_rank("primary", 450000) == 30
    assert gear_rank("melee", 800000) == 40  # Kuva weapons level to 40
    assert gear_rank("primary", 0) == 0
    assert gear_rank("archwing", 1000) == 1


def test_parse_gear_groups_duplicates_and_keeps_best():
    gear = {g.game_ref: g for g in parse_gear(INV)}
    p = gear["/Lotus/Powersuits/Odalisk/ProteaPrime"]
    assert (p.category, p.rank, p.forma, p.count) == ("warframe", 30, 3, 1)
    soma = gear["/Lotus/Weapons/Tenno/LongGuns/PrimeSoma/PrimeSomaRifle"]
    assert (soma.category, soma.rank, soma.count) == ("primary", 30, 2)
    assert gear["/Lotus/Weapons/Grineer/KuvaLich/Melee/KuvaGhoulsaw"].rank == 40
    assert gear["/Lotus/Powersuits/Archwing/StandardJetPack/StandardJetPack"].category == "archwing"
    assert "/Lotus/Types/Items/MiscItems/Forma" not in gear


def test_parse_flavour_keeps_only_ephemeras():
    assert parse_flavour(INV) == ["/Lotus/Upgrades/Skins/Effects/Kuva/KuvaLightningEphemera"]


def test_db_gear_roundtrip(tmp_path):
    db = Db(tmp_path / "t.db")
    assert db.gear_load() == ([], [], None)
    at = datetime(2026, 11, 30, tzinfo=timezone.utc)
    db.gear_save(parse_gear(INV), parse_flavour(INV), at)
    gear, flavour, when = db.gear_load()
    assert when == at and len(gear) == 5 and isinstance(gear[0], GearItem)
    assert flavour == ["/Lotus/Upgrades/Skins/Effects/Kuva/KuvaLightningEphemera"]
    assert "/Lotus/Powersuits/Odalisk/ProteaPrime" in db.gear_refs()


# --- DE public export ---

def de_lzma(text: str) -> bytes:
    """Encode like DE: LZMA 'alone' header with the real uncompressed size and no end marker."""
    raw = text.encode()
    filt = {"id": lzma.FILTER_LZMA1, "dict_size": 1 << 16, "lc": 3, "lp": 0, "pb": 2}
    body = lzma.compress(raw, format=lzma.FORMAT_RAW, filters=[filt])
    return bytes([0x5D]) + struct.pack("<I", 1 << 16) + struct.pack("<Q", len(raw)) + body


def test_decode_lzma_de_format_and_standard_alone():
    assert decode_lzma(de_lzma("hello\nworld")) == b"hello\nworld"
    assert decode_lzma(lzma.compress(b"abc", format=lzma.FORMAT_ALONE)) == b"abc"


def test_parse_index():
    idx = "ExportWarframes_ru.json!00_AAA\nExportManifest.json!00_BBB\n"
    assert parse_index(idx) == {"ExportWarframes_ru.json": "ExportWarframes_ru.json!00_AAA",
                                "ExportManifest.json": "ExportManifest.json!00_BBB"}


INDEX = ("ExportWarframes_ru.json!00_w1\nExportWeapons_ru.json!00_g1\nExportSentinels_ru.json!00_s1\n"
         "ExportFlavour_ru.json!00_f1\nExportManifest.json!00_m1\n")
WARFRAMES = {"ExportWarframes": [
    {"uniqueName": "/Lotus/Powersuits/Odalisk/ProteaPrime", "name": "Протея Прайм", "productCategory": "Suits", "masteryReq": 0},
    {"uniqueName": "/Lotus/Powersuits/Archwing/StandardJetPack/StandardJetPack", "name": "<ARCHWING> Одонат", "productCategory": "SpaceSuits"},
], "ExportAbilities": []}
WEAPONS = {"ExportWeapons": [
    {"uniqueName": "/Lotus/Weapons/Tenno/LongGuns/PrimeSoma/PrimeSomaRifle", "name": "Сома Прайм", "productCategory": "LongGuns", "masteryReq": 6},
], "ExportRailjackWeapons": []}
SENTINELS = {"ExportSentinels": []}
FLAVOUR = {"ExportFlavour": [{"uniqueName": "/Lotus/Upgrades/Skins/Effects/Kuva/KuvaLightningEphemera", "name": "Эфемера: Заряд"}]}
MANIFEST = {"Manifest": [
    {"uniqueName": "/Lotus/Powersuits/Odalisk/ProteaPrime", "textureLocation": "/Lotus/Interface/Icons/Primes/ProteaPrime.png!00_x"},
    {"uniqueName": "/Lotus/Upgrades/Skins/Effects/Kuva/KuvaLightningEphemera", "textureLocation": "/Lotus/Icons/Eph.png!00_y"},
    {"uniqueName": "/Lotus/Unrelated/Cosmetic", "textureLocation": "/Lotus/Icons/Other.png!00_z"},
]}


def mock_de():
    respx.get(INDEX_URL).mock(return_value=httpx.Response(200, content=de_lzma(INDEX)))
    for name, body in (("ExportWarframes_ru.json!00_w1", WARFRAMES), ("ExportWeapons_ru.json!00_g1", WEAPONS),
                       ("ExportSentinels_ru.json!00_s1", SENTINELS),
                       ("ExportManifest.json!00_m1", MANIFEST)):
        respx.get(f"{CONTENT_BASE}/Manifest/{name}").mock(
            return_value=httpx.Response(200, content=json.dumps(body, ensure_ascii=False).encode()))


async def _noop():
    return None


@pytest.fixture
def http():
    return HttpClient(sleep=lambda s: _noop(), clock=lambda: 0.0)


@respx.mock
async def test_de_export_names_icons_and_cache(http, tmp_path):
    mock_de()
    de = DeExport(http, tmp_path, clock=lambda: 1000.0)
    await de.load()
    p = de.get("/Lotus/Powersuits/Odalisk/ProteaPrime")
    assert (p["name"], p["category"]) == ("Протея Прайм", "warframe")
    assert p["icon"] == f"{CONTENT_BASE}/Lotus/Interface/Icons/Primes/ProteaPrime.png!00_x"
    assert de.get("/Lotus/Powersuits/Archwing/StandardJetPack/StandardJetPack")["name"] == "Одонат"
    assert de.get("/Lotus/Weapons/Tenno/LongGuns/PrimeSoma/PrimeSomaRifle")["mr"] == 6
    assert de.icon("/Lotus/Upgrades/Skins/Effects/Kuva/KuvaLightningEphemera") == f"{CONTENT_BASE}/Lotus/Icons/Eph.png!00_y"
    assert de.icon("/Lotus/Unrelated/Cosmetic") is None  # only icons we need are kept
    calls = respx.calls.call_count
    again = DeExport(http, tmp_path, clock=lambda: 2000.0)
    await again.load()
    assert respx.calls.call_count == calls and again.get("/Lotus/Powersuits/Odalisk/ProteaPrime")["name"] == "Протея Прайм"


@respx.mock
async def test_de_export_unchanged_index_skips_manifests(http, tmp_path):
    mock_de()
    await DeExport(http, tmp_path, clock=lambda: 0.0).load()
    calls = respx.calls.call_count
    later = DeExport(http, tmp_path, clock=lambda: 10 * 24 * 3600.0)
    await later.load()
    assert respx.calls.call_count == calls + 1  # only the index was checked


@respx.mock
async def test_de_export_failure_keeps_old_cache(http, tmp_path):
    mock_de()
    await DeExport(http, tmp_path, clock=lambda: 0.0).load()
    respx.get(INDEX_URL).mock(return_value=httpx.Response(503))
    later = DeExport(http, tmp_path, clock=lambda: 10 * 24 * 3600.0)
    await later.load()
    assert later.get("/Lotus/Powersuits/Odalisk/ProteaPrime")["name"] == "Протея Прайм"
