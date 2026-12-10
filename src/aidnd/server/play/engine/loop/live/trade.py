"""Emergent NPC↔NPC market visibility and multi-round haggling during live ticks.

Key functions
-------------
_gname(it) -> str : Clean display name of an inventory item.
_seller_good(pid) -> tuple | None : Best sellable good an NPC carries.
_market_view(order, people, lv) -> list : Co-present goods offered for sale (decision ctx).
_npc_trade_step(people, order, decisions, lv, feed) -> None : Open, advance, and settle NPC↔NPC deals.
"""

from __future__ import annotations

import random

from aidnd.server.play.engine.core import PB


def _w():
    """Facade hook so tests monkeypatching engine.world._store/_wid/_display keep working."""
    from aidnd.server.play.engine import world

    return world


def _gname(it) -> str:
    nm = it.get("name")
    return nm if isinstance(nm, str) else (nm.get("item", "вещь") if isinstance(nm, dict) else str(nm))


def _seller_good(pid):
    """The best sellable good an NPC carries (store inventory), or None."""
    wmod = _w()
    store, wid = wmod._store(), wmod._wid()
    rows = [(r["item_id"], store.get_item(r["item_id"])) for r in store.inventory(wid, pid)]
    goods = [(i, it) for i, it in rows if it and it.get("kind") not in ("key", "coin", "document")]
    return max(goods, key=lambda x: x[1].get("worth", 1)) if goods else None


def _market_view(order, people, lv) -> list:
    """What co-present NPCs offer for sale — fed into buyers' decisions so the mind can CHOOSE to buy."""
    out = []
    for pid in order:
        if pid not in people:
            continue
        good = _seller_good(pid)
        if not good:
            continue
        _iid, it = good
        out.append({"pid": pid, "name": lv.get("names", {}).get(pid, pid),
                    "good": _gname(it), "price": max(1, int(it.get("worth", 1)))})
    return out


