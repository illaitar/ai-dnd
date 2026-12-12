"""Game loop — ITEMS: inventory, forging, pool, rarity, crafting along materials graph.

Mechanics layer (see docs/loop.md). All stateful functions accept optional
`(session, store, pb)` or `ctx: MechanicsContext` so they can run session-agnostically.

Key functions
-------------
_pool_draw(seed, tier, holder) -> dict | None : Draw item from loot pool, forge, mark unique.
_do_craft(detail, out) -> dict : Perform crafting along materials graph with skill checks.
_materialize_zones(bid) -> None : Lazily manifest building zone objects as real items.
_put_item(seed, name, kind, ...) -> str : Mechanically forge and place item idempotently.
_materialize_npc(pid, layer) -> None : Manifest NPC inventory from persona (visible/pockets).
_forge(seed, kind, name_hint, source, band) -> dict : Lazy item forging via LLM with cache.
_zone_stock(bid, zid) -> list[tuple] : Get current items in zone after theft/pickup.
"""

from __future__ import annotations

import hashlib
import random

from aidnd.items import Capability, ItemCtx, LLMSmith, loot_pool
from aidnd.items import condition as item_condition
from aidnd.items import inspect as item_inspect
from aidnd.items import normalize as item_normalize
from aidnd.items import view as item_view
from aidnd.server.play.engine.core import (
    _PC_CAP,
    _S,
    PB,
    _binfo,
    _gt_add,
    _mana,
    _mana_restore,
    _model,
    _mt,
    _pc_hp,
    _store,
    _wid,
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


def _apply_consumable(
    it: dict,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> list[str]:
    """A consumable's on-use effects (heal, mana) applied to the pc; returns narration fragments.
    Effects are DERIVED from attributes by derive_effects — banded, code-owned; the LLM authors
    nothing. Legacy items (no attrs) yield no mods → no-op."""
    from aidnd.items import derive_effects
    from aidnd.progression.scaling import rank_mult
    from aidnd.progression.state import has_skill, load_prog, record_skill_use, skill_rank

    sess, st, cfg_pb, _w = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    prog = load_prog(ctx=mctx)
    herb_bonus = (
        round(3 * rank_mult(skill_rank(prog, "rng_herbal_boost")))
        if has_skill(prog, "rng_herbal_boost")
        else 0
    )
    frag: list[str] = []
    healed_any = False
    for m in derive_effects(it).get("mods", []):
        if m.get("when") != "on_use":
            continue
        if m["target"] == "special:heal":
            before = _pc_hp()
            after = _pc_hp(int(m["amount"]) + herb_bonus)
            cb = sess.get("combat")
            if cb and cb.get("enc") and "pc" in cb["enc"].units:
                pc_u = cb["enc"].units["pc"]
                pc_u.hp = min(pc_u.max_hp, after)
            gain = after - before
            if gain > 0:
                healed_any = True
                frag.append(f"+{gain} здоровья")
        elif m["target"] == "special:mana":
            before = _mana()
            gain = round(_mana_restore(m["amount"] * cfg_pb["mana_per_band"]) - before, 1)
            if gain > 0:
                frag.append(f"+{gain} маны")
    if healed_any and herb_bonus > 0:
        record_skill_use("rng_herbal_boost", 12, ctx=mctx)
    if frag and has_skill(prog, "mag_philosopher"):
        r_ph = skill_rank(prog, "mag_philosopher")
        before_m = _mana()
        gain_m = round(_mana_restore(round(6 * rank_mult(r_ph), 1)) - before_m, 1)
        if gain_m > 0:
            frag.append(f"+{gain_m} маны (камень)")
        record_skill_use("mag_philosopher", 12, ctx=mctx)
    return frag


def _seed_item_pool(
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> None:
    """Populate world item pool with seed templates (data, no LLM). Once per world."""
    _sess, st, _cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    if st.item_pool_count(wid) > 0:
        return
    for t in loot_pool.seed_templates():
        st.pool_add_item(wid, t["key"], t["data"], t["weight"])


def _graph_enrich(it: dict) -> dict:
    """Make a legacy item graph-backed: if it has no attribute vector and its name resolves to a
    derivation-graph node, attach that node's attrs (scaled by the item's quality) + form."""
    if it.get("attrs"):
        return it
    from aidnd.items import derive_effects
    from aidnd.items.graph import node_item, node_lookup

    nid = node_lookup(it.get("name", ""))
    if nid:
        ni = node_item(nid, it.get("quality", "plain"))
        if ni.get("attrs"):
            it["attrs"] = ni["attrs"]
            if ni.get("form") and not it.get("form"):
                it["form"] = ni["form"]
            it["worth"] = it["apparent_worth"] = max(
                derive_effects(it)["worth"], int(it.get("apparent_worth", 0))
            )
    return it


def _pool_draw(
    seed: str,
    tier: str | None = None,
    holder: str = "pc",
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> dict | None:
    """Draw item from world pool (by rarity weight, skipping used uniques), forge it as real item
    for holder, and—if unique—mark so it won't drop again."""
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    pool = st.pool_items(wid)
    if not pool:
        _seed_item_pool(ctx=mctx)
        pool = st.pool_items(wid)
    taken = {r["key"] for r in pool if st.unique_taken(wid, r["key"])}
    tpl = loot_pool.draw(pool, taken, seed, tier=tier)
    if not tpl:
        return None
    d = tpl["data"]
    if d.get("rarity") == "unique":
        st.unique_mark(wid, tpl["key"])
    iid = "it:" + hashlib.md5(f"w{wid}|{seed}|{tpl['key']}|{holder}".encode()).hexdigest()[:10]
    if not st.get_item(iid):
        it = _graph_enrich(item_normalize({**d, "apparent_worth": d.get("worth", 1)}))
        it["id"] = iid
        st.save_item(it)
    st.inv_add(wid, iid, holder=holder)
    return st.get_item(iid)


def _pool_add_new(
    it: dict,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> None:
    """New item (crafted/loot) added to world POOL—as per spec §5. Uniques never re-enter."""
    _sess, st, _cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    rar = it.get("rarity", "common")
    if rar == "unique":
        return
    st.pool_add_item(
        wid,
        f"made:{it['name']}",
        {
            "name": it["name"],
            "kind": it["kind"],
            "quality": it.get("quality", "plain"),
            "worth": it.get("worth", 1),
            "rarity": rar,
        },
        loot_pool.RARITY_WEIGHT.get(rar, 100),
    )


_RAR_RU = {"common": "", "rare": " (редкое)", "epic": " (эпическое!)", "unique": " (УНИКАЛЬНОЕ!)"}


def _rar_tag(it: dict) -> str:
    return _RAR_RU.get(it.get("rarity", "common"), "")


def _merchant_restock(
    seed: str,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> str | None:
    """Spawn event: restock merchant from item pool (lair clear / caravan)."""
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    people = sess.get("people") or {}
    sellers = [pid for pid, p in sorted(people.items()) if p.work]
    if not sellers:
        return None
    pid = random.Random(f"restock|{seed}|{wid}").choice(sellers)
    it = _pool_draw(f"{seed}|{pid}", tier=None, holder=pid, ctx=mctx)
    return f"{people[pid].name} выставил на продажу «{it['name']}»{_rar_tag(it)}" if it else None


# Lathe from edge of materials graph → in which buildings it exists (keywords for type/name)
STATION_HINTS = {
    "anvil": ("кузн", "оружейн"),
    "forge": ("кузн", "оружейн"),
    "bench": ("мастерск", "лавк", "оружейн", "сапожн", "столярн", "гильди"),
    "cauldron": ("целебн", "знахар", "таверн", "трактир", "травн", "пекарн"),
    "tannery": ("кожевн", "дубильн"),
}
STATION_RU = {
    "anvil": "наковальня",
    "forge": "горн",
    "bench": "верстак",
    "cauldron": "котёл",
    "tannery": "дубильня",
}
_PROC_STATION = {
    "ковка": "anvil", "заточка": "anvil", "правка": "anvil",
    "плавка": "forge", "легирование": "forge", "закалка": "forge",
    "дубление": "tannery", "отвар": "cauldron", "выпечка": "cauldron",
    "крой": "bench", "резьба": "bench", "сборка": "bench", "распил": "bench",
    "прядение": "bench", "ткачество": "bench", "оправа": "bench",
}


def _craft_band(spark: float, *, pb=None) -> str:
    """spark → outcome band (pure). waste | crude(flaw) | plain | fine | exquisite(masterwork)."""
    cfg_pb = PB if pb is None else pb
    if spark < cfg_pb["craft_waste"]:
        return "waste"
    if spark < cfg_pb["craft_flaw"]:
        return "crude"
    if spark < cfg_pb["craft_clean"]:
        return "plain"
    if spark < cfg_pb["craft_fine"]:
        return "fine"
    return "exquisite"


def _flaw_attrs(attrs: dict, *, pb=None) -> dict:
    """Bake a HIDDEN crack: surface прочность intact, true prochnost dropped (revealed by craft_eye)."""
    cfg_pb = PB if pb is None else pb
    pr = attrs.get("прочность")
    if pr:
        pr["true"] = max(1, int(round(pr["true"] * cfg_pb["craft_flaw_mul"])))
    else:
        attrs["прочность"] = {"surface": 35, "true": 10}
    return attrs


def _mw_attrs(attrs: dict, *, pb=None) -> dict:
    """Masterwork: bump the strongest attribute (surface+true)."""
    cfg_pb = PB if pb is None else pb
    if attrs:
        best = max(attrs, key=lambda a: attrs[a]["true"])
        for k in ("surface", "true"):
            attrs[best][k] = min(100, attrs[best][k] + cfg_pb["craft_masterwork_bonus"])
    return attrs


def _put_graph_item(
    node_id: str,
    quality: str = "plain",
    *,
    flaw: bool = False,
    masterwork: bool = False,
    holder: str = "pc",
    seed: str | None = None,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> str:
    """Materialize an itemgraph node into a REAL attribute-bearing item in a holder's inventory."""
    from aidnd.items import derive_effects
    from aidnd.items.graph import node_item

    _sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    it = item_normalize(node_item(node_id, quality))
    if flaw:
        _flaw_attrs(it["attrs"], pb=cfg_pb)
    if masterwork:
        _mw_attrs(it["attrs"], pb=cfg_pb)
    worth = derive_effects(it)["worth"]
    it["worth"] = worth
    it["apparent_worth"] = worth
    it["tags"] = (it.get("tags") or []) + (["искусной работы"] if masterwork else ["своей работы"])
    raw_seed = f"w{wid}|{seed}" if seed else f"w{wid}|craft|{node_id}|{_mt()}"
    it["id"] = "it:" + hashlib.md5(raw_seed.encode()).hexdigest()[:10]
    st.save_item(it)
    st.inv_add(wid, it["id"], holder=holder)
    return it["id"]


_COMBINE_KW = {
    "привяж": "привязать", "прикреп": "привязать", "прицеп": "привязать", "примот": "привязать",
    "покро": "покрыть", "обмаж": "покрыть", "смаж": "покрыть", "натр": "покрыть", "обмота": "покрыть",
    "напол": "наполнить", "зале": "наполнить", "насып": "наполнить",
    "отрав": "отравление", "освят": "освящение", "зачар": "зарядка",
}


def _put_combine_item(
    node_ids: list,
    process: str,
    *,
    flaw: bool = False,
    masterwork: bool = False,
    name: str = "",
    holder: str = "pc",
    seed: str | None = None,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> str:
    """Materialize a NOVEL combination of graph nodes into a real item."""
    from aidnd.items import derive_effects
    from aidnd.items.graph import combine_item, item_graph

    _sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    kind = (item_graph()["nodes"].get(node_ids[0]) or {}).get("kind", "misc")
    it = item_normalize(combine_item(node_ids, process, kind=kind, name=name))
    if flaw:
        _flaw_attrs(it["attrs"], pb=cfg_pb)
    if masterwork:
        _mw_attrs(it["attrs"], pb=cfg_pb)
    worth = derive_effects(it)["worth"]
    it["worth"] = it["apparent_worth"] = worth
    it["tags"] = ["своей работы"]
    raw_seed = f"w{wid}|{seed}" if seed else f"w{wid}|combine|{'+'.join(node_ids)}|{_mt()}"
    it["id"] = "it:" + hashlib.md5(raw_seed.encode()).hexdigest()[:10]
    st.save_item(it)
    st.inv_add(wid, it["id"], holder=holder)
    return it["id"]


def _do_combine(
    detail: str,
    out: dict,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> dict:
    """No known target — resolve a NOVEL combination of 2+ held items via an inferred process."""
    from aidnd.items.graph import _toks, node_attrs, node_lookup
    from aidnd.server.play.engine.pc.luck import _pc_inspiration, _pc_luck

    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    dl = detail.lower()
    inv = [(r["item_id"], st.get_item(r["item_id"])) for r in st.inventory(wid, "pc")]
    named, used, seen_nodes = [], set(), set()
    for i, itm in inv:
        if itm and i not in used and any(len(t) >= 4 and t[:5] in dl for t in _toks(itm["name"])):
            nid = node_lookup(itm["name"])
            key = nid or itm["name"].lower()
            if key in seen_nodes:
                continue
            named.append((i, itm))
            used.add(i)
            seen_nodes.add(key)
    node_ids = [node_lookup(itm["name"]) for _i, itm in named]
    if len(named) < 2 or not all(node_ids):
        out["narr"].append("Не пойму, что смастерить — назови вещь или что с чем соединить.")
        return out
    proc = next((p for kw, p in _COMBINE_KW.items() if kw in dl), "сборка")
    scores = [max(node_attrs(nid).values(), default=0) for nid in node_ids]
    material = (sum(scores) / len(scores)) * cfg_pb["craft_material_k"]
    mastery = max(_PC_CAP.mod("dex"), _PC_CAP.mod("int"))
    roll = random.Random(f"combine|{'+'.join(node_ids)}|{_mt()}").randint(1, 20)
    band = _craft_band(
        cfg_pb["craft_base"] + mastery + material + _pc_luck() + _pc_inspiration() + roll,
        pb=cfg_pb,
    )
    _gt_add(cfg_pb["craft_time"])
    if band == "waste":
        for i, _itm in named:
            st.inv_drop(wid, i)
        out["narr"].append("Работа загублена — всё испорчено, впустую.")
        out["refresh"] = True
        return out
    name = " + ".join(itm["name"] for _i, itm in named)
    made = _put_combine_item(
        node_ids,
        proc,
        flaw=(band == "crude"),
        masterwork=(band == "exquisite"),
        name=name,
        ctx=mctx,
    )
    for i, _itm in named:
        st.inv_drop(wid, i)
    _pool_add_new(st.get_item(made), ctx=mctx)
    out["narr"].append(f"Ты соединяешь: {name} — вышло нечто новое своей работы.")
    out["refresh"] = True
    return out


def _do_craft(
    detail: str,
    out: dict,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> dict:
    """Craft on the DERIVATION GRAPH via the SPARK LADDER."""
    from aidnd.items.graph import item_graph, node_attrs, node_lookup
    from aidnd.server.play.engine.pc.luck import _pc_inspiration, _pc_luck

    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    g = item_graph()
    if any(kw in detail.lower() for kw in _COMBINE_KW):
        return _do_combine(detail, out, ctx=mctx)
    want = node_lookup(detail)
    if not want or want not in g["nodes"]:
        return _do_combine(detail, out, ctx=mctx)
    node = g["nodes"][want]
    need = node.get("from", [])
    inv = [(r["item_id"], st.get_item(r["item_id"])) for r in st.inventory(wid, "pc")]
    matched, used = [], set()
    for inp in need:
        iid = next(
            (i for i, itm in inv if itm and i not in used and node_lookup(itm["name"]) == inp),
            None,
        )
        if iid:
            matched.append((inp, iid))
            used.add(iid)
    if len(matched) < len(need):
        from collections import Counter

        miss = list((Counter(need) - Counter(inp for inp, _ in matched)).elements())
        out["narr"].append("Не хватает для работы: " + ", ".join(miss) + ".")
        return out
    inside = sess.get("inside")
    if not inside:
        out["narr"].append("Тут не смастеришь — зайди в мастерскую/кузницу.")
        return out
    place = _PROC_STATION.get(node.get("process", ""))
    if place:
        btok = (lambda b: (b["name"] + " " + b["kind"]).lower())(_binfo(inside))
        if not any(h in btok for h in STATION_HINTS.get(place, ())):
            out["narr"].append(
                f"Для такой работы нужен {STATION_RU.get(place, place)} — тут его нет."
            )
            return out
    scores = [max(node_attrs(inp).values(), default=0) for inp in need]
    material = (sum(scores) / len(scores)) * cfg_pb["craft_material_k"] if scores else 0.0
    mastery = max(_PC_CAP.mod("dex"), _PC_CAP.mod("int"))
    roll = random.Random(f"craft|{want}|{_mt()}").randint(1, 20)
    spark = cfg_pb["craft_base"] + mastery + material + _pc_luck() + _pc_inspiration() + roll
    band = _craft_band(spark, pb=cfg_pb)
    _gt_add(cfg_pb["craft_time"])
    if band == "waste":
        for _inp, i in matched:
            st.inv_drop(wid, i)
        out["narr"].append("Работа загублена — материал испорчен, впустую.")
        out["refresh"] = True
        return out
    made = _put_graph_item(
        want, band, flaw=(band == "crude"), masterwork=(band == "exquisite"), ctx=mctx
    )
    for _inp, i in matched:
        st.inv_drop(wid, i)
    _pool_add_new(st.get_item(made), ctx=mctx)
    qru = {"crude": "грубо", "plain": "просто", "fine": "добротно", "exquisite": "искусно"}[band]
    tail = " — истинный шедевр!" if band == "exquisite" else "."
    out["narr"].append(f"Ты мастеришь «{node.get('name', want)}» — вышло {qru}{tail}")
    out["refresh"] = True
    return out


_ROLE_COMP = {
    "кузнец": {"metalwork"},
    "знахарка": {"herbs", "poison", "medicine"},
    "лавочник": {"trade", "gems"},
    "жрец": {"letters", "faith"},
    "бард": {"lore", "letters"},
    "стражник": {"law"},
    "трактирщик": {"trade"},
}


def _smith(*, session=None):
    sess = _S if session is None else session
    if sess.get("smith") is None:
        sess["smith"] = LLMSmith(_model())
    return sess["smith"]


def _npc_cap(p) -> Capability:
    ab = getattr(getattr(p.state, "config", None), "abilities", None) or {}
    return Capability(abilities=ab, competencies=_ROLE_COMP.get(p.role, set()))


_TIER_Q = {"poor": "crude", "modest": "plain", "fine": "fine", "rich": "exquisite"}
_TIER_W = {"poor": 1, "modest": 4, "fine": 15, "rich": 40}


def _cont_holder(bid: str, name: str) -> str:
    return f"cont:{bid}:{name}"


def _zone_holder(bid: str, zid: str) -> str:
    return f"zone:{bid}/{zid}"


def _materialize_zones(
    bid: str,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> None:
    """Building décor → REAL items in live.db (holder=zone:<bid>/<zid>), lazily on first entry."""
    from aidnd.server.play.engine.zones import building_zones

    _sess, st, _cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    _zd, zones = building_zones(bid)
    for z in zones:
        holder = _zone_holder(bid, z["id"])
        for i, o in enumerate(z.get("objects") or []):
            if not isinstance(o, dict) or not o.get("name"):
                continue
            iid = "it:" + hashlib.md5(
                f"zone|{wid}|{bid}|{z['id']}|{i}|{o['name']}".encode()
            ).hexdigest()[:10]
            if not st.get_item(iid):
                it = _graph_enrich(item_normalize(o))
                it["id"] = iid
                it["fixed"] = bool(o.get("fixed"))
                it["afford"] = dict(o.get("afford") or {})
                st.save_item(it)
            st.inv_add(wid, iid, holder=holder)


def _zone_stock(
    bid: str,
    zid: str,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> list[tuple[str, dict]]:
    """What currently sits in zone (after all thefts/pickups)—[(item_id, factsheet)]."""
    _sess, st, _cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    out = []
    for r in st.inventory(wid, _zone_holder(bid, zid)):
        it = st.get_item(r["item_id"])
        if it:
            out.append((r["item_id"], it))
    return out


def _put_item(
    seed: str,
    name: str,
    kind: str,
    *,
    tier: str = "modest",
    note: str = "",
    mods=None,
    holder: str = "pc",
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> str:
    """Mechanical forging of item from persona/factsheet tag + place for holder. Idempotent."""
    _sess, st, _cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    iid = "it:" + hashlib.md5(f"w{wid}|{seed}".encode()).hexdigest()[:10]
    if not st.get_item(iid):
        w = _TIER_W.get(tier, 3)
        it = item_normalize(
            {
                "kind": kind,
                "name": name,
                "quality": _TIER_Q.get(tier, "plain"),
                "worth": w,
                "apparent_worth": w,
                "tags": [note] if note else [],
                "mods": mods or [],
            }
        )
        _graph_enrich(it)
        it["id"] = iid
        st.save_item(it)
    st.inv_add(wid, iid, holder=holder)
    return iid


def _sane_name(s) -> str:
    """Coerce persona pocket entries (plain string or dict) to a clean display name."""
    if isinstance(s, dict):
        name = s.get("item")
        if not name:
            name = next((v for v in s.values() if isinstance(v, str) and v), None)
        if not name:
            return "вещица"
        return str(name).strip()
    return str(s).strip()


def _materialize_npc(
    pid: str,
    layer: str = "visible",
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> None:
    """NPC inventory from persona → real items, BY LAYER: visible or pockets."""
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    p = (sess.get("people") or {}).get(pid)
    if not p or st.flag_get(wid, f"mat|{pid}|{layer}"):
        return
    per = p.persona or {}
    if layer == "visible":
        g = per.get("gear") or {}
        for slot, kind in (
            ("weapon", "weapon"),
            ("offhand", "misc"),
            ("armor", "armor"),
            ("garb", "armor"),
        ):
            it = g.get(slot)
            if it:
                _put_item(
                    f"npcinv|{pid}|{slot}",
                    it["name"],
                    kind,
                    tier=it.get("tier", "modest"),
                    note=it.get("note", ""),
                    holder=pid,
                    ctx=mctx,
                )
        for i, t in enumerate((g.get("trinkets") or [])[:3]):
            _put_item(
                f"npcinv|{pid}|tr{i}",
                t["name"],
                "trinket",
                tier=t.get("tier", "modest"),
                note=t.get("note", ""),
                holder=pid,
                ctx=mctx,
            )
        for k in p.keys or []:
            _put_item(
                f"npcinv|{pid}|key|{k['opens']}",
                k["name"],
                "key",
                tier="plain",
                note=f"открывает: {k['opens']}",
                mods=[
                    {
                        "target": "special:opens",
                        "op": "grant",
                        "amount": 1,
                        "when": "passive",
                        "cond": k["opens"],
                    }
                ],
                holder=pid,
                ctx=mctx,
            )
    else:
        c = per.get("carry") or {}
        for i, s in enumerate((c.get("goods") or [])[:3]):
            _put_item(f"npcinv|{pid}|g{i}", _sane_name(s), "misc", tier="modest", holder=pid, ctx=mctx)
        for i, s in enumerate((c.get("personal") or [])[:3]):
            _put_item(f"npcinv|{pid}|p{i}", _sane_name(s), "misc", tier="poor", holder=pid, ctx=mctx)
        for i, s in enumerate((per.get("valuables") or [])[:3]):
            _put_item(f"npcinv|{pid}|v{i}", _sane_name(s), "valuable", tier="fine", holder=pid, ctx=mctx)
        st.purse_add(
            wid, pid, int(c.get("coins") or 0) + (cfg_pb["merchant_float"] if p.work else 0)
        )
    st.flag_set(wid, f"mat|{pid}|{layer}")


def _pc_coins(
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> int:
    """Player purse (real). First access—starting coins from pb['start_coins']."""
    _sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    if not st.flag_get(wid, "purse_init|pc"):
        st.purse_add(wid, "pc", cfg_pb["start_coins"])
        st.flag_set(wid, "purse_init|pc")
    return st.purse_get(wid, "pc")


def _npc_sees(it: dict, cap: Capability, observer: str) -> dict:
    """What MERCHANT sees in item: their eye (competencies/rolls) reveals its gates."""
    res = item_inspect(it, cap, "expert", observer=observer)
    known = {h["prop"] for h in res["revealed"]} | set(res.get("attr_groups") or ())
    return item_view(it, known)


def _pc_key_for(
    cont_name: str,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> dict | None:
    """Key in player bag that opens this container (mod special:opens with cond=name)."""
    _sess, st, _cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    for r in st.inventory(wid, "pc"):
        it = st.get_item(r["item_id"])
        if (
            it
            and it["kind"] == "key"
            and any(
                m["target"] == "special:opens" and m.get("cond") == cont_name
                for m in it.get("mods", [])
            )
        ):
            return it
    return None


def _forge(
    seed: str,
    kind: str,
    name_hint: str,
    source: str,
    band: str = "plain",
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> dict:
    """Lazy item forging (cache by id per seed)—string → factsheet with surface/hidden."""
    sess, st, _cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    iid = "it:" + hashlib.md5(f"w{wid}|{seed}".encode()).hexdigest()[:10]
    ex = st.get_item(iid)
    if ex:
        return ex
    ictx = ItemCtx(kind=kind, name_hint=name_hint, source=source, quality_band=band)
    it = _smith(session=sess).forge(ictx)
    it["id"] = iid
    st.save_item(it)
    return it


def _item_card(it: dict, known) -> dict:
    v = item_view(it, known)
    v["id"] = it["id"]
    v["condition"] = item_condition(it)
    v["make"] = it.get("make")
    v["rarity"] = it.get("rarity", "common")
    en = it.get("enchant")
    v["enchant"] = {"name": en.get("name"), "charges": en.get("charges")} if en else None
    return v


_ROLE_NODE = {
    "кузнец": "нож", "оружейник": "меч", "знахарка": "целебный отвар", "сапожник": "сапоги",
    "дубильщик": "кожаный жилет", "охотник": "лук", "лавочник": "перстень", "мельник": "мука",
    "трактирщик": "хлеб",
}


def _known(
    iid: str,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> set:
    _sess, st, _cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    return next((set(r["known"]) for r in st.inventory(wid) if r["item_id"] == iid), set())
