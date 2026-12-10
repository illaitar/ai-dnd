"""City ECONOMY — layer B (docs/citysim.md §B): named supply-chains + coin M.

Felt economy = NAMED chains `raw → producer@venue → good → sale →
consumers` (content/chains.json), which player sees and BREAKS (kill miller → bread
rises). MONEY CONSERVATION: city coin M only SHIFTS (purchase = transfer from
buyer's purse to producer's purse), never created/lost — except player inflow/
outflow (loot → inflation, bought & hauled → deflation). No unconditional «+coin for
work»: income ONLY from others' spending. Prices breathe with demand/supply (clamp+elasticity).
`wealth`-need — from REAL purse (empty → pressure toward work/trade/debt).

Runtime — 0 LLM, daily step (economy_step in _world_events). LOD: chains — named
producers (real purses); nameless mass — buyers/drift in shared pool M.

Key functions
-------------
ensure() -> None : Idempotent init of coin seed and supply chains on world entry.
instantiate() -> list : Assemble named chains from real producers and venues.
economy_step(day) -> list : Daily simulation: production, sales, price updates, wealth.
economy_catchup(cap) -> list : Lazy catch-up for skipped days (time jumps/sleeps).
venue_buyouts() -> list : Daily: aspirants buy out venues and revive broken chains.
market_here(bid) -> list : Get live market state (goods, prices, stocks) at venue.
player_buy(bid, key, qty) -> dict : Player purchase: inflates prices, creates wealth gap.
player_sell(bid, key, qty) -> dict : Player sale: deflates prices, draws from NPC purses.
chains_view() -> list : Diagnostic view: all chains with live prices, stocks, producers.
"""

from __future__ import annotations

import json
import os
import random

from aidnd.server.play.engine.core import _gt, _store, _wid

_CHAINS: list | None = None


def _catalog() -> list:
    global _CHAINS
    if _CHAINS is None:
        p = os.path.join(os.path.dirname(__file__), "..", "..", "..", "content", "chains.json")
        with open(p, encoding="utf-8") as f:
            _CHAINS = json.load(f)["chains"]
    return _CHAINS


def _people():
    from aidnd.server.play.engine.core import _S
    return _S.get("people") or {}


def _dead() -> set:
    return {k.split("|", 1)[1] for k in _store().flags_prefix(_wid(), "dead|")}


def _seed_coin() -> None:
    """Distribute initial coin M by wealth (appearance = visible wealth); idempotent."""
    if _store().flag_get(_wid(), "econ_seeded"):
        return
    rng = random.Random(f"coin|{_wid()}")
    for pid, p in sorted(_people().items()):
        base = 4 + int(getattr(p, "appearance", 0.3) * 24) + rng.randint(0, 6)
        if _store().purse_get(_wid(), pid) == 0:
            _store().purse_add(_wid(), pid, base)
    _store().flag_set(_wid(), "econ_seeded")


def _venue_of(sell_kind: str) -> str | None:
    """Chain sale node: first venue of needed place-kind (by building detection)."""
    from aidnd import society
    from aidnd.server.play.engine.core import _S, _binfo
    for bid in sorted(_S.get("keynode") or {}):
        data = (_store().get_building(_wid(), bid) or {}).get("data") or {}
        if sell_kind in society.kinds_of(data):
            return bid
    if sell_kind == "market":                             # market = any shop/warehouse/workshop
        for bid in sorted(_S.get("keynode") or {}):
            if any(k in _binfo(bid)["kind"] for k in ("лавк", "склад", "мастерск", "рынок")):
                return bid
    return None


def instantiate() -> list:
    """Assemble named chains from real producers+venues (deterministic). ~3 named
    producers per chain; remaining mass roles — background. Saved in flag econ_chains."""
    people = _people()
    by_role: dict = {}
    for pid, p in sorted(people.items()):
        by_role.setdefault(p.role, []).append(pid)
    chains = []
    for t in _catalog():
        producers = by_role.get(t["role"], [])[:3]
        venue = _venue_of(t["sell"])
        if not producers:
            continue
        chains.append({"key": t["key"], "good": t["good"], "role": t["role"],
                       "producers": producers, "venue": venue, "base": t["base"],
                       "output": t["output"], "demand": t["demand"],
                       "price": float(t["base"]), "stock": 0})
    _store().flag_set(_wid(), "econ_chains", json.dumps(chains, ensure_ascii=False))
    return chains


