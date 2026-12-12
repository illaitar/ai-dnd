"""Game loop — COMBAT AND GUILD: lairs, ranks/badge, duels, auto-resolve.

mechanics/ layer (see docs/loop.md). Stateful functions accept optional
`(session, store, pb)` or `ctx: MechanicsContext` for session-agnostic execution.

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
    _apply_consumable,
    _merchant_restock,
    _pc_coins,
    _pool_add_new,
    _pool_draw,
    _put_item,
    _rar_tag,
)

from .context import MechanicsContext, resolve_ctx


def _ctx(ctx: MechanicsContext | None = None, *, session=None, store=None, pb=None):
    return resolve_ctx(
        ctx,
        session=session,
        store=store,
        pb=pb,
        default_session=_S,
        default_store_fn=_store,
        default_wid_fn=_wid,
        default_pb=PB,
    )


def _has_explicit(ctx, session, store, pb) -> bool:
    return any(x is not None for x in (ctx, session, store, pb))


def _lairs(
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> list:
    """Lairs around city: deterministic from bestiary data (type/CR/env), cleared — in store."""
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    if sess.get("lairs") is None:
        import math

        rng = random.Random("lairs|1")
        out = []
        envs = ["Forest", "Hill", "Grassland", "Swamp", "Ruin", "Caverns"]
        env_ru = {
            "Forest": "Лес", "Hill": "Холмы", "Grassland": "Степь",
            "Swamp": "Болото", "Ruin": "Руины", "Caverns": "Пещеры",
        }
        for i in range(cfg_pb["lairs"]):
            ang = (i / cfg_pb["lairs"]) * 6.2832 + rng.uniform(-0.3, 0.3)
            rr = 300 * (1.25 + rng.uniform(0, 0.45))
            cr = cfg_pb["lair_cr_near"] + (cfg_pb["lair_cr_far"] - cfg_pb["lair_cr_near"]) * (
                i / max(1, cfg_pb["lairs"] - 1)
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
        sess["lairs"] = out
    return [
        {**l, "cleared": bool(st.flag_get(wid, f"cleared|{l['id']}"))} for l in sess["lairs"]
    ]


GUILD_RANKS = (
    {"name": "Медь", "cr_max": 1.0, "need": 0},
    {"name": "Бронза", "cr_max": 2.0, "need": 2},
    {"name": "Железо", "cr_max": 4.0, "need": 5},
    {"name": "Серебро", "cr_max": 8.0, "need": 9},
    {"name": "Золото", "cr_max": 99.0, "need": 14},
)


def _rank_by_name(nm: str) -> int:
    return next((i for i, r in enumerate(GUILD_RANKS) if r["name"] == nm), 0)


def _mint_badge(
    rank_idx: int,
    holder: str = "pc",
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> str:
    """Forge guild badge (credential item) of given rank and hand to holder."""
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    nm = GUILD_RANKS[rank_idx]["name"]
    iid = _put_item(
        f"badge|{wid}|{holder}|{rank_idx}",
        f"Жетон гильдии ({nm})",
        "document",
        tier="fine",
        note="удостоверение приключенца",
        holder=holder,
        ctx=mctx,
    )
    st.flag_set(wid, f"badge_rank|{iid}", str(rank_idx))
    st.flag_set(wid, f"badge_owner|{iid}", holder)
    return iid


def _pc_badge(
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> tuple | None:
    """(iid, rank_idx, owner) of badge in player inventory, or None."""
    _sess, st, _cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    for r in st.inventory(wid, "pc"):
        it = st.get_item(r["item_id"])
        if it and it["kind"] == "document" and "Жетон гильдии" in it["name"]:
            iid = r["item_id"]
            rf = st.flag_get(wid, f"badge_rank|{iid}")
            if rf is None:
                nm = it["name"].split("(")[-1].rstrip(")")
                rf = _rank_by_name(nm)
            owner = st.flag_get(wid, f"badge_owner|{iid}") or "pc"
            return iid, int(rf), owner
    return None


def _guild_steward(*, session=None):
    """Guild steward — worker of its building (for checking lies about another's badge)."""
    sess = _S if session is None else session
    gb = _guild_bid(session=sess)
    people = sess.get("people") or {}
    return next((p for pid, p in people.items() if p.work == gb), None)


def _guild_closed(
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> int:
    _sess, st, _cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    return int(st.flag_get(wid, "guild_closed|pc") or 0)


def _guild_promote(
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> str | None:
    """Promotion by number of closed contracts: if grown — replace badge with higher rank."""
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    b = _pc_badge(ctx=mctx)
    if not b or b[2] != "pc":
        return None
    iid, rank, _own = b
    closed = _guild_closed(ctx=mctx)
    nxt = rank + 1
    if nxt < len(GUILD_RANKS) and closed >= GUILD_RANKS[nxt]["need"]:
        st.inv_drop(wid, iid)
        _mint_badge(nxt, ctx=mctx)
        return f"Распорядитель вручает тебе жетон ({GUILD_RANKS[nxt]['name']}) — ранг повышен."
    return None


def _guild_gate(
    job_cr: float,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> dict | None:
    """Gate for board/sorties: badge in inventory, rank by degree, lie check for another's badge."""
    explicit = _has_explicit(ctx, session, store, pb)
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    if st.flag_get(wid, "guild_mark|pc"):
        return {
            "error": f"на тебе чёрная метка гильдии — искупи вину ({cfg_pb['guild_mark_fine']} зм)"
        }
    b = _pc_badge(ctx=mctx)
    if not b:
        return {"error": "нужен жетон гильдии — вступи у доски"}
    iid, rank, owner = b
    if job_cr > GUILD_RANKS[rank]["cr_max"]:
        return {
            "error": f"не по чину: жетон «{GUILD_RANKS[rank]['name']}» "
            f"берёт заказы до CR {GUILD_RANKS[rank]['cr_max']:g}"
        }
    if owner != "pc":
        stew = _guild_steward(session=sess)
        wis = stew.state.config.abilities.get("wis", 10) if stew else 10
        now_gt = sess["gt"] if explicit and "gt" in sess else _gt()
        pr = random.Random(f"lie|{iid}|{now_gt}").randint(1, 20)
        pw = random.Random(f"insight|{iid}|{now_gt}").randint(1, 20)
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
        if me < them:
            st.inv_drop(wid, iid)
            st.flag_set(wid, "guild_mark|pc", "1")
            return {
                "error": "Распорядитель прищуривается: «Это не твой жетон». Его изымают, "
                "а тебе — чёрную метку.",
                "dice": dice,
            }
        return {"ok_stolen": True, "dice": dice}
    return None


def _guild_bid(*, session=None) -> str | None:
    """Guild building: best match by data (type outweighs name — 'guild storage' is not guild)."""
    sess = _S if session is None else session
    best, score = None, 0
    for bid in sorted(set((sess.get("cr2b") or {}).values())):
        info = _binfo(bid)
        sc = (
            (2 if "гильд" in info["kind"].lower() else 0)
            + (1 if "гильд" in info["name"].lower() else 0)
            - (1 if "склад" in (info["name"] + info["kind"]).lower() else 0)
        )
        if sc > score:
            best, score = bid, sc
    return best


def _guild_board(
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> list:
    """Guild board: contract for each uncleared lair. Reward per CR from guild purse."""
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    if not st.flag_get(wid, "guild_purse"):
        st.purse_add(wid, "guild", cfg_pb["guild_float"])
        st.flag_set(wid, "guild_purse")
    taken = {c.get("target") for c in st.contracts(wid, "active")}
    done = {c.get("target") for c in st.contracts(wid, "done")}
    out = []
    for l in _lairs(ctx=mctx):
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
                "reward": max(3, round(l["cr"] * cfg_pb["guild_reward_per_cr"])),
            }
        )
    from aidnd.server.play.engine.incidents import incident_jobs

    for j in incident_jobs():
        if j["lair"] not in taken:
            out.append(j)
    return out


def _guild_status(
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> dict:
    """Player rank (by badge in inventory), progress to next, mark."""
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    b = _pc_badge(ctx=mctx)
    closed = _guild_closed(ctx=mctx)
    if not b:
        return {
            "member": False,
            "closed": closed,
            "marked": bool(st.flag_get(wid, "guild_mark|pc")),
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
        "marked": bool(st.flag_get(wid, "guild_mark|pc")),
    }


def _derived_amount(item: dict, target: str) -> int:
    """Sum of an item's DERIVED effect (attack/defense) — only for graph items with attrs."""
    if not (item and item.get("attrs")):
        return 0
    from aidnd.items import derive_effects

    return sum(m["amount"] for m in derive_effects(item)["mods"] if m["target"] == target)


_ELEM_EN = {
    "special:огонь": ("fire", "огонь"),
    "special:мороз": ("cold", "мороз"),
    "special:кислота": ("acid", "кислота"),
    "special:разряд": ("lightning", "разряд"),
    "special:взрыв": ("thunder", "взрыв"),
}


def _weapon_elements(item: dict) -> list:
    """A weapon's derived elemental payloads → [{type(en for resist), amount, ru(label)}]."""
    if not (item and item.get("attrs")):
        return []
    from aidnd.items import derive_effects

    out = []
    for m in derive_effects(item)["mods"]:
        en = _ELEM_EN.get(m["target"])
        if en and m["amount"] > 0:
            out.append({"type": en[0], "amount": int(m["amount"]), "ru": en[1]})
    return out


def _pc_combatant(
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
):
    from aidnd.progression.state import effective_abilities, effective_max_hp

    explicit = _has_explicit(ctx, session, store, pb)
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    rows = [(r["item_id"], st.get_item(r["item_id"])) for r in st.inventory(wid, "pc")]
    weapons = [it for _i, it in rows if it and it["kind"] == "weapon"]
    weapon = max(weapons, key=lambda w: w["worth"], default=None)
    if weapon and weapon.get("attrs"):
        weapon = {**weapon, "bonus": _derived_amount(weapon, "attack")}
    hp = sess["pc_hp"] if explicit and sess.get("pc_hp") is not None else _pc_hp()
    max_hp = effective_max_hp(cfg_pb["pc_max_hp"], ctx=mctx)
    ab = effective_abilities(_PC_CAP.abilities, ctx=mctx)
    combatant = from_pc(ab, hp, max_hp, weapon=weapon)
    combatant.on_hit = _weapon_elements(weapon)
    combatant.ac += max(
        (_derived_amount(it, "defense") for _i, it in rows if it and it["kind"] == "armor"),
        default=0,
    )
    combatant.name = sess["pc_name"] if explicit and sess.get("pc_name") else _pc_name()
    return combatant


_TIER_QUALITY = {"poor": "crude", "modest": "plain", "comfortable": "fine", "wealthy": "exquisite"}


def _npc_gear_bonus(name: str, quality: str, target: str) -> int:
    """Resolve an NPC's persona-gear NAME to a derivation-graph node and read derived bonus."""
    from aidnd.items.graph import node_item, node_lookup

    nid = node_lookup(name or "")
    return _derived_amount(node_item(nid, quality), target) if nid else 0


def _npc_weapon(p) -> dict | None:
    """NPC weapon for combat — from persona."""
    w = ((p.persona or {}).get("gear") or {}).get("weapon")
    if not w:
        return None
    quality = _TIER_QUALITY.get(w.get("tier", "modest"), "plain")
    return {
        "name": w.get("name", ""),
        "quality": quality,
        "bonus": _npc_gear_bonus(w.get("name", ""), quality, "attack"),
    }


def _combatant_from_npc(pid, p):
    """Combatant from NPC: durability + weapon/armor from persona gear resolved to graph nodes."""
    c = from_npc(
        pid,
        p.name,
        {"abilities": p.state.config.abilities, "traits": p.state.config.traits},
        weapon=_npc_weapon(p),
    )
    gear = (p.persona or {}).get("gear") or {}
    c.ac += max(
        (
            _npc_gear_bonus(
                (gear.get(slot) or {}).get("name", ""),
                _TIER_QUALITY.get((gear.get(slot) or {}).get("tier", "modest"), "plain"),
                "defense",
            )
            for slot in ("armor", "garb")
        ),
        default=0,
    )
    return c


def _contract_on_death(
    pid: str,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> str | None:
    """dead-predicate: contracted enemy dead — current step closed."""
    explicit = _has_explicit(ctx, session, store, pb)
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    hit = _sift_maybe_close(ctx=mctx) if explicit else _sift_maybe_close()
    if hit:
        return hit
    for ct in st.contracts(wid, "active"):
        cur = _ct_cur(ct)
        if cur.get("kind") == "dead" and cur.get("target") == pid:
            return (
                _ct_advance(ct, "Дело сделано — его больше нет.", ctx=mctx)
                if explicit
                else _ct_advance(ct, "Дело сделано — его больше нет.")
            )
    return None


_EPITAPHS = (
    "Здесь и оборвалась дорога.",
    "Ни имени на камне, ни венка — только тишина.",
    "Так закончился этот путь, без песен и без могилы.",
    "Город переживёт и это. Тебя — нет.",
    "Дорога забрала своё.",
)


def _death(
    cause: str,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> dict:
    """PERMADEATH: user's world erased entirely, session discarded."""
    explicit = _has_explicit(ctx, session, store, pb)
    sess, st, _cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    now_gt = sess["gt"] if explicit and "gt" in sess else _gt()
    days = max(0, (now_gt - _GT0) // 1440)
    epitaph = _EPITAPHS[(now_gt // 137) % len(_EPITAPHS)]
    if wid == 1:
        st.flag_set(0, "dev_seed", str(int(st.flag_get(0, "dev_seed") or 1) + 1))
    st.destroy_world(wid)
    _SESS.pop(wid, None)
    return {
        "status": "lost",
        "narr": [cause],
        "death": {"text": epitaph, "days": int(days), "cause": cause},
    }


def _duel_wrapup(
    enc,
    cb,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> dict:
    """Outcome of skirmish with person: death is real, world saw, goods go to victor."""
    explicit = _has_explicit(ctx, session, store, pb)
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    status = enc.status()
    pid = cb["npc"]
    p = sess["people"].get(pid)
    if status == "lost":
        return _death(f"{p.name if p else 'Противник'} валит тебя наземь. Ты не встаёшь.", ctx=mctx)
    _gt_add(max(1, enc.round * cfg_pb["combat_round_s"] // 60))
    pc_u = enc.units.get("pc")
    out = {"status": status, "narr": []}
    if pc_u:
        _pc_hp(set_to=max(1, pc_u.hp))
    if status == "won" and p:
        st.flag_set(wid, f"dead|{pid}")
        for r in st.inventory(wid, pid):
            st.inv_move(wid, r["item_id"], "pc")
        cnp = st.purse_get(wid, pid)
        if cnp:
            st.purse_add(wid, pid, -cnp)
            st.purse_add(wid, "pc", cnp)
        wit = [w for w in _here(cb.get("loc"), sess["crof"]) if w != pid and w in sess["people"]]
        if wit:
            from aidnd.mind.event import Event
            from aidnd.mind.project import project_and_apply

            ev = Event(
                PLAYER, pid, 0.9, 0.7, 1.0, ["убийство", "насилие", "смерть"],
                zone=str(cb.get("loc")),
            )
            project_and_apply(ev, [sess["people"][w].state for w in wit], perceive=lambda w: 1.0)
        for w in wit:
            sess["people"][w].state.memory.add(
                f"чужак УБИЛ {p.name} у меня на глазах", _mt(), 0.95, about=[PLAYER, pid]
            )
            _npc_save(w)
        done = _contract_on_death(pid, ctx=mctx) if explicit else _contract_on_death(pid)
        sess["crof"].pop(pid, None)
        sess["people"].pop(pid, None)
        _pc_remember(f"убил {p.name}", 0.95, about=[pid])
        if wit:
            _wanted_add(cfg_pb["crime_murder"] + min(4, len(wit)), f"убил {p.name}")
        out["narr"].append(
            f"{p.name} мёртв. Его добро — твоё. Свидетелей: {len(wit)}."
            + (f" {done}" if done else "")
        )
    elif status == "lost" and p:
        take = _pc_coins(ctx=mctx) // cfg_pb["defeat_coin_cut"]
        if take:
            st.purse_add(wid, "pc", -take)
            st.purse_add(wid, pid, take)
        rel = p.state.rel(PLAYER)
        rel["affinity"] = min(rel["affinity"], -0.6)
        rel["anchored"] = True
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
    elif status == "parley" and p:
        gold = int((enc.parley_outcome or {}).get("gold") or 0)
        if gold > 0:
            paid = min(gold, _pc_coins(ctx=mctx))
            if paid > 0:
                st.purse_add(wid, "pc", -paid)
                st.purse_add(wid, pid, paid)
        rel = p.state.rel(PLAYER)
        rel["affinity"] = max(rel["affinity"] - 0.1, -0.4)
        p.state.memory.add(
            "мы сцепились, но договорились разойтись миром"
            + (f" (откуп {gold} зм)" if gold > 0 else ""),
            _mt(),
            0.7,
            about=[PLAYER],
        )
        _npc_save(pid)
        _pc_remember(f"договорился разойтись миром с {p.name}", 0.5, about=[pid])
        out["narr"].append(
            f"{p.name} опускает оружие — вы расходитесь миром"
            + (f" (ты отдал {gold} зм)." if gold > 0 else ".")
        )
    elif p:
        p.state.memory.add("чужак напал на меня и сбежал", _mt(), 0.8, about=[PLAYER])
        _npc_save(pid)
        out["narr"].append("Ты уходишь из драки. Позор переживёшь.")
    from aidnd.progression.combat_exec import on_combat_end_progression
    from aidnd.server.play.mechanics.party import party_combat_wrapup

    had_ally_death = any(u.side == "party" and u.id != "pc" and not u.alive for u in enc.units.values())
    out["narr"].extend(
        party_combat_wrapup(
            enc, 0, f"стычке с {p.name}" if p else "стычке", won=(status == "won"), ctx=mctx
        )
    )
    out["narr"].extend(
        on_combat_end_progression(enc, status, had_companion_death=had_ally_death, ctx=mctx)
    )
    _pc_save()
    sess["combat"] = None
    out["hp"] = _pc_hp()
    out["coins"] = _pc_coins(ctx=mctx)
    return out


def _droom_wrapup(
    enc,
    cb,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> dict:
    """Outcome of dungeon ROOM combat: no lair clear — only hp/time/modest loot."""
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    st_d = sess.get("dungeon") or {}
    lair = st_d.get("lair") or {}
    stt = enc.status()
    if stt == "lost":
        return _death(f"Тьма смыкается в {st_d.get('d', {}).get('name', 'подземелье')}.", ctx=mctx)
    _gt_add(max(1, enc.round * cfg_pb["combat_round_s"] // 60))
    pc_u = enc.units.get("pc")
    if pc_u:
        _pc_hp(set_to=max(1, pc_u.hp))
    out = {"status": stt, "narr": [], "hp": _pc_hp()}
    loot_coins = 0
    if stt == "won":
        coins = max(1, round(lair.get("cr", 1) * cfg_pb["loot_coin_per_cr"] * 0.3))
        loot_coins = coins
        total = st.purse_add(wid, "pc", coins)
        out["narr"].append(f"Комната отбита. С тел — {coins} зм (кошель: {total}).")
        out["coins"] = _pc_coins(ctx=mctx)
        if st_d.get("inc") and cb["droom"] == st_d["d"]["goal"]:
            from aidnd.server.play.engine.incidents import incident_resolve

            out["narr"] += incident_resolve(st_d["inc"], [])
            ct = next(
                (c for c in st.contracts(wid, "active") if c.get("target") == st_d["inc"]),
                None,
            )
            if ct:
                st.save_contract(
                    wid, ct["id"], "done", {k: v for k, v in ct.items() if k not in ("id", "status")}
                )
            out["coins"] = _pc_coins(ctx=mctx)
    elif stt == "parley":
        gold = int((enc.parley_outcome or {}).get("gold") or 0)
        if gold > 0:
            paid = min(gold, _pc_coins(ctx=mctx))
            if paid > 0:
                st.purse_add(wid, "pc", -paid)
        out["narr"].append(
            "Противники опускают оружие и отступают — проход свободен"
            + (f" (откуп {gold} зм)." if gold > 0 else ".")
        )
        out["coins"] = _pc_coins(ctx=mctx)
        if st_d.get("inc") and cb["droom"] == st_d["d"]["goal"]:
            from aidnd.server.play.engine.incidents import incident_resolve

            out["narr"] += incident_resolve(st_d["inc"], [])
            ct = next(
                (c for c in st.contracts(wid, "active") if c.get("target") == st_d["inc"]),
                None,
            )
            if ct:
                st.save_contract(
                    wid, ct["id"], "done", {k: v for k, v in ct.items() if k not in ("id", "status")}
                )
            _pc_remember("уладил дело миром без лишней крови", 0.7)
            out["coins"] = _pc_coins(ctx=mctx)
    else:
        out["narr"].append("Ты пятишься из комнаты — они не преследуют дальше своих стен.")
    from aidnd.progression.combat_exec import on_combat_end_progression
    from aidnd.server.play.mechanics.party import party_combat_wrapup

    had_ally_death = any(u.side == "party" and u.id != "pc" and not u.alive for u in enc.units.values())
    out["narr"].extend(
        party_combat_wrapup(
            enc,
            loot_coins,
            st_d.get("d", {}).get("name") or lair.get("name") or "подземелье",
            won=(stt in ("won", "parley")),
            ctx=mctx,
        )
    )
    out["narr"].extend(
        on_combat_end_progression(
            enc,
            stt,
            is_incident=bool(st_d.get("inc") and cb.get("droom") == st_d.get("d", {}).get("goal")),
            had_companion_death=had_ally_death,
            ctx=mctx,
        )
    )
    out["coins"] = _pc_coins(ctx=mctx)
    _pc_save()
    sess["combat"] = None
    return out


def _combat_wrapup(
    enc,
    cb,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> dict:
    """Combat outcome: loot/rewards/hp/consequences. Single path for victory/flight/defeat."""
    explicit = _has_explicit(ctx, session, store, pb)
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    if isinstance(cb, dict) and cb.get("npc"):
        return _duel_wrapup(enc, cb, ctx=mctx) if explicit else _duel_wrapup(enc, cb)
    if isinstance(cb, dict) and cb.get("droom") is not None:
        dng = sess.get("dungeon")
        if dng is not None and enc.status() in ("won", "parley"):
            dng["cleared"].add(cb["droom"])
            if enc.status() == "won":
                for pid in (dng.pop("fall_pending", {}) or {}).get(cb["droom"], []):
                    st.flag_set(wid, f"dead|{pid}")
                    _contract_on_death(pid, ctx=mctx) if explicit else _contract_on_death(pid)
                    (sess.get("crof") or {}).pop(pid, None)
                    (sess.get("people") or {}).pop(pid, None)
            else:
                (dng.get("fall_pending") or {}).pop(cb["droom"], None)
        if "lair" not in cb:
            return _droom_wrapup(enc, cb, ctx=mctx) if explicit else _droom_wrapup(enc, cb)
    l = cb["lair"] if isinstance(cb, dict) and "lair" in cb else cb
    status = enc.status()
    if status == "lost":
        return _death(f"Тьма смыкается в {l['name']}. Отсюда ты уже не выйдешь.", ctx=mctx)
    _gt_add(max(1, enc.round * cfg_pb["combat_round_s"] // 60))
    pc_u = enc.units.get("pc")
    out = {"status": status, "narr": []}
    if pc_u:
        _pc_hp(set_to=max(1, pc_u.hp))
    loot_coins = 0
    if status == "won":
        st.flag_set(wid, f"cleared|{l['id']}")
        coins = max(1, round(l["cr"] * cfg_pb["loot_coin_per_cr"]))
        loot_coins = coins
        total = st.purse_add(wid, "pc", coins)
        out["narr"].append(f"Логово зачищено. В остатках — {coins} зм (кошель: {total}).")
        if random.Random(f"loot|{l['id']}").random() < cfg_pb["loot_item_chance"]:
            it = _pool_draw(f"trophy|{l['id']}", tier="rare", holder="pc", ctx=mctx)
            if it:
                out["narr"].append(f"Среди костей — «{it['name']}»{_rar_tag(it)}.")
                if it.get("rarity") != "unique":
                    _pool_add_new(it, ctx=mctx)
        _merchant_restock(f"clearstock|{l['id']}", ctx=mctx)
        ct = next(
            (
                c
                for c in st.contracts(wid, "active")
                if c.get("kind") == "clear" and c.get("target") == l["id"]
            ),
            None,
        )
        if ct:
            reward = min(ct["reward"], st.purse_get(wid, "guild"))
            st.purse_add(wid, "guild", -reward)
            total = st.purse_add(wid, "pc", reward)
            st.save_contract(
                wid, ct["id"], "done", {k: v for k, v in ct.items() if k not in ("id", "status")}
            )
            out["narr"].append(f"Заказ гильдии закрыт: +{reward} зм (кошель: {total}).")
            b = _pc_badge(ctx=mctx)
            if b and b[2] == "pc":
                st.flag_set(wid, "guild_closed|pc", str(_guild_closed(ctx=mctx) + 1))
                up = _guild_promote(ctx=mctx)
                if up:
                    out["narr"].append(up)
        _pc_remember(f"зачистил {l['name']}", 0.7)
    elif status == "parley":
        gold = int((enc.parley_outcome or {}).get("gold") or 0)
        if gold > 0:
            paid = min(gold, _pc_coins(ctx=mctx))
            if paid > 0:
                st.purse_add(wid, "pc", -paid)
        st.flag_set(wid, f"cleared|{l['id']}")
        out["narr"].append(
            f"Переговоры удались: обитатели {l['name']} складывают оружие и уходят"
            + (f" (откуп {gold} зм)." if gold > 0 else ".")
        )
        ct = next(
            (
                c
                for c in st.contracts(wid, "active")
                if c.get("kind") == "clear" and c.get("target") == l["id"]
            ),
            None,
        )
        if ct:
            reward = min(ct["reward"], st.purse_get(wid, "guild"))
            st.purse_add(wid, "guild", -reward)
            total = st.purse_add(wid, "pc", reward)
            st.save_contract(
                wid, ct["id"], "done", {k: v for k, v in ct.items() if k not in ("id", "status")}
            )
            out["narr"].append(f"Заказ гильдии закрыт миром: +{reward} зм (кошель: {total}).")
            b = _pc_badge(ctx=mctx)
            if b and b[2] == "pc":
                st.flag_set(wid, "guild_closed|pc", str(_guild_closed(ctx=mctx) + 1))
                up = _guild_promote(ctx=mctx)
                if up:
                    out["narr"].append(up)
        _pc_remember(f"уладил дело в {l['name']} переговорами", 0.7)
    elif status == "lost":
        cut = _pc_coins(ctx=mctx) // cfg_pb["defeat_coin_cut"]
        if cut:
            st.purse_add(wid, "pc", -cut)
        out["narr"].append(
            "Тьма. Ты очнулся у городских ворот — жив, но растрёпан"
            + (f" и легче на {cut} зм." if cut else ".")
        )
        _pc_remember(f"был бит в {l['name']} — едва унёс ноги", 0.8)
    else:
        out["narr"].append("Ты уходишь из боя. Логово осталось за ними.")
        _pc_remember(f"отступил из {l['name']}", 0.5)
    from aidnd.progression.combat_exec import on_combat_end_progression
    from aidnd.server.play.mechanics.party import party_combat_wrapup

    had_ally_death = any(u.side == "party" and u.id != "pc" and not u.alive for u in enc.units.values())
    out["narr"].extend(
        party_combat_wrapup(enc, loot_coins, l["name"], won=(status in ("won", "parley")), ctx=mctx)
    )
    out["narr"].extend(
        on_combat_end_progression(
            enc, status, is_lair=True, had_companion_death=had_ally_death, ctx=mctx
        )
    )
    _pc_save()
    sess["combat"] = None
    out["hp"] = _pc_hp()
    out["coins"] = _pc_coins(ctx=mctx)
    return out


def _pc_combat_consumables(
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> list[dict]:
    """Consumables currently in the player's bag (for quick in-combat use)."""
    _sess, st, _cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    out = []
    for r in st.inventory(wid, "pc"):
        it = st.get_item(r["item_id"])
        if it and it.get("kind") == "consumable":
            out.append({"id": it["id"], "name": it["name"]})
    return out


@router.get("/api/play/combat")
def combat_state():
    from aidnd.progression.state import active_combat_skills

    cb = _S.get("combat")
    if not cb:
        return {"active": False}
    enc = cb["enc"]
    used_map = getattr(enc, "_used_skills", {}) or {}
    skills = [
        {**s, "used": int(used_map.get(s["id"], 0))}
        for s in active_combat_skills()
    ]
    return {
        "active": True,
        "combat": enc.view(),
        "head": cb.get("head") or {},
        "lair": cb.get("lair"),
        "hp": _pc_hp(),
        "coins": _pc_coins(),
        "consumables": _pc_combat_consumables(),
        "skills": skills,
    }


@router.post("/api/play/combat_act")
async def combat_act(request: Request):
    from aidnd.progression.combat_exec import (
        check_pc_survival_triggers,
        execute_combat_skill,
        flush_combat_skill_xp,
    )
    from aidnd.progression.state import (
        active_combat_skills,
        bump_counter,
        pop_toasts,
        unlock_achievement,
    )

    cb = _S.get("combat")
    if not cb:
        return {"error": "боя нет"}
    enc = cb["enc"]
    b = await request.json()
    cur = enc.current()
    err = None
    a = b.get("type")
    flags = getattr(enc, "_pc_flags", None)
    if flags is None:
        flags = enc._pc_flags = {}
    if cur and cur.id == "pc" and cur.incapacitated():
        enc._log(f"{cur.name} {'связан' if cur.status.get('bound') else 'спит'} — ход потерян.")
        enc.end_turn()
    elif cur and cur.id == "pc":
        if a == "move":
            err = enc.act_move(cur, int(b.get("x", cur.x)), int(b.get("y", cur.y)))
        elif a == "attack":
            had_adv = cur.status.get("advantage", 0) > 0
            tgt = enc.units.get(str(b.get("target")))
            err = enc.act_attack(cur, str(b.get("target")))
            if not err and had_adv and flags.get("feint_used") and tgt and not tgt.alive:
                unlock_achievement("ach_feint_finish")
        elif a == "heavy":
            err = enc.act_heavy(cur, str(b.get("target")))
            if not err and bump_counter("tactics", 1) >= 3:
                unlock_achievement("ach_tactician")
        elif a == "shove":
            err = enc.act_shove(cur, str(b.get("target")))
            if not err and bump_counter("tactics", 1) >= 3:
                unlock_achievement("ach_tactician")
        elif a == "feint":
            err = enc.act_feint(cur, str(b.get("target")))
            if not err:
                flags["feint_used"] = True
                if bump_counter("tactics", 1) >= 3:
                    unlock_achievement("ach_tactician")
        elif a == "aim":
            err = enc.act_aim(cur)
            if not err and bump_counter("tactics", 1) >= 3:
                unlock_achievement("ach_tactician")
        elif a == "skill":
            sid = str(b.get("skill") or "")
            tgt_id = b.get("target")
            err, _notes = execute_combat_skill(enc, sid, str(tgt_id) if tgt_id else None)
        elif a == "use_item":
            iid = str(b.get("item") or "")
            it = _store().get_item(iid) if iid else None
            in_bag = bool(
                it and any(r["item_id"] == iid for r in _store().inventory(_wid(), "pc"))
            )
            if not it or not in_bag:
                err = "нет такого предмета в сумке"
            elif it.get("kind") != "consumable":
                err = f"«{it['name']}» нельзя выпить в бою"
            elif enc.acted:
                err = "действие уже потрачено"
            else:
                _pc_hp(set_to=max(0, cur.hp))
                fx = _apply_consumable(it)
                _store().inv_move(_wid(), iid, "used")
                _pc_save()
                flags["used_potion"] = True
                err = enc.act_use_consumable(cur, it["name"], fx)
        elif a == "parley":
            try:
                gold = max(0, int(b.get("gold") or 0))
            except (TypeError, ValueError):
                gold = 0
            if gold > _pc_coins():
                err = f"в кошеле нет {gold} зм"
            else:
                err = enc.act_parley(cur, offer_gold=gold)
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
                    "move {x,y}, attack|heavy|shove|feint {target}, aim, skill {skill,target?}, "
                    "use_item {item}, parley {gold?}, dodge, flee, end"
                ),
            }
        if err:
            used_map = getattr(enc, "_used_skills", {}) or {}
            return {
                "combat": enc.view(),
                "error": err,
                "consumables": _pc_combat_consumables(),
                "skills": [{**s, "used": int(used_map.get(s["id"], 0))} for s in active_combat_skills()],
                "coins": _pc_coins(),
            }
        if a in ("attack", "heavy", "shove", "feint", "use_item", "parley", "dodge", "flee") or (
            a == "skill" and enc.acted
        ):
            if enc.status() == "active":
                enc.end_turn()
    guard = 0
    while guard < 80:
        if enc.foes_cleared() and enc.next_wave():
            continue
        if enc.status() != "active":
            break
        c = enc.current()
        if c is None or c.id == "pc":
            break
        enc.ai_turn(c)
        check_pc_survival_triggers(enc)
        guard += 1
    flush_combat_skill_xp(enc)
    if enc.status() != "active":
        over = _combat_wrapup(enc, cb)
        return {"combat": enc.view(), "over": over, "toasts": pop_toasts(), "gt": _gt()}
    pc_u = enc.units.get("pc")
    if pc_u:
        _pc_hp(set_to=max(0, pc_u.hp))
    used_map = getattr(enc, "_used_skills", {}) or {}
    return {
        "combat": enc.view(),
        "hp": _pc_hp(),
        "coins": _pc_coins(),
        "consumables": _pc_combat_consumables(),
        "skills": [{**s, "used": int(used_map.get(s["id"], 0))} for s in active_combat_skills()],
        "toasts": pop_toasts(),
        "gt": _gt(),
    }


def _npc_delves(
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> list:
    """Morning sorties: pair of brave idle NPCs take top board contract and go to combat."""
    explicit = _has_explicit(ctx, session, store, pb)
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    people = sess.get("people") or {}
    jobs = _guild_board(ctx=mctx)
    now_gt = sess["gt"] if explicit and "gt" in sess else _gt()
    if not jobs or random.Random(f"delve|{now_gt // 1440}").random() > cfg_pb["npc_delve_chance"]:
        return []
    day = now_gt // 1440
    rng = random.Random(f"delveparty|{day}")
    brave = [
        (pid, p)
        for pid, p in sorted(people.items())
        if not p.work and p.state.config.traits.get("bravery", 0) >= cfg_pb["npc_brave_min"]
    ]
    if not brave:
        return []
    brave.sort(key=lambda pp: (0 if pp[1].role in cfg_pb["fighter_roles"] else 1, rng.random()))
    duo = brave[: rng.randint(2, 3)]
    lair_by_id = {x["id"]: x for x in _lairs(ctx=mctx)}
    job = next((j for j in jobs if j.get("lair") in lair_by_id), None)
    if not job:
        return []
    l = lair_by_id[job["lair"]]
    party = [_combatant_from_npc(pid, p) for pid, p in duo]
    lseed = l["id"].split(":")[1]
    wv = dungeon.waves(l["cr"] + 0.01, l["env"], seed=lseed, n=cfg_pb["dungeon_waves"])
    obs = dungeon.obstacles(12, 9, l["env"], seed=lseed)
    r = resolve(party, wv[0], seed=f"npcdelve|{day}", obstacles=obs, waves=wv[1:])
    fallen_ids = {u["id"] for u in r.get("fallen") or []}
    for fpid in fallen_ids:
        st.flag_set(wid, f"dead|{fpid}")
        _contract_on_death(fpid, ctx=mctx) if explicit else _contract_on_death(fpid)
        (sess.get("crof") or {}).pop(fpid, None)
        (sess.get("people") or {}).pop(fpid, None)
    survivors = [(pid, p) for pid, p in duo if pid not in fallen_ids]
    names = " и ".join(p.name for _pid, p in duo)
    if r["status"] == "won":
        st.flag_set(wid, f"cleared|{l['id']}")
        from aidnd.server.play.engine import deeds as _deeds

        _deeds.record("guild", "clear", obj=l["name"], place=l["name"])
        payout = min(int(job.get("reward") or 0), st.purse_get(wid, "guild"))
        if payout > 0 and survivors:
            st.purse_add(wid, "guild", -payout)
            share = max(1, payout // len(survivors))
        else:
            share = 0
        for pid, p in survivors:
            if share:
                st.purse_add(wid, pid, share)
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
