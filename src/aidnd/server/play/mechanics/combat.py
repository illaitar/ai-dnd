"""Game loop — COMBAT AND GUILD: lairs, ranks/badge, duels, auto-resolve.

mechanics/ layer (see docs/loop.md).

Key functions
-------------
_lairs() -> list : Generate lairs around city with CR/env/monster data.
GUILD_RANKS : Tuple of guild rank definitions (name/cr_max/advancement).
_guild_board() -> list : Return uncompleted contracts from guild board.
_guild_status() -> dict : Return player guild rank/affiliation/progress.
_pc_combatant() -> Combatant : Build player combatant for combat engine.
_combat_wrapup(enc, cb) -> dict : Resolve combat end (loot/hp/consequences).
combat_state() -> dict : API endpoint — return active combat state.
combat_act(request) -> dict : API endpoint — process player combat action.
"""

from __future__ import annotations

import random

from fastapi import Request

from aidnd.combat import dungeon, from_npc, from_pc, lair_name, pick_encounter, resolve
from aidnd.server.play.engine.core import (
    _GT0,
    _PC_CAP,
    _S,
    _SESS,
    PB,
    PLAYER,
    _binfo,
    _gt,
    _gt_add,
    _here,
    _mt,
    _npc_save,
    _pc_hp,
    _pc_name,
    _pc_remember,
    _pc_save,
    _store,
    _wanted_add,
    _wid,
    router,
)
from aidnd.server.play.mechanics.contracts import _ct_advance, _ct_cur, _sift_maybe_close
from aidnd.server.play.mechanics.items import (
    _merchant_restock,
    _pc_coins,
    _pool_add_new,
    _pool_draw,
    _put_item,
    _rar_tag,
)


# ---------------------------------------- LAIRS, GUILD, COMBAT (BG-lite) --- #
def _lairs() -> list:
    """Lairs around city: deterministic from bestiary data (type/CR/env), cleared — in store."""
    if _S.get("lairs") is None:
        import math

        rng = random.Random("lairs|1")
        out = []
        envs = ["Forest", "Hill", "Grassland", "Swamp", "Ruin", "Caverns"]
        env_ru = {
            "Forest": "Лес", "Hill": "Холмы", "Grassland": "Степь",
            "Swamp": "Болото", "Ruin": "Руины", "Caverns": "Пещеры",
        }
        for i in range(PB["lairs"]):
            ang = (i / PB["lairs"]) * 6.2832 + rng.uniform(-0.3, 0.3)
            rr = 300 * (1.25 + rng.uniform(0, 0.45))
            cr = PB["lair_cr_near"] + (PB["lair_cr_far"] - PB["lair_cr_near"]) * (
                i / max(1, PB["lairs"] - 1)
            )
            env = rng.choice(envs)
            units = pick_encounter(cr, env, seed=f"lair|{i}")
            out.append(
                {
                    "id": f"lair:{i}",
                    "name": lair_name(units, random.Random(f"ln|{i}")),
                    "env": env,
                    "env_ru": env_ru.get(env, env),
                    "cr": round(sum(u.cr for u in units), 2),
                    "n": len(units),
                    "foe": (units[0].name if units else "?"),
                    "x": round(490 + math.cos(ang) * rr, 1),
                    "y": round(350 + math.sin(ang) * rr * 0.72, 1),
                }
            )
        _S["lairs"] = out
    return [
        {**l, "cleared": bool(_store().flag_get(_wid(), f"cleared|{l['id']}"))} for l in _S["lairs"]
    ]


# ---- GUILD RANKS (data): name · CR ceiling for contract · number of closed contracts needed ---- #
GUILD_RANKS = (
    {"name": "Медь", "cr_max": 1.0, "need": 0},
    {"name": "Бронза", "cr_max": 2.0, "need": 2},
    {"name": "Железо", "cr_max": 4.0, "need": 5},
    {"name": "Серебро", "cr_max": 8.0, "need": 9},
    {"name": "Золото", "cr_max": 99.0, "need": 14},
)