def _npc_trade_step(people, order, decisions, lv, feed) -> None:
    """Emergent NPC↔NPC trade + haggle (spec: 2026-07-12-npc-trade-haggle-design)."""
    from aidnd.server.play.mechanics.haggle import (
        concession,
        deal_corridor,
        haggle_tick,
        open_deal,
        settle,
    )

    wmod = _w()
    haggles = lv.setdefault("haggle", {})
    present, store, wid = set(order), wmod._store(), wmod._wid()
    names = lv.get("names", {})
    name2pid = {str(names.get(p, p)).lower(): p for p in order}

    def _resolve(nm):
        s = str(nm or "").strip().lower()
        if not s:
            return None
        return name2pid.get(s) or next((p for lbl, p in name2pid.items() if s in lbl or lbl in s), None)

    in_deal = {d["buyer"] for d in haggles.values()} | {d["seller"] for d in haggles.values()}
    for buyer in order:
        if buyer in in_deal or buyer not in people:
            continue
        for a in (decisions.get(buyer) or {}).get("actions") or []:
            if not (isinstance(a, dict) and a.get("tool") == "buy"):
                continue
            seller = _resolve(a.get("seller"))
            if not seller or seller == buyer or seller in in_deal or seller not in people:
                continue
            good = _seller_good(seller)
            if not good:
                continue
            iid, it = good
            stb, sts = people[buyer].state, people[seller].state
            coins = store.purse_get(wid, buyer)
            aff_sb = ((getattr(sts, "relationships", None) or {}).get(buyer) or {}).get("affinity", 0.0)
            cor = deal_corridor(it.get("worth", 1), sts.needs, sts.config.traits,
                                stb.needs, stb.config.traits, PB["haggle_wants_chosen"],
                                affinity=aff_sb)
            if not cor or coins < cor[0]:
                continue
            deal = open_deal(cor[0], cor[1], PB["haggle_patience"])
            deal.update({"buyer": buyer, "seller": seller, "item_id": iid, "good": _gname(it),
                         "s_conc": concession(sts.needs, sts.config.traits, "seller",
                                              PB["haggle_s_base"], PB["haggle_b_base"]),
                         "b_conc": concession(stb.needs, stb.config.traits, "buyer",
                                              PB["haggle_s_base"], PB["haggle_b_base"])})
            haggles[f"{buyer}|{seller}|{iid}"] = deal
            in_deal.update((buyer, seller))
            break

    for buyer in order:
        if buyer in in_deal or buyer not in people:
            continue
        stb = people[buyer].state
        ag = (stb.agendas[0].summary if stb.agendas else "").lower()
        if not any(k in ag for k in ("куп", "выкуп", "накоп", "монет", "долг", "лавк", "дело", "товар")):
            continue
        if random.Random(f"bgtrade|{buyer}|{lv['clock']}").random() > PB["haggle_bg_p"]:
            continue
        coins = store.purse_get(wid, buyer)
        for seller in order:
            if seller == buyer or seller in in_deal or seller not in people:
                continue
            good = _seller_good(seller)
            if not good:
                continue
            iid, it = good
            sts = people[seller].state
            aff_sb = ((getattr(sts, "relationships", None) or {}).get(buyer) or {}).get("affinity", 0.0)
            cor = deal_corridor(it.get("worth", 1), sts.needs, sts.config.traits,
                                stb.needs, stb.config.traits, PB["haggle_wants"],
                                affinity=aff_sb)
            if not cor or coins < cor[0]:
                continue
            deal = open_deal(cor[0], cor[1], PB["haggle_patience"])
            deal.update({"buyer": buyer, "seller": seller, "item_id": iid, "good": _gname(it),
                         "s_conc": concession(sts.needs, sts.config.traits, "seller",
                                              PB["haggle_s_base"], PB["haggle_b_base"]),
                         "b_conc": concession(stb.needs, stb.config.traits, "buyer",
                                              PB["haggle_s_base"], PB["haggle_b_base"])})
            haggles[f"{buyer}|{seller}|{iid}"] = deal
            in_deal.update((buyer, seller))
            break

    for key in list(haggles):
        deal = haggles[key]
        buyer, seller, iid = deal["buyer"], deal["seller"], deal["item_id"]
        if (buyer not in present or seller not in present
                or not any(r["item_id"] == iid for r in store.inventory(wid, seller))):
            del haggles[key]
            continue
        s_disp, b_disp = wmod._display(seller, people), wmod._display(buyer, people)
        feed.append({"k": "speech", "who": s_disp, "tier": 1, "to": b_disp,
                     "text": f"— За «{deal['good']}»? {int(round(deal['ask']))}."})
        feed.append({"k": "speech", "who": b_disp, "tier": 1, "to": s_disp,
                     "text": f"— {int(round(deal['bid']))}, не больше."})
        status, price = haggle_tick(deal, deal["s_conc"], deal["b_conc"], PB["haggle_gap_eps"])
        if status == "settle" and store.purse_get(wid, buyer) >= price:
            settle(store, wid, buyer, seller, iid, price)
            feed.append({"k": "deed", "who": b_disp, "pid": buyer,
                         "text": f"отсчитывает {price} зм — «{deal['good']}» переходит из рук в руки"})
            people[buyer].state.memory.add(f"купил «{deal['good']}» за {price} зм", lv["clock"], 0.5)
            people[seller].state.memory.add(f"продал «{deal['good']}» за {price} зм", lv["clock"], 0.5)
            del haggles[key]
        elif status == "settle":
            feed.append({"k": "deed", "who": b_disp, "text": "шарит по карманам — монет не хватило, сделка сорвалась"})
            del haggles[key]
        elif status == "walk":
            feed.append({"k": "deed", "who": "зал", "text": f"{b_disp} и {s_disp} не сошлись в цене — расходятся"})
            del haggles[key]
