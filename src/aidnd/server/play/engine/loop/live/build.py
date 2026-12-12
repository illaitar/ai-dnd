"""Ring-A live scene builder: constructs the per-location mind World, zones, Bodies,
personas, pre-acquaintance ties, lazy entrant decay, and churn queue.

Key functions
-------------
_live_build(city, people, crof, cr2b, loc) -> None : Assemble `_S["live"]` for the current node.
"""

from __future__ import annotations

import logging

from aidnd import society
from aidnd.mind import Body
from aidnd.mind import Item as MItem
from aidnd.mind import World as MWorld
from aidnd.server.play.engine.core import (
    _S,
    PB,
    PLAYER,
    _binfo,
    _city_name,
    _gt,
    _here_settled,
    _mt,
    _pc_name,
    _phase,
    _scene_descriptors,
)
from aidnd.server.play.engine.resolve import _STANCE, _VOICE, _world_lookup
from aidnd.server.play.mechanics.items import _materialize_npc, _pc_coins

from .helpers import (
    _afford_need,
    _body_attention,
    _body_faction,
    _body_power,
    _churn_items,
    _live_affordances,
    _npc_surface,
    _work_lift,
)


def _w():
    from aidnd.server.play.engine import world

    return world


def _seed_preacquaintance(here_all: list, people: dict) -> None:
    """Residents of one town know each other (kin > colleagues > neighbors).
    Seeds only absent ties — lived relationships stay untouched."""
    for i, a in enumerate(here_all):
        for b in here_all[i + 1:]:
            pa, pb = people[a], people[b]
            if b in pa.state.relationships or a in pb.state.relationships:
                continue
            sur_a = pa.name.split()[-1] if len(pa.name.split()) > 1 else ""
            sur_b = pb.name.split()[-1] if len(pb.name.split()) > 1 else ""
            if sur_a and sur_a == sur_b:
                aff, tr, note = 0.45, 0.5, f"{{}} — моя родня (мы {sur_a}ы)"
            elif pa.work and pa.work == pb.work:
                aff, tr, note = 0.3, 0.35, "{} — работаем бок о бок"
            else:
                aff, tr, note = 0.15, 0.2, None
            for x, y, yid in ((pa, pb, b), (pb, pa, a)):
                rel = x.state.rel(yid)
                rel["affinity"] = max(rel.get("affinity", 0.0), aff)
                rel["trust"] = max(rel.get("trust", 0.0), tr)
                if note:
                    x.state.memory.add(note.format(y.name), _mt(), 0.5, kind="fact", about=[yid])


def _build_personas(here_all: list, people: dict, workers: set, known_by: set, hero_lbl: str) -> dict:
    """Format compact per-NPC persona strings from the pool bank for live-scene prompts."""
    personas = {}
    for pid in here_all:
        per = people[pid].persona or {}
        bits = []
        if per.get("origin"):
            bits.append(per["origin"])
        if per.get("voice"):
            bits.append("говоришь " + _VOICE.get(per["voice"], "обычно"))
        if per.get("speech"):
            bits.append("манера: " + "; ".join(per["speech"][:2]))
        if per.get("quirk"):
            bits.append("причуда: " + per["quirk"])
        if per.get("wants"):
            bits.append("хочешь: " + "; ".join(per["wants"][:2]))
        if per.get("stance"):
            bits.append("к чужакам — " + _STANCE.get(per["stance"], "нейтрально"))
        if pid in workers:
            bits.append("ты здесь НА РАБОТЕ — твой пост тут")
        if pid in known_by:
            bits.append(
                f"с гостем ({hero_lbl}) вы УЖЕ ЗНАКОМЫ и уже здоровались — "
                "НЕ приветствуй заново и не спрашивай, кто он; продолжай общение по делу"
            )
        if bits:
            personas[pid] = ". ".join(bits)
    return personas


