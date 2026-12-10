"""Take verb executors: zone item pickups, strong-arm robbery, and pickpocketing.

Key functions
-------------
_content_tokens(text: str) -> list : Extract named item tokens from a raw player take phrase.
_stem_hits_name(tokens: list, name: str) -> bool : Check Russian stem-prefix match against an item name.
verb_take_zone_item(intent, sc, people, crof, loc, manner, out) -> dict | None : Pick up a zone item.
verb_take_from_npc(npc, people, crof, loc, manner, out) -> dict : Rob or pickpocket a present NPC.
"""

from __future__ import annotations

import random
import re

from aidnd.server.play.engine.core import _PC_CAP, _S, PB, PLAYER

from . import _ff

_TAKE_STOP = {
    "беру", "бери", "взять", "поднимаю", "подбираю", "хватаю", "предмет", "вещь", "штука",
    "полезное", "ценное", "какой", "нибудь", "стола", "стол", "пола", "пол", "стойки", "земли",
    "два", "три", "мой", "моя", "моё", "сам", "сво", "всё", "все", "что", "как", "где", "тут",
    "там", "вон", "эту", "это", "тот",
}


def _content_tokens(text: str) -> list:
    """Lowercased ≥3-char tokens from a raw player phrase with generic take/location words
    (and their declensions) dropped by stem-prefix match against _TAKE_STOP — what's left is
    what the player actually NAMED, if anything. The floor is 3 (not 4) so short Russian item
    nouns («нож», «меч», «лук», «щит», «эль») register as named tokens too."""
    toks = re.findall(r"[а-яёa-z0-9]+", (text or "").lower())
    return [w for w in toks if len(w) >= 3 and not any(w.startswith(s[:3]) for s in _TAKE_STOP)]


def _stem_hits_name(tokens: list, name: str) -> bool:
    """A named token from the player's phrase stem-matches some word of the resolved item's
    name — declensions pass («кружку»↔«кружка»), unrelated names don't («перстень»↔«тряпка»).
    Match rule: common prefix length ≥ min(4, len(token))."""
    name_toks = re.findall(r"[а-яёa-z0-9]+", (name or "").lower())
    for t in tokens:
        if len(t) < 3:
            continue
        need = min(4, len(t))
        for n in name_toks:
            if len(n) >= need and t[:need] == n[:need]:
                return True
    return False


def verb_take_zone_item(
    intent: dict, sc: dict, people: dict, crof: dict, loc, manner: str, out: dict
) -> dict | None:
    """Pick up a real item lying in the player's current zone; returns None if not present there."""
    ff = _ff()
    iid = str(intent["item"])
    lv = _S.get("live") or {}
    pl = (lv.get("zone_names") or {}).get(_S.get("zone")) or lv.get("ent", "у входа")
    if iid in (lv.get("zone_fixed", {}).get(pl) or {}).values():
        out["narr"].append("Не унести — вещь прибита к месту или слишком громоздка.")
        out["fail"] = True
        return out
    imap = lv.get("zone_items", {}).get(pl) or {}
    if iid not in imap.values():
        return None
    it = ff._store().get_item(iid) or {}
    nm = it.get("name", "вещь")
    raw_text = str(intent.get("_text") or "")
    named = _content_tokens(raw_text)
    if named and not _stem_hits_name(named, nm):
        return ff._attempt({**intent, "item": None, "npc": None, "_text": raw_text}, sc)
    wrk = next((wp for wp in (lv.get("workers") or {}) if wp in people), None)
    caught = False
    if wrk and manner == "stealthily":
        n = int(ff._store().flag_get(ff._wid(), f"zsteal|{loc}") or 0) + 1
        ff._store().flag_set(ff._wid(), f"zsteal|{loc}", str(n))
        roll = random.Random(f"zsteal|{loc}|{n}").randint(1, 20)
        caught = roll + _PC_CAP.mod("dex") < PB["steal_dc_base"]
    ff._store().inv_move(ff._wid(), iid, "pc")
    imap.pop(nm, None)
    if lv.get("world"):
        for gitems in lv["world"].ground.values():
            if nm in gitems:
                gitems.remove(nm)
    ff._gt_add(PB["act_min"])
    if wrk and (manner != "stealthily" or caught):
        wn = ff._witness_crime(
            people, crof, loc, wrk,
            f"взял «{nm}» — добро заведения!",
            weight=PB["crime_pickpocket"],
        )
        out["narr"].append(
            f"Ты берёшь «{nm}». {people[wrk].name} это видит — добро-то заведения. Свидетелей: {wn}."
        )
    else:
        out["narr"].append(f"«{nm}» тихо перекочёвывает в твою сумку.")
    ff._pc_remember(f"взял со стола «{nm}»", 0.3)
    out["refresh"] = True
    return out


