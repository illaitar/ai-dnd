"""Live D&D party companions — recruitment, following, combat participation, and consequences.

Terms are derived purely from each NPC's mind traits and relationship with the player
(no hardcoded party caps or scripted companions):
- Friends (high affinity/trust) join freely.
- Neutral/mercenary townsfolk ask for an upfront fee and loot share proportional to greed/bravery.
- Hostile, frightened, or timid NPCs refuse honestly.
- In combat, companions fight on side="party" with personality-driven AI and suffer real death.
"""

from __future__ import annotations

import json

from fastapi import Request

from aidnd.server.play.engine.core import (
    _S,
    PB,
    PLAYER,
    _emo,
    _gt,
    _gt_add,
    _here_settled,
    _mt,
    _npc_save,
    _pc_remember,
    _portrait_url,
    _store,
    _wid,
    router,
)
from aidnd.server.play.mechanics.combat import (
    _combatant_from_npc,
    _contract_on_death,
)
from aidnd.server.play.mechanics.context import MechanicsContext, resolve_ctx
from aidnd.server.play.mechanics.items import _materialize_npc, _pc_coins

_PARTY_FLAG = "party|pc"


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


def _party_raw(
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> list[dict]:
    """Load persisted party list, pruning any dead or missing NPCs."""
    sess, st, _cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    raw = st.flag_get(wid, _PARTY_FLAG)
    if not raw:
        return []
    try:
        rows = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(rows, list):
        return []
    people = sess.get("people") or {}
    clean = [
        r
        for r in rows
        if isinstance(r, dict)
        and r.get("pid") in people
        and not st.flag_get(wid, f"dead|{r['pid']}")
    ]
    if len(clean) != len(rows):
        st.flag_set(wid, _PARTY_FLAG, json.dumps(clean, ensure_ascii=False))
    return clean


def _party_save(
    rows: list[dict],
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> None:
    _sess, st, _cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    st.flag_set(wid, _PARTY_FLAG, json.dumps(rows, ensure_ascii=False))


def party_ids(
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> list[str]:
    return [r["pid"] for r in _party_raw(ctx=ctx, session=session, store=store, pb=pb)]


def recruit_terms(p) -> dict:
    """Derive recruitment willingness, upfront fee, and loot share from NPC mind state."""
    traits = getattr(p.state.config, "traits", None) or {}
    bravery = float(traits.get("bravery", 0.5))
    greed = float(traits.get("greed", 0.5))
    rel = p.state.relationships.get(PLAYER) or {"affinity": 0.0, "trust": 0.0, "fear": 0.0}
    aff = float(rel.get("affinity", 0.0))
    trust = float(rel.get("trust", 0.0))
    fear = float(rel.get("fear", 0.0))

    if aff < -0.25 or fear >= 0.45:
        return {
            "willing": False,
            "fee": 0,
            "cut_pct": 0,
            "reason": "не пойдёт с тобой — нет доверия",
        }
    if bravery < 0.25 and aff < 0.35:
        return {
            "willing": False,
            "fee": 0,
            "cut_pct": 0,
            "reason": "не боец — боится лезть в пекло",
        }
    if aff >= 0.30 or trust >= 0.35:
        return {
            "willing": True,
            "fee": 0,
            "cut_pct": 0,
            "reason": "пойдёт с тобой по дружбе — без платы",
        }
    fee = max(3, round(4 + greed * 10 + bravery * 4))
    if aff >= 0.15:
        fee = max(0, fee - 4)
    if p.work and aff < 0.40:
        fee += 3
    cut_pct = max(10, min(35, round(10 + greed * 25)))
    from aidnd.progression.scaling import rank_bonus
    from aidnd.progression.state import has_skill, load_prog, skill_rank

    prog = load_prog()
    if has_skill(prog, "dip_hire_discount"):
        r = skill_rank(prog, "dip_hire_discount")
        fee = max(0, fee - (3 + rank_bonus(r, 2)))
        cut_pct = max(5, cut_pct - (5 + rank_bonus(r, 2) * 2))
    return {
        "willing": True,
        "fee": fee,
        "cut_pct": cut_pct,
        "reason": f"наём: {fee} зм вперёд и {cut_pct}% доли с добычи",
    }


def party_view(
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> list[dict]:
    sess, st, cfg_pb, _wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    people = sess.get("people") or {}
    out = []
    for r in _party_raw(ctx=mctx):
        pid = r["pid"]
        p = people.get(pid)
        if not p:
            continue
        c = _combatant_from_npc(pid, p)
        out.append(
            {
                "id": pid,
                "name": p.name,
                "role": p.role,
                "portrait": _portrait_url(p, _emo(p.state)),
                "hp": c.hp,
                "max_hp": c.max_hp,
                "ac": c.ac,
                "cut_pct": int(r.get("cut_pct", 0)),
                "bravery": round(c.bravery, 2),
            }
        )
    return out


def party_combatants(
    *,
    exclude: set[str] | None = None,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> list:
    """Build Combatant objects (side='party') for all recruited living companions."""
    sess, st, cfg_pb, _wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    people = sess.get("people") or {}
    skip = exclude or set()
    units = []
    for r in _party_raw(ctx=mctx):
        pid = r["pid"]
        if pid in skip or pid not in people:
            continue
        _materialize_npc(pid, "visible", ctx=mctx)
        c = _combatant_from_npc(pid, people[pid])
        c.side = "party"
        units.append(c)
    return units


def party_follow(
    dest,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> None:
    """Keep recruited companions physically at the player's node during travel."""
    sess, st, cfg_pb, _wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    crof = sess.get("crof")
    if crof is None:
        return
    for pid in party_ids(ctx=mctx):
        crof[pid] = dest


def party_remove(
    pid: str,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> bool:
    sess, st, cfg_pb, _wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    rows = _party_raw(ctx=mctx)
    kept = [r for r in rows if r["pid"] != pid]
    if len(kept) == len(rows):
        return False
    _party_save(kept, ctx=mctx)
    return True


def party_combat_wrapup(
    enc,
    loot_coins: int,
    place_name: str,
    *,
    won: bool,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> list[str]:
    """Apply real post-combat companion outcomes: death, flight, shared-battle bonds, loot share."""
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    rows = _party_raw(ctx=mctx)
    if not rows:
        return []
    by_pid = {r["pid"]: r for r in rows}
    people = sess.get("people") or {}
    narr: list[str] = []
    remaining = list(rows)
    total_cut = 0

    for u in enc.units.values():
        if u.side != "party" or u.id == "pc" or u.id not in by_pid:
            continue
        pid = u.id
        p = people.get(pid)
        if not u.alive:
            st.flag_set(wid, f"dead|{pid}")
            _contract_on_death(pid, ctx=mctx)
            (sess.get("crof") or {}).pop(pid, None)
            people.pop(pid, None)
            remaining = [r for r in remaining if r["pid"] != pid]
            _pc_remember(f"спутник {u.name} пал рядом со мной в {place_name}", 0.95, about=[pid])
            narr.append(f"{u.name} пал в бою. Отряд стал меньше.")
            continue
        if not p:
            continue
        rel = p.state.relationships.setdefault(
            PLAYER, {"affinity": 0.0, "trust": 0.0, "fear": 0.0, "anchored": False}
        )
        if u.fled:
            rel["trust"] = max(0.0, float(rel.get("trust", 0.0)) - 0.08)
            p.state.memory.add(f"я дрогнул и сбежал из боя в {place_name}", _mt(), 0.75, about=[PLAYER])
            _npc_save(pid)
            narr.append(f"{u.name} отступил в разгар схватки, но уцелел.")
            continue
        rel["affinity"] = min(1.0, float(rel.get("affinity", 0.0)) + (0.08 if won else 0.04))
        rel["trust"] = min(1.0, float(rel.get("trust", 0.0)) + (0.10 if won else 0.05))
        rel["anchored"] = True
        p.state.memory.add(
            f"сражались плечом к плечу со Странником в {place_name}",
            _mt(),
            0.8,
            about=[PLAYER],
        )
        cut_pct = int(by_pid[pid].get("cut_pct", 0))
        if won and loot_coins > 0 and cut_pct > 0:
            avail = max(0, loot_coins - total_cut)
            share = min(avail, max(1, round(loot_coins * cut_pct / 100)))
            if share > 0 and _pc_coins(ctx=mctx) >= share:
                st.purse_add(wid, "pc", -share)
                st.purse_add(wid, pid, share)
                total_cut += share
        _npc_save(pid)

    if total_cut > 0:
        narr.append(f"Доля спутников из добычи: {total_cut} зм.")
    if len(remaining) != len(rows):
        _party_save(remaining, ctx=mctx)
    return narr


@router.get("/api/play/party")
def get_party():
    from aidnd.server.play.engine.world import _play

    _play()
    return {"party": party_view(), "coins": _pc_coins()}


@router.post("/api/play/recruit")
async def recruit_companion(request: Request):
    from aidnd.server.play.engine.world import _play

    _city, people, crof, _cr2b, loc = _play()
    if _S.get("combat"):
        return {"error": "сначала закончи бой"}
    if _S.get("dungeon"):
        return {"error": "позвать спутника можно только в городе"}
    b = await request.json()
    pid = str(b.get("npc") or "")
    if pid not in people or pid not in _here_settled(loc, crof):
        return {"error": "этого человека нет рядом"}
    rows = _party_raw()
    if any(r["pid"] == pid for r in rows):
        return {"error": f"{people[pid].name} уже в твоём отряде", "party": party_view()}
    p = people[pid]
    terms = recruit_terms(p)
    if not terms["willing"]:
        return {"refused": True, "reason": terms["reason"], "party": party_view()}
    fee = int(terms["fee"])
    if fee > _pc_coins():
        return {"error": f"не хватает монет — {p.name} просит {fee} зм вперёд"}
    if fee > 0:
        _store().purse_add(_wid(), "pc", -fee)
        _store().purse_add(_wid(), pid, fee)
    rows.append({"pid": pid, "fee": fee, "cut_pct": int(terms["cut_pct"]), "joined_gt": _gt()})
    _party_save(rows)
    crof[pid] = loc
    _gt_add(PB["talk_min"])
    p.state.memory.add(
        "согласился идти в отряде со Странником"
        + (f" за {fee} зм и {terms['cut_pct']}% доли" if fee or terms["cut_pct"] else " по дружбе"),
        _mt(),
        0.75,
        about=[PLAYER],
    )
    _npc_save(pid)
    _pc_remember(f"{p.name} присоединился к моему отряду", 0.65, about=[pid])
    from aidnd.progression.state import (
        has_skill,
        load_prog,
        pop_toasts,
        record_skill_use,
        unlock_achievement,
    )

    ach_narr = unlock_achievement("ach_first_ally")
    if len(rows) >= 2:
        ach_narr.extend(unlock_achievement("ach_full_band"))
    if has_skill(load_prog(), "dip_hire_discount"):
        ach_narr.extend(record_skill_use("dip_hire_discount", 15))
    tail = (
        f" (уплачено {fee} зм, доля {terms['cut_pct']}%)."
        if fee
        else (f" (доля {terms['cut_pct']}%)." if terms["cut_pct"] else " — по дружбе, без платы.")
    )
    return {
        "recruited": True,
        "npc": pid,
        "party": party_view(),
        "coins": _pc_coins(),
        "gt": _gt(),
        "toasts": pop_toasts(),
        "narr": [f"{p.name} примыкает к тебе{tail}", *ach_narr],
    }


@router.post("/api/play/dismiss")
async def dismiss_companion(request: Request):
    from aidnd.server.play.engine.world import _play

    _city, people, crof, _cr2b, loc = _play()
    if _S.get("combat"):
        return {"error": "нельзя распустить отряд посреди боя"}
    if _S.get("dungeon"):
        return {"error": "выберись из подземелья, прежде чем расставаться"}
    pid = str((await request.json()).get("npc") or "")
    if not party_remove(pid):
        return {"error": "этого спутника нет в отряде"}
    p = people.get(pid)
    if p:
        crof[pid] = loc
        p.state.memory.add("Странник отпустил меня из отряда", _mt(), 0.5, about=[PLAYER])
        _npc_save(pid)
        _pc_remember(f"отпустил {p.name} из отряда", 0.4, about=[pid])
        nm = p.name
    else:
        nm = "Спутник"
    return {"dismissed": True, "party": party_view(), "narr": [f"{nm} покидает твой отряд."]}
