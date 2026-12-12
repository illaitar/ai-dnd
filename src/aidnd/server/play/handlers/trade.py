"""Trade domain (/offer /sell /wares /buy /askkey) — split from world.py. NPC's price appraisal, haggling, key rental.

Key functions
-------------
askkey(request) -> dict : Request an NPC's key (gated by affinity/trust).
offer(request) -> dict : Get NPC's item price estimate (asymmetric knowledge).
sell(request) -> dict : Sell item to merchant and receive coins.
wares(npc) -> dict : List merchant's wares with prices from their viewpoint.
buy(request) -> dict : Purchase item from merchant if player has coins.
"""

from __future__ import annotations

from fastapi import Request

from aidnd.items import rarity_price
from aidnd.server.play.engine.core import (
    PB,
    PLAYER,
    _gt,
    _gt_add,
    _mt,
    _npc_save,
    _pc_remember,
    _spurns,
    _store,
    _wid,
    router,
)
from aidnd.server.play.engine.resolve import _voice
from aidnd.server.play.engine.world import _play
from aidnd.server.play.mechanics.items import (
    _ROLE_NODE,
    _item_card,
    _materialize_npc,
    _npc_cap,
    _npc_sees,
    _pc_coins,
)


def _merchant(people, npc):
    p = people.get(npc)
    return p if (p and p.role in _ROLE_NODE) else None


def _trade_buy_mult() -> float:
    from aidnd.progression.scaling import rank_pct
    from aidnd.progression.state import has_skill, load_prog, skill_rank

    prog = load_prog()
    if has_skill(prog, "dip_sharp_bargain"):
        disc = min(0.35, 0.12 + rank_pct(skill_rank(prog, "dip_sharp_bargain")) / 400.0)
        return 1.0 - disc
    return 1.0


def _trade_sell_mult() -> float:
    from aidnd.progression.scaling import rank_pct
    from aidnd.progression.state import has_skill, load_prog, skill_rank

    prog = load_prog()
    mult = 1.0
    if has_skill(prog, "dip_sharp_bargain"):
        mult += min(0.35, 0.12 + rank_pct(skill_rank(prog, "dip_sharp_bargain")) / 400.0)
    if has_skill(prog, "rog_black_market"):
        mult += min(0.35, 0.18 + rank_pct(skill_rank(prog, "rog_black_market")) / 400.0)
    return mult


def _wares_price(it: dict, seen: dict, rel: dict, greed: float) -> int:
    """Sell-price arithmetic — shared by wares() and dialogue's price_line so the two paths
    literally cannot drift apart (the merchant's spoken prices == what /wares actually charges)."""
    return max(
        1,
        round(
            rarity_price(seen["worth"], it.get("rarity", "common"))
            * (PB["buy_base"] + PB["buy_greed"] * greed + PB["buy_aff"] * rel.get("affinity", 0))
            * _trade_buy_mult()
        ),
    )


@router.post("/api/play/askkey")
async def askkey(request: Request):
    """Request an NPC's key. Requires NPC present at current location."""
    import anyio

    from aidnd.server.play.engine.core import _here_settled

    b = await request.json()

    def _run():
        _city, people, crof, _cr2b, loc = _play()
        npc = b.get("npc")
        if npc not in people or npc not in _here_settled(loc, crof):
            return {"error": "нет такого рядом"}
        p = people[npc]
        if _spurns(p):
            return {"error": f"{p.name} не желает иметь с тобой дела"}
        _materialize_npc(npc, "visible")
        want = str(b.get("key") or "").strip()
        keys = [
            (_store().get_item(r["item_id"]), r["item_id"]) for r in _store().inventory(_wid(), npc)
        ]
        keys = [
            (it, iid)
            for it, iid in keys
            if it and it["kind"] == "key" and (not want or it["name"] == want)
        ]
        if not keys:
            return {"error": f"у {p.name} нет такого ключа при себе"}
        rel = p.state.relationships.get(PLAYER, {"affinity": 0.0, "trust": 0.0, "fear": 0.0})
        tr = p.state.config.traits
        bar = (
            PB["askkey_base"]
            + PB["askkey_greed"] * tr.get("greed", 0.5)
            + PB["askkey_honesty"] * tr.get("honesty", 0.5)
        )
        if rel.get("affinity", 0) + rel.get("trust", 0) < bar:
            line = _voice(p, rel, "reply", "Одолжи мне свой ключ.")
            p.state.memory.add(
                "незнакомец просил у меня ключ — я не дал(а)", _mt(), 0.5, about=[PLAYER]
            )
            _npc_save(npc)
            return {"given": False, "line": line}
        it, iid = keys[0]
        _store().inv_move(_wid(), iid, "pc")
        p.state.memory.add(f"я доверил(а) игроку свой ключ «{it['name']}»", _mt(), 0.6, about=[PLAYER])
        _pc_remember(f"{p.name} доверил(а) мне ключ «{it['name']}»", 0.5, about=[npc])
        _npc_save(npc)
        return {
            "given": True,
            "item": _item_card(it, set()),
            "line": _voice(p, rel, "reply", "Спасибо, что доверяешь мне ключ."),
        }

    return await anyio.to_thread.run_sync(_run)