def _rank_by_name(nm: str) -> int:
    return next((i for i, r in enumerate(GUILD_RANKS) if r["name"] == nm), 0)


def _mint_badge(rank_idx: int, holder: str = "pc") -> str:
    """Forge guild badge (credential item) of given rank and hand to holder.
    Rank/owner live in flags tied to badge id (survive theft/transfer)."""
    nm = GUILD_RANKS[rank_idx]["name"]
    iid = _put_item(
        f"badge|{_wid()}|{holder}|{rank_idx}",
        f"Жетон гильдии ({nm})",
        "document",
        tier="fine",
        note="удостоверение приключенца",
        holder=holder,
    )
    _store().flag_set(_wid(), f"badge_rank|{iid}", str(rank_idx))
    _store().flag_set(_wid(), f"badge_owner|{iid}", holder)
    return iid


def _pc_badge() -> tuple | None:
    """(iid, rank_idx, owner) of badge in player inventory, or None. Rank — from flag (or from name)."""
    for r in _store().inventory(_wid(), "pc"):
        it = _store().get_item(r["item_id"])
        if it and it["kind"] == "document" and "Жетон гильдии" in it["name"]:
            iid = r["item_id"]
            rf = _store().flag_get(_wid(), f"badge_rank|{iid}")
            if rf is None:
                nm = it["name"].split("(")[-1].rstrip(")")
                rf = _rank_by_name(nm)
            owner = _store().flag_get(_wid(), f"badge_owner|{iid}") or "pc"
            return iid, int(rf), owner
    return None


def _guild_steward():
    """Guild steward — worker of its building (for checking lies about another's badge)."""
    gb = _guild_bid()
    people = _S.get("people") or {}
    return next((p for pid, p in people.items() if p.work == gb), None)


def _guild_closed() -> int:
    return int(_store().flag_get(_wid(), "guild_closed|pc") or 0)


def _guild_promote() -> str | None:
    """Promotion by number of closed contracts: if grown — replace badge with higher rank."""
    b = _pc_badge()
    if not b or b[2] != "pc":  # no rank-up without your own badge
        return None
    iid, rank, _own = b
    closed = _guild_closed()
    nxt = rank + 1
    if nxt < len(GUILD_RANKS) and closed >= GUILD_RANKS[nxt]["need"]:
        _store().inv_drop(_wid(), iid)  # old badge is confiscated
        _mint_badge(nxt)
        return f"Распорядитель вручает тебе жетон ({GUILD_RANKS[nxt]['name']}) — ранг повышен."
    return None


def _guild_gate(job_cr: float) -> dict | None:
    """Gate for board/sorties: badge in inventory, rank by degree, lie check for another's badge.
    Returns {error, dice?} on rejection, else None (and for another's badge, {dice, stolen})."""
    if _store().flag_get(_wid(), "guild_mark|pc"):
        return {"error": f"на тебе чёрная метка гильдии — искупи вину ({PB['guild_mark_fine']} зм)"}
    b = _pc_badge()
    if not b:
        return {"error": "нужен жетон гильдии — вступи у доски"}
    iid, rank, owner = b
    if job_cr > GUILD_RANKS[rank]["cr_max"]:
        return {
            "error": f"не по чину: жетон «{GUILD_RANKS[rank]['name']}» "
            f"берёт заказы до CR {GUILD_RANKS[rank]['cr_max']:g}"
        }
    if owner != "pc":  # someone else's badge — the steward checks
        stew = _guild_steward()
        wis = stew.state.config.abilities.get("wis", 10) if stew else 10
        pr, pw = (
            random.Random(f"lie|{iid}|{_gt()}").randint(1, 20),
            random.Random(f"insight|{iid}|{_gt()}").randint(1, 20),
        )
        me = pr + _PC_CAP.mod("cha")
        them = pw + (wis - 10) // 2
        dice = {
            "die": 20,
            "roll": pr,
            "mod": _PC_CAP.mod("cha"),
            "total": me,
            "dc": them,
            "ok": me >= them,
            "label": "Обман (Cha) против чутья распорядителя",
        }
        if me < them:  # rumbled — badge seized, marked
            _store().inv_drop(_wid(), iid)
            _store().flag_set(_wid(), "guild_mark|pc", "1")
            return {
                "error": "Распорядитель прищуривается: «Это не твой жетон». Его изымают, "
                "а тебе — чёрную метку.",
                "dice": dice,
            }
        return {"ok_stolen": True, "dice": dice}  # passed, but the credit isn't yours
    return None