def _rob_npc(npc: str, people: dict, crof: dict, loc, out: dict) -> dict:
    """Take coins from an NPC by force (STR roll vs bravery DC)."""
    ff = _ff()
    p = people[npc]
    n = int(ff._store().flag_get(ff._wid(), f"rob|{npc}") or 0) + 1
    ff._store().flag_set(ff._wid(), f"rob|{npc}", str(n))
    roll = random.Random(f"rob|{npc}|{n}").randint(1, 20)
    brav = p.state.config.traits.get("bravery", 0.5)
    ff._gt_add(PB["act_min"])
    if roll + _PC_CAP.mod("str") >= PB["rob_dc_base"] + round(brav * PB["rob_dc_brav"]):
        cur_purse = ff._store().purse_get(ff._wid(), npc)
        take = max(1, cur_purse * PB["rob_cut_num"] // PB["rob_cut_den"]) if cur_purse > 0 else 0
        if take > 0:
            ff._store().purse_add(ff._wid(), npc, -take)
            ff._store().purse_add(ff._wid(), "pc", take)
        p.state.rel(PLAYER)["fear"] = max(p.state.rel(PLAYER)["fear"], 0.8)
        w = ff._witness_crime(
            people, crof, loc, npc, "силой отнял у меня кошель", weight=PB["crime_rob"]
        )
        out["narr"].append(
            f"Ты вытрясаешь из {p.name} {take} зм. Свидетелей: {w}. Город такое помнит."
            if take > 0
            else f"Ты обыскиваешь {p.name}, но кошель пуст. Свидетелей: {w}. Город такое помнит."
        )
    else:
        w = ff._witness_crime(
            people, crof, loc, npc, "пытался отнять моё силой", weight=PB["crime_pickpocket"]
        )
        out["narr"].append(f"{p.name} вырывается и поднимает крик! Свидетелей: {w}.")
        out["fail"] = True
    out["refresh"] = True
    return out


def _pickpocket_npc(npc: str, people: dict, crof: dict, loc, out: dict) -> dict:
    """Stealthily lift coins or a non-key item from an NPC (DEX roll vs attention DC)."""
    ff = _ff()
    p = people[npc]
    n = int(ff._store().flag_get(ff._wid(), f"steal|{npc}") or 0) + 1
    ff._store().flag_set(ff._wid(), f"steal|{npc}", str(n))
    lv = _S.get("live") or {}
    body = lv.get("world").bodies.get(npc) if lv.get("world") else None
    att = body.attention if body else 0.65
    roll = random.Random(f"steal|{npc}|{n}").randint(1, 20)
    ff._gt_add(PB["act_min"])
    if roll + _PC_CAP.mod("dex") < PB["steal_dc_base"] + round(att * PB["steal_dc_att"]):
        w = ff._witness_crime(
            people, crof, loc, npc, "лез мне в карман", weight=PB["crime_pickpocket"]
        )
        rel = p.state.relationships.get(PLAYER, {})
        out["narr"].append(f"Тебя ловят за руку! Свидетелей: {w}.")
        out["fail"] = True
        out["line"] = {
            "who": p.name,
            "npc": npc,
            "text": ff._voice(
                p, rel, "reply", "(Ты поймал этого человека за руку в своём кармане!)"
            ),
        }
    else:
        rows = [
            (r["item_id"], ff._store().get_item(r["item_id"]))
            for r in ff._store().inventory(ff._wid(), npc)
        ]
        rows = [(i, it) for i, it in rows if it and it["kind"] != "key"]
        coins_np = ff._store().purse_get(ff._wid(), npc)
        if coins_np > 0 and (not rows or roll % 2 == 0):
            take = max(1, coins_np // PB["purse_cut"])
            ff._store().purse_add(ff._wid(), npc, -take)
            ff._store().purse_add(ff._wid(), "pc", take)
            ff._pc_remember(f"вытащил у {p.name} {take} зм", 0.6, about=[npc])
            out["narr"].append(f"Пальцы делают своё: +{take} зм тихо перетекают к тебе.")
        elif rows:
            iid, it = max(rows, key=lambda x: x[1]["worth"])
            ff._store().inv_move(ff._wid(), iid, "pc")
            ff._pc_remember(f"вытащил у {p.name} «{it['name']}»", 0.6, about=[npc])
            out["narr"].append(f"Ты незаметно вытягиваешь «{it['name']}».")
        else:
            out["narr"].append("В карманах пусто.")
    out["refresh"] = True
    return out


def verb_take_from_npc(
    npc: str, people: dict, crof: dict, loc, manner: str, out: dict
) -> dict:
    """Materialize an NPC's pockets and resolve robbery or pickpocketing."""
    _ff()._materialize_npc(npc, "pockets")
    if manner == "forcefully":
        return _rob_npc(npc, people, crof, loc, out)
    return _pickpocket_npc(npc, people, crof, loc, out)