def _live_build(city, people, crof, cr2b, loc) -> None:
    wmod = _w()
    store, wid = wmod._store(), wmod._wid()
    bid = cr2b.get(loc)
    place = _binfo(bid)["name"] if bid else "улица"
    data = ((store.get_building(wid, bid) or {}).get("data")) if bid else {}
    from aidnd.server.play.engine.zones import assign_zones, building_zones
    from aidnd.worldgen.furnish import zones_for

    _zd, zones = building_zones(bid)
    if not zones and not bid:
        street_kind = "площадь" if loc == (_S.get("geom") or {}).get("plaza") else "улица"
        zones = zones_for(street_kind, {}, kind="street")
    ent = "у входа" if bid else "обочина"
    zone_names = {z["id"]: z["name"] for z in zones}
    zone_ids = {v: k for k, v in zone_names.items()}
    w = MWorld()
    zone_items: dict = {}
    zone_fixed: dict = {}
    if zones:
        znames = list(zone_names.values())
        w.link(ent, "улица")
        for i, za in enumerate(znames):
            w.link(za, "улица")
            w.link(ent, za)
            for zb in znames[i + 1:]:
                w.link(za, zb)
        if bid:
            from aidnd.server.play.mechanics.items import _materialize_zones, _zone_stock

            _materialize_zones(bid)
        for z in zones:
            itms = []
            is_post = bool(z.get("post"))
            src = ([(None, o) for o in (z.get("objects") or [])] if not bid
                   else _zone_stock(bid, z["id"]))
            for iid, o in src:
                aff = o.get("afford") or {}
                if aff:
                    need, rate = _afford_need(aff, z["kind"], is_post)
                    itms.append(MItem(o["name"], min(0.5, round(rate * 2.2, 2)), satisfies=need))
                if iid:
                    tgt = zone_fixed if o.get("fixed") else zone_items
                    tgt.setdefault(zone_names[z["id"]], {})[o["name"]] = iid
            w.ground[zone_names[z["id"]]] = itms[:6]
        if _phase() == "night":
            w.ground["улица"] = [MItem("путь домой, к постели", 0.55, satisfies="fatigue")]
    else:
        w.link(place, "улица")
        w.ground[place] = _live_affordances(bid)

    hero = _pc_name()
    names = {PLAYER: hero if hero != "Странник" else "чужак"}
    here_all = _here_settled(loc, crof)
    known_by = {pid for pid in here_all if PLAYER in people[pid].state.relationships}
    roles = {
        PLAYER: (
            "гость, которого тут уже знают"
            if known_by
            else "недавно вошедший незнакомец. К чужакам тут не лезут первыми: глазеют исподволь, "
            "шепчутся; заговаривает лишь тот, кому это К ЛИЦУ — хозяин заведения с гостем, "
            "наглец, или у кого к нему дело/любопытство пересилило"
        )
    }
    leisure = PB["leisure_social_lift"] if "tavern" in society.kinds_of(data or {}) else 0.0
    workers = {pid for pid in here_all if people[pid].work == bid}
    _bname = _binfo(bid)["name"] if bid else ""
    _now_gt = _gt()
    for _pid in here_all:
        people[_pid].state.venue_social = leisure
        people[_pid].state.on_shift = _work_lift(_pid, workers, _bname, _now_gt) if bid else 0.0
    zonemap = assign_zones({pid: people[pid].state for pid in here_all}, zones,
                           f"zones|{wid}|{bid}|{_phase()}",
                           roles={pid: people[pid].role for pid in here_all},
                           workers=workers) if zones else {}
    npc_map: dict = {}
    for pid in here_all:
        p = people[pid]
        _materialize_npc(pid, "visible")
        loot, carrying, imap = [], [], {}
        coins_np = store.purse_get(wid, pid)
        if coins_np > 0:
            loot.append(MItem("кошель", min(1.0, 0.15 + coins_np / 40), kind="coin", amount=coins_np))
        rows = [(r["item_id"], store.get_item(r["item_id"])) for r in store.inventory(wid, pid)]
        rows = [(i, it) for i, it in rows if it and it["kind"] != "key"]
        for _iid, it in rows[:4]:
            ikind = "weapon" if it.get("kind") == "weapon" else "good"
            carrying.append(MItem(it["name"], min(1.0, (it.get("worth") or 1) / 40), kind=ikind))
        if rows:
            iid, it = max(rows, key=lambda x: x[1]["worth"])
            loot.append(MItem(it["name"], min(1.0, it["worth"] / 40)))
            imap[it["name"]] = iid
        npc_map[pid] = imap
        surf = _npc_surface(p)
        marks = list(surf["marks"])
        if p.role == "стражник" and "стража" not in marks:
            marks.append("стража")
        cfg = p.state.config
        p.state.at_home = (loc == p.home)
        p.state.in_convo = False
        w.add(
            Body(
                id=pid,
                place=(zone_names.get(zonemap.get(pid)) or ent) if zones else place,
                charisma=p.charisma,
                appearance=p.appearance,
                power=_body_power(cfg),
                attention=_body_attention(cfg, p.state),
                faction=_body_faction(cfg),
                carrying=carrying,
                loot=loot,
                race=surf["race"],
                squalor=surf["squalor"],
                marks=marks,
            )
        )
        names[pid], roles[pid] = p.name, p.role

    pc_loot, pc_carrying, pc_map = [], [], {}
    coins = _pc_coins()
    if coins > 0:
        pc_loot.append(MItem("кошель", min(1.0, 0.15 + coins / 40), kind="coin", amount=coins))
    pc_rows = [(r["item_id"], store.get_item(r["item_id"])) for r in store.inventory(wid, "pc")]
    for _iid, it in pc_rows[:6]:
        if it and it.get("kind") != "key":
            ikind = "weapon" if it.get("kind") == "weapon" else "good"
            pc_carrying.append(MItem(it["name"], min(1.0, (it.get("worth") or 1) / 40), kind=ikind))
    best = max(pc_rows, key=lambda x: (x[1] or {}).get("worth", 0), default=(None, None))
    if best[1]:
        pc_loot.append(MItem(best[1]["name"], min(1.0, best[1]["worth"] / 40)))
        pc_map[best[1]["name"]] = best[0]
    pc_row = store.get_pc(wid) or {}
    w.add(
        Body(
            id=PLAYER,
            place=(zone_names.get(_S.get("zone")) or ent) if zones else place,
            charisma=0.45,
            appearance=min(0.8, 0.25 + coins / 60),
            attention=0.85,
            carrying=pc_carrying,
            loot=pc_loot,
            race="человек",
            squalor=float(pc_row.get("squalor") or 0.0),
            marks=[],
        )
    )
    w.npc_minds = {pid: people[pid].state for pid in here_all}
    w.names = names
    w.aliases = {v.lower(): k for k, v in names.items()}
    w.lookup = lambda q: _world_lookup(q, loc)

    personas = _build_personas(here_all, people, workers, known_by, names[PLAYER])
    here = _here_settled(loc, crof)
    _seed_preacquaintance(here_all, people)

    prev = _S.get("live") or {}
    from aidnd.mind.decay import decay_scene_entrants

    _prev_who = prev.get("who") or () if prev.get("loc") == loc else ()
    decay_scene_entrants(w.npc_minds, here, _prev_who, _now_gt)

    inside = _S.get("inside")
    same_loc = prev.get("loc") == loc and prev.get("inside") == inside
    churn: list = list(prev.get("churn") or []) if same_loc else []
    if same_loc and prev.get("who") and (inside or not bid):
        cs = store.contracts(wid, "active") + store.contracts(wid, "offered")
        givers = {c["giver"] for c in cs if c.get("giver")}
        targets = {c["target"] for c in cs if c.get("target")}
        churn.extend(_churn_items(prev["who"], frozenset(here), people, givers, targets))
    prev_places = ({pid: b.place for pid, b in prev["world"].bodies.items()}
                   if (same_loc and prev.get("world")) else {})
    if zones:
        keep = set(zone_names.values()) | {ent}
        for pid in here_all:
            if prev_places.get(pid) in keep:
                w.bodies[pid].place = prev_places[pid]
        zonemap = {pid: zone_ids.get(w.bodies[pid].place) for pid in here_all}
    prev_convs = ([c for c in (prev.get("convs") or [])
                   if sum(1 for m in c["members"] if m in here_all or m == PLAYER) >= 2]
                  if same_loc else [])
    present_set = set(here_all) | {PLAYER}
    pdesc = (
        (f"Город «{_city_name()}». " + ((data or {}).get("notable") or "")).strip()
        if inside
        else (
            f"Город «{_city_name()}». Улица снаружи у входа в «{place}» — мостовая под открытым небом."
            if bid
            else f"Город «{_city_name()}». Улица и мостовая под открытым небом."
        )
    )
    _S["live"] = {
        "world": w,
        "convs": prev_convs,
        "clock": (prev.get("clock", 0) if same_loc else 0),
        "loc": loc,
        "bid": bid,
        "inside": inside,
        "place": place,
        "ts": 0.0,
        "who": frozenset(here),
        "churn": churn,
        "pc_map": pc_map,
        "npc_map": npc_map,
        "last": ({k: v for k, v in (prev.get("last") or {}).items() if k in present_set}
                 if same_loc else {}),
        "hist": ({k: v for k, v in (prev.get("hist") or {}).items() if k in present_set}
                 if same_loc else {}),
        "names": names,
        "roles": roles,
        "personas": personas,
        "zones": zones,
        "zone_names": zone_names,
        "zone_ids": zone_ids,
        "zone_places": set(zone_names.values()) | {ent},
        "ent": ent,
        "zonemap": zonemap,
        "zone_items": (zone_items if zones else {}),
        "zone_fixed": (zone_fixed if zones else {}),
        "workers": workers,
        "descr": _scene_descriptors(people, here_all),
        "rumors": list(((data or {}).get("rumors") or [])[:3]),
        "pdesc": pdesc,
    }
    if same_loc:
        for _k in ("salient", "pc_said", "pc_spoke", "awaiting", "greeted",
                   "haggle", "topics", "rumor_heat", "rot_cursor"):
            if _k in prev:
                _S["live"][_k] = prev[_k]

    _slog = logging.getLogger("aidnd.scene")
    if _slog.isEnabledFor(logging.DEBUG):
        znm = {z["id"]: z["name"] for z in zones}
        _slog.debug("═══ СБОРКА СЦЕНЫ «%s» (%s) · зон=%d · душ=%d · работников=%d ═══",
                    place, ("зоны" if zones else "без зон"), len(zones), len(here_all), len(workers))
        for pid in here_all:
            p = people[pid]
            tr = p.state.config.traits
            hot = ", ".join(f"{k} {v:.1f}" for k, v in tr.items() if v >= 0.65 or v <= 0.3)
            _slog.debug("  • %s [%s]%s → %s | черты: %s | персона: %s",
                        p.name, p.role, " (РАБ)" if pid in workers else "",
                        znm.get(zonemap.get(pid), "—"), hot or "ровные",
                        (personas.get(pid) or "—")[:100])