def _chains() -> list:
    raw = _store().flag_get(_wid(), "econ_chains")
    return json.loads(raw) if raw else instantiate()


def ensure() -> None:
    """Idempotent: coin seed + chain instantiation (first world entry)."""
    _seed_coin()
    if not _store().flag_get(_wid(), "econ_chains"):
        instantiate()


def economy_step(day: int | None = None) -> list:
    """Daily step (in _world_events): production → sale (MONEY CONSERVATION, transfer only)
    → prices (demand/supply, clamp) → wealth-need from purse. Returns news.
    `day` — specific day for seed (lazy catch-up runs skipped days differently)."""
    ensure()
    people = _people()
    dead = _dead()
    if day is None:
        day = _gt() // 1440
    rng = random.Random(f"econ|{_wid()}|{day}")
    chains = _chains()
    news = []
    for ch in chains:
        alive = [p for p in ch["producers"] if p in people and p not in dead]
        if not alive:                                     # producer dead — chain stalled
            ch["stock"] = max(0, ch["stock"] - 1)
            ch["price"] = min(ch["base"] * 4, ch["price"] * 1.25)  # deficit → price up
            if rng.random() < 0.5:
                news.append(f"{ch['key']}: производить некому — цена растёт ({int(ch['price'])} зм)")
            continue
        ch["stock"] += ch["output"] * len(alive)          # production → good (not coin!)
        # PURCHASE: mass pays producers — coin SHIFTS (conservation M); demand per
        # step = demand. Unmet by stock — unmet demand (deficit).
        price = max(1, round(ch["price"]))
        want = ch["demand"]
        buyers = [pid for pid in rng.sample(sorted(people),
                                            min(len(people), max(1, want * 2)))
                  if pid not in dead and pid not in ch["producers"]
                  and _store().purse_get(_wid(), pid) >= price]
        sold = 0
        for pid in buyers[:min(ch["stock"], want)]:
            seller = alive[sold % len(alive)]
            _store().purse_add(_wid(), pid, -price)       # buyer pays…
            _store().purse_add(_wid(), seller, price)     # …producer gets (conservation)
            sold += 1
        ch["stock"] = min(ch["stock"] - sold, ch["demand"] * 8)  # stock ceiling (spoilage/space)
        # PRICE: unmet demand → DEFICIT → up; excess layover → down
        unmet = want - sold
        if unmet > 0:
            ch["price"] = min(ch["base"] * 4, ch["price"] * 1.08)
        elif ch["stock"] > ch["demand"]:
            ch["price"] = max(1.0, ch["price"] * 0.94)
    _store().flag_set(_wid(), "econ_chains", json.dumps(chains, ensure_ascii=False))
    news += venue_buyouts()                           # B3: aspirants buy out crafts
    _wealth_from_purse()
    return news


def economy_catchup(cap: int = 7) -> list:
    """E1 (lazy catch-up): run daily economy for EACH skipped day (time jump/
    sleep/travel), not tied to «morning» phase. Idempotent via flag econ_day; cap
    cap days (LOD — deep skips not wasted). Returns news from LAST day."""
    from aidnd.server.play.engine.core import _GT0, _S
    ensure()
    today = _gt() // 1440
    last = _store().flag_get(_wid(), "econ_day")
    last = int(last) if last is not None else _GT0 // 1440  # baseline — world START day
    if today <= last:
        return _S.get("econ_news") or []
    news: list = []
    for d in range(max(last + 1, today - cap + 1), today + 1):  # max cap days
        news = economy_step(day=d)
    _store().flag_set(_wid(), "econ_day", str(today))
    return news


def _wealth_from_purse() -> None:
    """wealth-need = f(purse): empty → high (pressure to earn), rich → low.
    Grounds `wealth` in real money (was — cosmetic)."""
    for pid, p in _people().items():
        purse = _store().purse_get(_wid(), pid)
        p.state.needs["wealth"] = round(max(0.05, min(0.95, 1.0 - purse / 30.0)), 2)