@router.post("/api/play/offer")
async def offer(request: Request):
    """Offer an item to a present merchant."""
    import anyio

    from aidnd.server.play.engine.core import _here_settled

    b = await request.json()

    def _run():
        _city, people, crof, _cr2b, loc = _play()
        npc, iid = b.get("npc"), b.get("item")
        p = _merchant(people, npc)
        if not p or npc not in _here_settled(loc, crof):
            return {"error": "торговца нет рядом"}
        if _spurns(p):
            return {"error": f"{p.name} не желает иметь с тобой дела"}
        it = _store().get_item(iid)
        if not it or not any(r["item_id"] == iid for r in _store().inventory(_wid(), "pc")):
            return {"error": "у тебя нет этого"}
        _materialize_npc(npc, "pockets")
        seen = _npc_sees(it, _npc_cap(p), npc)
        rel = p.state.relationships.get(PLAYER, {"affinity": 0.0})
        greed = p.state.config.traits.get("greed", 0.5)
        price = max(
            0,
            round(
                rarity_price(seen["worth"], it.get("rarity", "common"))
                * (PB["sell_base"] + PB["sell_aff"] * rel.get("affinity", 0) + PB["sell_greed"] * greed)
                * _trade_sell_mult()
            ),
        )
        price = min(price, _store().purse_get(_wid(), npc))
        line = _voice(
            p,
            rel,
            "reply",
            f"(Я предлагаю тебе купить у меня «{it['name']}». Ты осмотрел вещь и даёшь {price} зм — "
            f"назови эту цену вслух по-своему.)",
        )
        return {"price": price, "line": line, "sees_worth": seen["worth"], "gt": _gt()}

    return await anyio.to_thread.run_sync(_run)


@router.post("/api/play/sell")
async def sell(request: Request):
    from aidnd.server.play.engine.core import _here_settled

    _city, people, crof, _cr2b, loc = _play()
    b = await request.json()
    npc, iid = b.get("npc"), b.get("item")
    p = _merchant(people, npc)
    it = _store().get_item(iid)
    if (
        not p
        or npc not in _here_settled(loc, crof)
        or not it
        or not any(r["item_id"] == iid for r in _store().inventory(_wid(), "pc"))
    ):
        return {"error": "сделки не будет"}
    if _spurns(p):
        return {"error": f"{p.name} не желает иметь с тобой дела"}

    _materialize_npc(npc, "pockets")
    seen = _npc_sees(it, _npc_cap(p), npc)
    rel = p.state.relationships.get(PLAYER, {"affinity": 0.0})
    greed = p.state.config.traits.get("greed", 0.5)
    price = max(
        0,
        round(
            rarity_price(seen["worth"], it.get("rarity", "common"))
            * (PB["sell_base"] + PB["sell_aff"] * rel.get("affinity", 0) + PB["sell_greed"] * greed)
            * _trade_sell_mult()
        ),
    )
    price = min(price, _store().purse_get(_wid(), npc))
    if price <= 0:
        return {"error": f"у {p.name} нет монет заплатить за это"}
    _store().inv_move(_wid(), iid, npc)
    _store().purse_add(_wid(), npc, -price)
    coins = _store().purse_add(_wid(), "pc", price)
    _gt_add(PB["trade_min"])
    from aidnd.progression.state import has_skill, load_prog, record_skill_use

    prog = load_prog()
    if has_skill(prog, "dip_sharp_bargain"):
        record_skill_use("dip_sharp_bargain", 10)
    if has_skill(prog, "rog_black_market"):
        record_skill_use("rog_black_market", 10)
    p.state.memory.add(
        f"купил(а) у игрока «{it['name']}» за {price} зм", _mt(), 0.4, about=[PLAYER]
    )
    _pc_remember(f"продал {p.name} «{it['name']}» за {price} зм", 0.4, about=[npc])
    _npc_save(npc)
    return {"sold": True, "price": price, "coins": coins, "gt": _gt()}