def _guild_bid() -> str | None:
    """Guild building: best match by data (type outweighs name — 'guild storage' is not guild)."""
    best, score = None, 0
    for bid in sorted(set((_S.get("cr2b") or {}).values())):
        info = _binfo(bid)
        sc = (
            (2 if "гильд" in info["kind"].lower() else 0)
            + (1 if "гильд" in info["name"].lower() else 0)
            - (1 if "склад" in (info["name"] + info["kind"]).lower() else 0)
        )
        if sc > score:
            best, score = bid, sc
    return best


def _guild_board() -> list:
    """Guild board: contract for each uncleared lair. Reward per CR from guild purse."""
    if not _store().flag_get(_wid(), "guild_purse"):
        _store().purse_add(_wid(), "guild", PB["guild_float"])
        _store().flag_set(_wid(), "guild_purse")
    taken = {c.get("target") for c in _store().contracts(_wid(), "active")}
    done = {c.get("target") for c in _store().contracts(_wid(), "done")}
    out = []
    for l in _lairs():
        if l["cleared"] or l["id"] in taken or l["id"] in done:
            continue
        out.append(
            {
                "id": f"ct:guild:{l['id']}",
                "lair": l["id"],
                "name": l["name"],
                "foe": l["foe"],
                "n": l["n"],
                "cr": l["cr"],
                "reward": max(3, round(l["cr"] * PB["guild_reward_per_cr"])),
            }
        )
    from aidnd.server.play.engine.incidents import incident_jobs

    for j in incident_jobs():                         # city incidents — the same list
        if j["lair"] not in taken:
            out.append(j)
    return out


def _guild_status() -> dict:
    """Player rank (by badge in inventory), progress to next, mark."""
    b = _pc_badge()
    closed = _guild_closed()
    if not b:
        return {
            "member": False,
            "closed": closed,
            "marked": bool(_store().flag_get(_wid(), "guild_mark|pc")),
        }
    _iid, rank, owner = b
    nxt = GUILD_RANKS[rank + 1] if rank + 1 < len(GUILD_RANKS) else None
    return {
        "member": True,
        "rank": GUILD_RANKS[rank]["name"],
        "rank_idx": rank,
        "cr_max": GUILD_RANKS[rank]["cr_max"],
        "own": owner == "pc",
        "closed": closed,
        "next": (nxt["name"] if nxt else None),
        "next_need": (nxt["need"] if nxt else None),
        "marked": bool(_store().flag_get(_wid(), "guild_mark|pc")),
    }


def _derived_amount(item: dict, target: str) -> int:
    """Sum of an item's DERIVED effect (attack/defense) — only for graph items with an attribute
    vector; legacy items (no attrs) return 0, so combat is unchanged for them."""
    if not (item and item.get("attrs")):
        return 0
    from aidnd.items import derive_effects
    return sum(m["amount"] for m in derive_effects(item)["mods"] if m["target"] == target)


_ELEM_EN = {"special:огонь": ("fire", "огонь"), "special:мороз": ("cold", "мороз"),
            "special:кислота": ("acid", "кислота"), "special:разряд": ("lightning", "разряд"),
            "special:взрыв": ("thunder", "взрыв")}          # item element mod → (resist-key, ru label)