# ── B3: venue buyout agendas (aspirant day-laborer saves and buys back their craft) ──
_VENUE_PRICE = {"таверн": 90, "трактир": 90, "гильд": 120, "игорн": 70, "лавк": 60,
                "оружейн": 70, "кузн": 60, "храм": 0, "молельн": 0, "часовн": 0,
                "лечебн": 55, "мастерск": 55, "башн": 0, "магич": 0}


def venue_buyouts() -> list:
    """Daily: if venue has vacancy (owner dead/slots < capacity), aspirant day-laborer
    with THEIR former craft and money BUYS the slot → work=venue, role restored, deed
    'acquire'. Dead chain producer → aspirant revives it (economic healing).
    Money leaves city (M−) if prior owner dead, else to them (conservation)."""
    from aidnd.server.play.engine import deeds as _deeds
    from aidnd.server.play.engine.core import _S, _binfo, _mt
    from aidnd.server.play.engine.world import _WORKCAP

    people = _people()
    dead = _dead()
    news = []
    aspirants = [pid for pid, p in sorted(people.items())
                 if p.role == "подёнщик" and getattr(p, "former_role", None)
                 and pid not in dead]
    for bid in sorted(_S.get("keynode") or {}):
        info = (_binfo(bid)["kind"] + " " + _binfo(bid)["name"]).lower()
        price = next((c for w, c in _VENUE_PRICE.items() if w in info), 0)
        if price <= 0:
            continue
        from aidnd.server.play.engine.core import _role_for_building
        role = _role_for_building(bid)
        cap = next((c for w, c in _WORKCAP.items() if w in info), 3)
        workers = [pid for pid, p in people.items()
                   if p.work == bid and pid not in dead]
        if len(workers) >= cap:
            continue                                  # no slots — can't buy
        cand = next((pid for pid in aspirants
                     if getattr(people[pid], "former_role", None) == role
                     and _store().purse_get(_wid(), pid) >= price), None)
        if cand is None:
            continue
        p = people[cand]
        _store().purse_add(_wid(), cand, -price)      # pays price…
        owner = next((w for w in workers), None)
        if owner:
            _store().purse_add(_wid(), owner, price)  # …to prior co-owner (conservation M)
        # else venue empty → money left city (M−, fair: buyout from heirs/city)
        p.work = bid
        p.role = role                                 # craft restored!
        chains = _chains()
        chains_dirty = False
        for ch in chains:
            if ch.get("venue") == bid and cand not in ch["producers"]:
                ch["producers"].append(cand)
                chains_dirty = True
        if chains_dirty:
            _store().flag_set(_wid(), "econ_chains", json.dumps(chains, ensure_ascii=False))
        aspirants.remove(cand)
        p.state.memory.add(f"выкупил долю в «{_binfo(bid)['name']}» — снова {role}!",
                           _mt(), 0.8)
        _deeds.record(cand, "acquire", obj=bid, place=_binfo(bid)["name"], witnesses=[])
        news.append(f"{p.name} выкупил(а) место в «{_binfo(bid)['name']}» — снова {role}")
    return news


# ── B2: goods market for player (buying/selling chain-goods move stock/price/M) ──
def market_here(bid: str | None) -> list:
    """What sells at THIS venue: chains whose sale-node == bid (live price/stock)."""
    if not bid:
        return []
    dead = _dead()
    people = _people()
    out = []
    for ch in _chains():
        if ch.get("venue") != bid:
            continue
        alive = [p for p in ch["producers"] if p in people and p not in dead]
        out.append({"key": ch["key"], "good": ch["good"], "price": max(1, round(ch["price"])),
                    "stock": ch["stock"], "broken": not alive,
                    "have": _larder_get(ch["key"])})
    return out


def _larder_get(key: str) -> int:
    return int(_store().flag_get(_wid(), f"pc_larder|{key}") or 0)


def _larder_add(key: str, d: int) -> int:
    n = max(0, _larder_get(key) + d)
    _store().flag_set(_wid(), f"pc_larder|{key}", str(n))
    return n