@router.get("/api/play/wares")
def wares(npc: str):
    """What the merchant will sell (their materialized inventory, excluding keys) + prices."""
    from aidnd.server.play.engine.core import _here_settled

    _city, people, crof, _cr2b, loc = _play()
    p = _merchant(people, npc)
    if not p or npc not in _here_settled(loc, crof):
        return {"error": "торговца нет рядом"}
    if _spurns(p):
        return {"error": f"{p.name} не желает иметь с тобой дела"}
    _materialize_npc(npc, "visible")
    _materialize_npc(npc, "pockets")
    rel = p.state.relationships.get(PLAYER, {"affinity": 0.0})
    greed = p.state.config.traits.get("greed", 0.5)
    out = []
    for r in _store().inventory(_wid(), npc):
        it = _store().get_item(r["item_id"])
        if not it or it["kind"] in ("key", "valuable"):
            continue  # keys and PERSONAL valuables are not for sale (those — steal)
        seen = _npc_sees(it, _npc_cap(p), npc)
        price = _wares_price(it, seen, rel, greed)
        out.append({**_item_card(it, set()), "price": price})
    return {"items": out, "coins": _pc_coins()}


@router.post("/api/play/buy")
async def buy(request: Request):
    from aidnd.server.play.engine.core import _here_settled

    _city, people, crof, _cr2b, loc = _play()
    b = await request.json()
    npc, iid = b.get("npc"), b.get("item")
    p = _merchant(people, npc)
    it = _store().get_item(iid)
    if (
        not p
        or npc not in _here_settled(loc, crof)
        or not it
        or not any(r["item_id"] == iid for r in _store().inventory(_wid(), npc))
    ):
        return {"error": "у него этого нет"}
    if it["kind"] in ("key", "valuable"):
        return {"error": f"{p.name} не продаёт «{it['name']}»"}
    if _spurns(p):
        return {"error": f"{p.name} не желает иметь с тобой дела"}

    rel = p.state.relationships.get(PLAYER, {"affinity": 0.0})
    greed = p.state.config.traits.get("greed", 0.5)
    seen = _npc_sees(it, _npc_cap(p), npc)
    price = _wares_price(it, seen, rel, greed)
    if _pc_coins() < price:
        return {"error": f"не хватает монет (нужно {price})"}
    _store().inv_move(_wid(), iid, "pc")
    coins = _store().purse_add(_wid(), "pc", -price)
    _store().purse_add(_wid(), npc, price)
    _gt_add(PB["trade_min"])
    from aidnd.progression.state import has_skill, load_prog, record_skill_use

    if has_skill(load_prog(), "dip_sharp_bargain"):
        record_skill_use("dip_sharp_bargain", 10)
    p.state.memory.add(f"продал(а) игроку «{it['name']}» за {price} зм", _mt(), 0.4, about=[PLAYER])
    _pc_remember(f"купил у {p.name} «{it['name']}» за {price} зм", 0.4, about=[npc])
    _npc_save(npc)
    return {
        "bought": True,
        "item": _item_card(it, set()),
        "price": price,
        "coins": coins,
        "gt": _gt(),
    }