def _weapon_elements(item: dict) -> list:
    """A weapon's derived elemental payloads → [{type(en for resist), amount, ru(label)}] for on-hit.
    Legacy items (no attrs) → [] so combat is unchanged."""
    if not (item and item.get("attrs")):
        return []
    from aidnd.items import derive_effects
    out = []
    for m in derive_effects(item)["mods"]:
        en = _ELEM_EN.get(m["target"])
        if en and m["amount"] > 0:
            out.append({"type": en[0], "amount": int(m["amount"]), "ru": en[1]})
    return out


def _pc_combatant():
    rows = [
        (r["item_id"], _store().get_item(r["item_id"])) for r in _store().inventory(_wid(), "pc")
    ]
    weapons = [it for _i, it in rows if it and it["kind"] == "weapon"]
    weapon = max(weapons, key=lambda w: w["worth"], default=None)
    if weapon and weapon.get("attrs"):                     # a crafted/graph blade: derived острота → damage
        weapon = {**weapon, "bonus": _derived_amount(weapon, "attack")}
    combatant = from_pc(_PC_CAP.abilities, _pc_hp(), PB["pc_max_hp"], weapon=weapon)
    combatant.on_hit = _weapon_elements(weapon)           # flaming/frost blade → on-hit element damage
    combatant.ac += max((_derived_amount(it, "defense")   # best single piece — no equip slot to stack by
                         for _i, it in rows if it and it["kind"] == "armor"), default=0)
    combatant.name = _pc_name()  # hero's name (from landing), not 'Wanderer'
    return combatant


_TIER_QUALITY = {"poor": "crude", "modest": "plain", "comfortable": "fine", "wealthy": "exquisite"}


def _npc_gear_bonus(name: str, quality: str, target: str) -> int:
    """Resolve an NPC's persona-gear NAME to a derivation-graph node and read its derived attack/
    defense (scaled by the persona tier's quality). 0 if the name doesn't resolve — dual-path."""
    from aidnd.items.graph import node_item, node_lookup
    nid = node_lookup(name or "")
    return _derived_amount(node_item(nid, quality), target) if nid else 0


def _npc_weapon(p) -> dict | None:
    """NPC weapon for combat — from persona (name → node → derived острота; tier → quality dice)."""
    w = ((p.persona or {}).get("gear") or {}).get("weapon")
    if not w:
        return None
    quality = _TIER_QUALITY.get(w.get("tier", "modest"), "plain")
    return {"name": w.get("name", ""), "quality": quality,
            "bonus": _npc_gear_bonus(w.get("name", ""), quality, "attack")}


def _combatant_from_npc(pid, p):
    """Combatant from NPC: durability from endurance/courage, weapon+armor from persona gear resolved
    to graph nodes (derived attack→damage, best armor defense→AC). Dual-path: unresolved gear → 0."""
    c = from_npc(
        pid,
        p.name,
        {"abilities": p.state.config.abilities, "traits": p.state.config.traits},
        weapon=_npc_weapon(p),
    )
    gear = (p.persona or {}).get("gear") or {}
    c.ac += max((_npc_gear_bonus((gear.get(slot) or {}).get("name", ""),
                                 _TIER_QUALITY.get((gear.get(slot) or {}).get("tier", "modest"), "plain"),
                                 "defense")
                 for slot in ("armor", "garb")), default=0)      # best single armour piece → AC
    return c


def _contract_on_death(pid: str) -> str | None:
    """dead-predicate: contracted enemy dead — current step closed."""
    hit = _sift_maybe_close()  # villain down by ANY hand → a sift dead-disjunct may close now
    if hit:
        return hit
    for ct in _store().contracts(_wid(), "active"):
        cur = _ct_cur(ct)
        if cur.get("kind") == "dead" and cur.get("target") == pid:
            return _ct_advance(ct, "Дело сделано — его больше нет.")
    return None


_EPITAPHS = (
    "Здесь и оборвалась дорога.",
    "Ни имени на камне, ни венка — только тишина.",
    "Так закончился этот путь, без песен и без могилы.",
    "Город переживёт и это. Тебя — нет.",
    "Дорога забрала своё.",
)


