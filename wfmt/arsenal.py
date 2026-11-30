"""Crafted gear from the inventory: warframes, weapons, archwings, companions, necramechs."""
from __future__ import annotations

import math

from .models import GearItem

# inventory list -> category shown in the app
GEAR_LISTS = {
    "Suits": "warframe",
    "LongGuns": "primary",
    "Pistols": "secondary",
    "Melee": "melee",
    "SpaceSuits": "archwing",
    "SpaceGuns": "archgun",
    "SpaceMelee": "archmelee",
    "MechSuits": "necramech",
    "Sentinels": "companion",
    "KubrowPets": "companion",
    "SentinelWeapons": "companion_weapon",
}
# DE export productCategory -> category
DE_CATEGORIES = {**GEAR_LISTS, "SpecialItems": "special"}
# XP per rank^2: frames, archwings, companions and mechs need twice as much as weapons
FRAME_LIKE = {"warframe", "archwing", "necramech", "companion"}
MAX_RANK = 40  # Kuva/Tenet/Coda weapons and necramechs go past 30


def gear_rank(category: str, xp: int) -> int:
    k = 1000 if category in FRAME_LIKE else 500
    return min(MAX_RANK, int(math.isqrt(max(0, int(xp or 0)) // k)))


def parse_gear(data: dict) -> list[GearItem]:
    by_ref: dict[str, GearItem] = {}
    for key, category in GEAR_LISTS.items():
        for e in data.get(key) or []:
            ref = e.get("ItemType")
            if not ref:
                continue
            xp = int(e.get("XP") or 0)
            forma = int(e.get("Polarized") or 0)
            cur = by_ref.get(ref)
            if cur is None:
                by_ref[ref] = GearItem(ref, category, gear_rank(category, xp), forma, 1, xp)
            else:
                cur.count += 1
                if xp > cur.xp:
                    cur.xp, cur.rank = xp, gear_rank(category, xp)
                cur.forma = max(cur.forma, forma)
    return list(by_ref.values())


def parse_flavour(data: dict) -> list[str]:
    """Owned ephemeras (other flavour items such as UI backgrounds are ignored)."""
    out = []
    for e in data.get("FlavourItems") or []:
        ref = e.get("ItemType") or ""
        if "Ephemera" in ref and ref not in out:
            out.append(ref)
    return out