def player_buy(bid: str | None, key: str, qty: int = 1) -> dict:
    """Player buys chain good at LIVE price: stock−, price↑ (demand), coin pc→
    producers (outside inflow = INFLATION, M+). Good goes to backpack (pc_larder)."""
    qty = max(1, int(qty))
    chains = _chains()
    ch = next((c for c in chains if c["key"] == key and c.get("venue") == bid), None)
    if ch is None:
        return {"error": "здесь этим не торгуют"}
    people, dead = _people(), _dead()
    alive = [p for p in ch["producers"] if p in people and p not in dead]
    if not alive:
        return {"error": f"{ch['good']}: производить некому — товара нет"}
    if ch["stock"] < qty:
        return {"error": f"в запасе только {ch['stock']} — столько не купить"}
    price = max(1, round(ch["price"]))
    cost = price * qty
    if _store().purse_get(_wid(), "pc") < cost:
        return {"error": f"не хватает монет (нужно {cost} зм)"}
    _store().purse_add(_wid(), "pc", -cost)                # coin pc goes to city (M+)
    for i in range(qty):                                  # revenue → producers (round-robin)
        _store().purse_add(_wid(), alive[i % len(alive)], price)
    ch["stock"] -= qty
    ch["price"] = min(ch["base"] * 4, ch["price"] * (1.03 ** qty))  # snapped up → costs rise
    _store().flag_set(_wid(), "econ_chains", json.dumps(chains, ensure_ascii=False))
    _wealth_from_purse()
    return {"good": ch["good"], "qty": qty, "cost": cost,
            "price": max(1, round(ch["price"])), "stock": ch["stock"],
            "have": _larder_add(key, qty), "coins": _store().purse_get(_wid(), "pc")}


def player_sell(bid: str | None, key: str, qty: int = 1) -> dict:
    """Player sells good from backpack to chain: stock+, price↓ (surplus), coin from
    producers' purses→pc (outflow = DEFLATION, M−). Markup-spread 0.7; illiquid → how much
    producers have (clamped by their money)."""
    qty = max(1, int(qty))
    chains = _chains()
    ch = next((c for c in chains if c["key"] == key and c.get("venue") == bid), None)
    if ch is None:
        return {"error": "здесь это не примут"}
    if _larder_get(key) < qty:
        return {"error": "нечего продавать"}
    people, dead = _people(), _dead()
    alive = [p for p in ch["producers"] if p in people and p not in dead]
    if not alive:
        return {"error": "скупщика нет — цепочка встала"}
    price = max(1, round(ch["price"]))
    want = int(price * 0.7) * qty                         # spread: sale cheaper than buy
    bals = {s: _store().purse_get(_wid(), s) for s in alive}
    drawn = {s: 0 for s in alive}
    paid = 0
    while paid < want:
        progressed = False
        for s in alive:
            if paid >= want:
                break
            if bals[s] > 0:
                bals[s] -= 1
                drawn[s] += 1
                paid += 1
                progressed = True
        if not progressed:
            break
    for s, amt in drawn.items():
        if amt > 0:
            _store().purse_add(_wid(), s, -amt)
    if paid > 0:
        _store().purse_add(_wid(), "pc", paid)            # coin leaves city to player (M−)
    ch["stock"] += qty
    ch["price"] = max(1.0, ch["price"] * (0.97 ** qty))   # surplus → price falls
    _store().flag_set(_wid(), "econ_chains", json.dumps(chains, ensure_ascii=False))
    _wealth_from_purse()
    return {"good": ch["good"], "qty": qty, "paid": paid, "partial": paid < want,
            "price": max(1, round(ch["price"])), "stock": ch["stock"],
            "have": _larder_add(key, -qty), "coins": _store().purse_get(_wid(), "pc")}


def money_supply() -> int:
    """M = Σ purses (invariant, except player inflow/outflow) — for conservation test/bench."""
    return sum(_store().purse_get(_wid(), pid) for pid in _people())


def chains_view() -> list:
    """Economy instrumentation (bench/observability): chain → price/stock/producers/deficit."""
    people = _people()
    dead = _dead()
    out = []
    for ch in _chains():
        alive = [people[p].name for p in ch["producers"] if p in people and p not in dead]
        out.append({"key": ch["key"], "good": ch["good"], "price": round(ch["price"], 1),
                    "stock": ch["stock"], "producers": alive,
                    "broken": not alive})
    return out