def _death(cause: str) -> dict:
    """PERMADEATH: user's world erased entirely, session discarded. Next visit to
    /play creates new city from scratch (new seed from monotonic counter)."""
    days = max(0, (_gt() - _GT0) // 1440)
    epitaph = _EPITAPHS[(_gt() // 137) % len(_EPITAPHS)]  # vary without Random state
    wid = _wid()
    if wid == 1:  # dev world: next one gets a new seed
        _store().flag_set(0, "dev_seed", str(int(_store().flag_get(0, "dev_seed") or 1) + 1))
    _store().destroy_world(wid)
    _SESS.pop(wid, None)  # drop the world from memory (dev rebuilds from scratch)
    return {
        "status": "lost",
        "narr": [cause],
        "death": {"text": epitaph, "days": int(days), "cause": cause},
    }


def _duel_wrapup(enc, cb) -> dict:
    """Outcome of skirmish with person: death is real, world saw, goods go to victor."""
    st = enc.status()
    pid = cb["npc"]
    p = _S["people"].get(pid)
    if st == "lost":  # hero fell in a duel — the world ended
        return _death(f"{p.name if p else 'Противник'} валит тебя наземь. Ты не встаёшь.")
    _gt_add(max(1, enc.round * PB["combat_round_s"] // 60))  # combat in seconds: round = 5s
    pc_u = enc.units.get("pc")
    out = {"status": st, "narr": []}
    if pc_u:
        _pc_hp(set_to=max(1, pc_u.hp))
    if st == "won" and p:
        _store().flag_set(_wid(), f"dead|{pid}")
        for r in _store().inventory(_wid(), pid):  # corpse looted
            _store().inv_move(_wid(), r["item_id"], "pc")
        cnp = _store().purse_get(_wid(), pid)
        if cnp:
            _store().purse_add(_wid(), pid, -cnp)
            _store().purse_add(_wid(), "pc", cnp)
        wit = [w for w in _here(cb.get("loc"), _S["crof"]) if w != pid and w in _S["people"]]
        if wit:  # МОЗГ Inc2: the crowd FEELS the kill through its worldview lens (split), not just remembers
            from aidnd.mind.event import Event
            from aidnd.mind.project import project_and_apply
            ev = Event(PLAYER, pid, 0.9, 0.7, 1.0, ["убийство", "насилие", "смерть"],
                       zone=str(cb.get("loc")))
            project_and_apply(ev, [_S["people"][w].state for w in wit], perceive=lambda w: 1.0)
        for w in wit:
            _S["people"][w].state.memory.add(
                f"чужак УБИЛ {p.name} у меня на глазах", _mt(), 0.95, about=[PLAYER, pid]
            )
            _npc_save(w)
        done = _contract_on_death(pid)
        _S["crof"].pop(pid, None)
        _S["people"].pop(pid, None)
        _pc_remember(f"убил {p.name}", 0.95, about=[pid])
        if wit:  # MURDER with witnesses — heavy wanted level
            _wanted_add(PB["crime_murder"] + min(4, len(wit)), f"убил {p.name}")
        out["narr"].append(
            f"{p.name} мёртв. Его добро — твоё. Свидетелей: {len(wit)}."
            + (f" {done}" if done else "")
        )
    elif st == "lost" and p:
        take = _pc_coins() // PB["defeat_coin_cut"]
        if take:
            _store().purse_add(_wid(), "pc", -take)
            _store().purse_add(_wid(), pid, take)
        rel = p.state.rel(PLAYER)
        rel["affinity"] = min(rel["affinity"], -0.6)
        rel["anchored"] = True  # МОЗГ Inc1: strongest grudge in the game → SLOW carrier, not loose 2-day
        # NB: this branch is currently unreachable — a duel loss returns via _death() (permadeath) at
        # the `if st == "lost"` gate above, so `elif st == "lost"` never fires. Kept forward-compatible
        # (pattern of 3bce9d6: direct-interaction rel writes anchor) pending the permadeath-branch triage.
        p.state.memory.add(
            "чужак напал на меня — я его избил(а) и обобрал(а)", _mt(), 0.9, about=[PLAYER]
        )
        _npc_save(pid)
        out["narr"].append(
            f"Ты повержен. Очнулся в грязи — кошель легче на {take} зм."
            if take
            else "Ты повержен и валяешься в грязи."
        )
        _pc_remember(f"проиграл драку {p.name}", 0.8, about=[pid])
    elif p:
        p.state.memory.add("чужак напал на меня и сбежал", _mt(), 0.8, about=[PLAYER])
        _npc_save(pid)
        out["narr"].append("Ты уходишь из драки. Позор переживёшь.")
    _pc_save()
    _S["combat"] = None
    out["hp"] = _pc_hp()
    out["coins"] = _pc_coins()
    return out


def _droom_wrapup(enc, cb) -> dict:
    """Outcome of dungeon ROOM combat: no lair clear — only hp/time/modest loot."""
    st_d = _S.get("dungeon") or {}
    lair = st_d.get("lair") or {}
    stt = enc.status()
    if stt == "lost":
        return _death(f"Тьма смыкается в {st_d.get('d', {}).get('name', 'подземелье')}.")
    _gt_add(max(1, enc.round * PB["combat_round_s"] // 60))
    pc_u = enc.units.get("pc")
    if pc_u:
        _pc_hp(set_to=max(1, pc_u.hp))
    out = {"status": stt, "narr": [], "hp": _pc_hp()}
    if stt == "won":
        coins = max(1, round(lair.get("cr", 1) * PB["loot_coin_per_cr"] * 0.3))
        total = _store().purse_add(_wid(), "pc", coins)
        out["narr"].append(f"Комната отбита. С тел — {coins} зм (кошель: {total}).")
        out["coins"] = _pc_coins()
        if st_d.get("inc") and cb["droom"] == st_d["d"]["goal"]:
            from aidnd.server.play.engine.incidents import incident_resolve
            out["narr"] += incident_resolve(st_d["inc"], [])  # objective taken — city will pay
            ct = next((c for c in _store().contracts(_wid(), "active")
                       if c.get("target") == st_d["inc"]), None)
            if ct:
                _store().save_contract(_wid(), ct["id"], "done",
                                       {k: v for k, v in ct.items()
                                        if k not in ("id", "status")})
            out["coins"] = _pc_coins()
    else:
        out["narr"].append("Ты пятишься из комнаты — они не преследуют дальше своих стен.")
    _pc_save()
    _S["combat"] = None
    return out


def _combat_wrapup(enc, cb) -> dict:
    """Combat outcome: loot/rewards/hp/consequences. Single path for victory/flight/defeat."""
    if isinstance(cb, dict) and cb.get("npc"):
        return _duel_wrapup(enc, cb)
    if isinstance(cb, dict) and cb.get("droom") is not None:
        st = _S.get("dungeon")
        if st is not None and enc.status() == "won":
            st["cleared"].add(cb["droom"])            # dungeon room cleared (boss — too)
            for pid in (st.pop("fall_pending", {}) or {}).get(cb["droom"], []):
                _store().flag_set(_wid(), f"dead|{pid}")  # city dweller-brigand fell FOR REAL
                _contract_on_death(pid)
                (_S.get("crof") or {}).pop(pid, None)
                (_S.get("people") or {}).pop(pid, None)
        if "lair" not in cb:                          # regular room combat — its own outcome
            return _droom_wrapup(enc, cb)
    l = cb["lair"] if isinstance(cb, dict) and "lair" in cb else cb
    st = enc.status()
    if st == "lost":  # hero fell in the lair — the world ended
        return _death(f"Тьма смыкается в {l['name']}. Отсюда ты уже не выйдешь.")
    _gt_add(max(1, enc.round * PB["combat_round_s"] // 60))  # combat in seconds: round = 5s
    pc_u = enc.units.get("pc")
    out = {"status": st, "narr": []}
    if pc_u:
        _pc_hp(set_to=max(1, pc_u.hp))
    if st == "won":
        _store().flag_set(_wid(), f"cleared|{l['id']}")
        coins = max(1, round(l["cr"] * PB["loot_coin_per_cr"]))
        total = _store().purse_add(_wid(), "pc", coins)
        out["narr"].append(f"Логово зачищено. В остатках — {coins} зм (кошель: {total}).")
        if random.Random(f"loot|{l['id']}").random() < PB["loot_item_chance"]:
            it = _pool_draw(f"trophy|{l['id']}", tier="rare", holder="pc")  # rare+ trophy from the pool
            if it:
                out["narr"].append(f"Среди костей — «{it['name']}»{_rar_tag(it)}.")
                if it.get("rarity") != "unique":
                    _pool_add_new(it)  # add to the world pool (spec §5; uniques never re-enter)
        _merchant_restock(f"clearstock|{l['id']}")  # the clear-out revived the market — new goods
        ct = next(
            (
                c
                for c in _store().contracts(_wid(), "active")
                if c.get("kind") == "clear" and c.get("target") == l["id"]
            ),
            None,
        )
        if ct:
            reward = min(ct["reward"], _store().purse_get(_wid(), "guild"))
            _store().purse_add(_wid(), "guild", -reward)
            total = _store().purse_add(_wid(), "pc", reward)
            _store().save_contract(
                _wid(), ct["id"], "done", {k: v for k, v in ct.items() if k not in ("id", "status")}
            )
            out["narr"].append(f"Заказ гильдии закрыт: +{reward} зм (кошель: {total}).")
            b = _pc_badge()
            if b and b[2] == "pc":  # credit counts only under your OWN badge
                _store().flag_set(_wid(), "guild_closed|pc", str(_guild_closed() + 1))
                up = _guild_promote()
                if up:
                    out["narr"].append(up)
        _pc_remember(f"зачистил {l['name']}", 0.7)
    elif st == "lost":
        cut = _pc_coins() // PB["defeat_coin_cut"]
        if cut:
            _store().purse_add(_wid(), "pc", -cut)
        out["narr"].append(
            "Тьма. Ты очнулся у городских ворот — жив, но растрёпан"
            + (f" и легче на {cut} зм." if cut else ".")
        )
        _pc_remember(f"был бит в {l['name']} — едва унёс ноги", 0.8)
    else:
        out["narr"].append("Ты уходишь из боя. Логово осталось за ними.")
        _pc_remember(f"отступил из {l['name']}", 0.5)
    _pc_save()
    _S["combat"] = None
    out["hp"] = _pc_hp()
    out["coins"] = _pc_coins()
    return out


@router.get("/api/play/combat")
def combat_state():
    cb = _S.get("combat")
    if not cb:
        return {"active": False}
    return {
        "active": True,
        "combat": cb["enc"].view(),
        "head": cb.get("head") or {},
        "lair": cb.get("lair"),
        "hp": _pc_hp(),
    }


@router.post("/api/play/combat_act")
async def combat_act(request: Request):
    cb = _S.get("combat")
    if not cb:
        return {"error": "боя нет"}
    enc = cb["enc"]
    b = await request.json()
    cur = enc.current()
    err = None
    if cur and cur.id == "pc" and cur.incapacitated():  # bound/asleep — hero's turn lost
        enc._log(f"{cur.name} {'связан' if cur.status.get('bound') else 'спит'} — ход потерян.")
        enc.end_turn()
    elif cur and cur.id == "pc":
        a = b.get("type")
        if a == "move":
            err = enc.act_move(cur, int(b.get("x", cur.x)), int(b.get("y", cur.y)))
        elif a == "attack":
            err = enc.act_attack(cur, str(b.get("target")))
        elif a == "dodge":
            err = enc.act_dodge(cur)
        elif a == "flee":
            err = enc.act_flee(cur)
        elif a == "end":
            enc.end_turn()
        else:
            return {
                "combat": enc.view(),
                "error": (
                    f"неизвестное действие «{a}» — принимаются: "
                    "move {x,y}, attack {target}, dodge, flee, end"
                ),
            }
        if err:
            return {"combat": enc.view(), "error": err}
        if a in ("attack", "dodge", "flee"):
            enc.end_turn()
    guard = 0
    while guard < 80:  # spin AI until player's turn; waves along the way
        if enc.foes_cleared() and enc.next_wave():  # current wave cleared — next
            continue
        if enc.status() != "active":
            break
        c = enc.current()
        if c is None or c.id == "pc":
            break
        enc.ai_turn(c)
        guard += 1
    if enc.status() != "active":
        return {"combat": enc.view(), "over": _combat_wrapup(enc, cb), "gt": _gt()}
    pc_u = enc.units.get("pc")
    if pc_u:
        _pc_hp(set_to=max(0, pc_u.hp))
    return {"combat": enc.view(), "hp": _pc_hp(), "gt": _gt()}


def _npc_delves() -> list:
    """Morning sorties: pair of brave idle NPCs take top board contract and go to combat
    (auto-resolved WITH SAME engine). World lives: board empties without player."""
    people = _S.get("people") or {}
    jobs = _guild_board()
    if not jobs or random.Random(f"delve|{_gt() // 1440}").random() > PB["npc_delve_chance"]:
        return []
    day = _gt() // 1440
    rng = random.Random(f"delveparty|{day}")
    brave = [
        (pid, p)
        for pid, p in sorted(people.items())
        if not p.work and p.state.config.traits.get("bravery", 0) >= PB["npc_brave_min"]
    ]
    if not brave:
        return []
    # priority — to fighter roles (data), within group order is random; party 2-3
    brave.sort(key=lambda pp: (0 if pp[1].role in PB["fighter_roles"] else 1, rng.random()))
    duo = brave[: rng.randint(2, 3)]
    lair_by_id = {x["id"]: x for x in _lairs()}
    job = next((j for j in jobs if j.get("lair") in lair_by_id), None)
    if not job:
        return []
    l = lair_by_id[job["lair"]]
    party = [_combatant_from_npc(pid, p) for pid, p in duo]
    lseed = l["id"].split(":")[1]
    wv = dungeon.waves(l["cr"] + 0.01, l["env"], seed=lseed, n=PB["dungeon_waves"])
    obs = dungeon.obstacles(12, 9, l["env"], seed=lseed)
    r = resolve(party, wv[0], seed=f"npcdelve|{day}", obstacles=obs, waves=wv[1:])
    fallen_ids = {u["id"] for u in r.get("fallen") or []}
    for fpid in fallen_ids:
        _store().flag_set(_wid(), f"dead|{fpid}")
        _contract_on_death(fpid)
        (_S.get("crof") or {}).pop(fpid, None)
        (_S.get("people") or {}).pop(fpid, None)
    survivors = [(pid, p) for pid, p in duo if pid not in fallen_ids]
    names = " и ".join(p.name for _pid, p in duo)
    if r["status"] == "won":
        _store().flag_set(_wid(), f"cleared|{l['id']}")
        from aidnd.server.play.engine import deeds as _deeds
        _deeds.record("guild", "clear", obj=l["name"], place=l["name"])
        payout = min(int(job.get("reward") or 0), _store().purse_get(_wid(), "guild"))
        if payout > 0 and survivors:
            _store().purse_add(_wid(), "guild", -payout)
            share = max(1, payout // len(survivors))
        else:
            share = 0
        for pid, p in survivors:
            if share:
                _store().purse_add(_wid(), pid, share)
            p.state.memory.add(
                f"мы с напарником зачистили {l['name']} по заказу гильдии",
                _mt(),
                0.8,
                about=[d0 for d0, _ in duo],
            )
            _npc_save(pid)
        return [f"{names} зачистили {l['name']} (заказ доски закрыт)"]
    for pid, p in survivors:
        p.state.memory.add(f"нас потрепали в {l['name']} — еле ушли", _mt(), 0.7)
        _npc_save(pid)
    return [f"{names} вернулись из {l['name']} потрёпанными — логово стоит"]
