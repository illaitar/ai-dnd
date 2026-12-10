"""Game loop — CONTRACTS: quests from agendas (steps-predicates) + bulletin board.

Layer mechanics/ (see docs/loop.md). Stateful functions accept optional
`(session, store, pb)` or `ctx: MechanicsContext` for session-agnostic execution.

Key functions
-------------
_contract_offer(npc: str) -> dict | None : Generate personal quest offer for NPC.
_make_contract(npc: str, status: str) -> dict | None : Core contract generation from agendas.
_contract_on_give(npc: str, it: dict) -> str | None : Complete quest step when item given.
_contract_on_move(loc: int) -> str | None : Complete quest step when reaching location.
_contract_on_talk(npc: str) -> str | None : Complete quest step when talking to NPC.
_board_ads() -> list : Return active board advertisements.
_board_publish() -> list : Publish new contract to board.
"""

from __future__ import annotations

import random
import re

from aidnd.mind import World as MWorld
from aidnd.mind.llm_agent import plan_agenda
from aidnd.server.play.engine.core import (
    _S,
    PB,
    PLAYER,
    _binfo,
    _gt,
    _model,
    _mt,
    _npc_save,
    _pc_remember,
    _store,
    _tokens_ru,
    _trim_text,
    _wid,
)
from aidnd.server.play.mechanics.items import _cont_holder, _materialize_npc, _pc_coins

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


def _mat_npc(pid: str, layer: str, mctx: MechanicsContext, explicit: bool) -> None:
    if explicit:
        _materialize_npc(pid, layer, ctx=mctx)
    else:
        _materialize_npc(pid, layer)


_CONTRACT_SYS = (
    "Ты — житель фронтирного городка, которому нужна помощь чужака. По твоей натуре и долгой цели выбери "
    "ОДНО поручение из доступных ВИДОВ (используй только перечисленные кандидаты, дословно):\n"
    "bring — добыть тебе вещь из мира; deliver — отнести ТВОЮ вещь названному человеку; "
    "visit — сходить в место и глянуть, что там; befriend — расположить к себе названного человека; "
    "dead — покончить с твоим ВРАГОМ (только из списка врагов; тёмное дело — лишь если твоя натура "
    "такое стерпит).\n"
    "Можно ОДНО поручение или ЦЕПОЧКУ из 2-3 связанных шагов (steps), если так честнее "
    "(например: bring траву → deliver зелье жене мельника).\n"
    'Верни СТРОГО JSON: {"steps": [{"kind": "bring|deliver|visit|befriend|dead", '
    '"want": "<вещь дословно или null>", "target": "<имя человека/место дословно или null>"}, ...], '
    '"reward": <целое число в зм (золотые монеты), не больше наличности>, '
    '"pitch": "<просьба В ХАРАКТЕРЕ, 1-2 законченные фразы, с сутью и наградой строго в зм (не серебряных)>"}. '
    "Для простого поручения — steps из одного элемента."
)


def _build_step(spec, npc, p, cands, own, others, *, session=None) -> dict | None:
    """Check and assemble ONE contract step from LLM spec (goal — from real world). None — invalid."""
    sess = _S if session is None else session
    kind = (
        spec.get("kind")
        if spec.get("kind") in ("bring", "deliver", "visit", "befriend", "dead")
        else "bring"
    )
    want, tgt = str(spec.get("want") or "").strip(), str(spec.get("target") or "").strip()
    step = {
        "kind": kind,
        "want": None,
        "target": None,
        "target_name": None,
        "where": "",
        "deliver_item": None,
    }
    if kind == "bring":
        cand = next((c for c in cands if c["name"] == want), None)
        if not cand:
            return None
        step.update(want=want, where=cand["where"])
    elif kind == "deliver":
        oit = next(((i, it) for i, it in own if it["name"] == want), None)
        who = next(((pid, o) for pid, o in others if o.name == tgt), None)
        if not oit or not who:
            return None
        step.update(
            want=want,
            deliver_item=oit[0],
            target=who[0],
            target_name=who[1].name,
            where=f"вручить: {who[1].name}",
        )
    elif kind == "visit":
        pl = next((k for k in sess["geom"]["keys"] if k["label"] == tgt), None)
        if not pl:
            return None
        step.update(target=pl["node"], target_name=pl["label"], where=f"место: {pl['label']}")
    elif kind == "befriend":
        who = next(((pid, o) for pid, o in others if o.name == tgt), None)
        if not who:
            return None
        step.update(target=who[0], target_name=who[1].name, where=f"человек: {who[1].name}")
    else:
        who = next(
            (
                (oid, o)
                for oid, o in others
                if o.name == tgt
                and (p.state.relationships.get(oid) or {}).get("affinity", 0) < -0.15
            ),
            None,
        )
        if not who:
            return None
        step.update(
            target=who[0],
            target_name=who[1].name,
            where=f"человек: {who[1].name} — найти и покончить",
        )
    return step


def _claimed_contract_targets(st, wid: int) -> tuple[set[tuple[str, str]], set[str]]:
    """Collect (want, where) pairs and container locations already used by live/offered contracts."""
    pairs: set[tuple[str, str]] = set()
    places: set[str] = set()
    for status in ("active", "offered", "board"):
        for ct in st.contracts(wid, status):
            for step in _ct_steps(ct):
                w = (step.get("want") or "").strip().lower()
                wh = (step.get("where") or "").strip().lower()
                if w and wh:
                    pairs.add((w, wh))
                if wh and "(" in wh:
                    places.add(wh)
    return pairs, places


def _contract_candidates(
    giver: str,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> list:
    """Real goals for contract: contents of building containers + valuables OF OTHER people.
    Deduplicates against active/offered/board contracts so multiple NPCs don't point to the same chest."""
    sess, st, _cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    claimed_pairs, claimed_places = _claimed_contract_targets(st, wid)
    raw = []
    giver_work = (sess.get("people") or {}).get(giver)
    giver_work = giver_work.work if giver_work else None
    for bid in list((sess.get("cr2b") or {}).values()):
        if bid == giver_work:
            continue
        bd = st.get_building(wid, bid)
        if not bd:
            continue
        nm_b = _binfo(bid)["name"]
        for cnt in bd["data"].get("containers") or []:
            for it_s in (cnt.get("contents") or [])[:2]:
                raw.append({"name": it_s, "where": f"{cnt['name']} ({nm_b})"})
    for pid, p in sorted((sess.get("people") or {}).items()):
        if pid == giver:
            continue
        for v in ((p.persona or {}).get("valuables") or [])[:1]:
            raw.append({"name": v, "where": f"при {p.name} ({p.role})"})
    strict = [
        c
        for c in raw
        if (c["name"].strip().lower(), c["where"].strip().lower()) not in claimed_pairs
        and c["where"].strip().lower() not in claimed_places
    ]
    if strict:
        return strict[:24]
    relaxed = [
        c
        for c in raw
        if (c["name"].strip().lower(), c["where"].strip().lower()) not in claimed_pairs
    ]
    return (relaxed or raw)[:24]


def _contract_offer(
    npc: str,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> dict | None:
    """Personal request in conversation: once per person (flag coffer)."""
    explicit = _has_explicit(ctx, session, store, pb)
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    p = sess["people"][npc]
    now_gt = sess["gt"] if explicit and "gt" in sess else _gt()
    last = st.flag_get(wid, f"coffer|{npc}")
    if last:
        try:
            if now_gt - int(last) < 2880:
                return None
        except ValueError:
            pass
    rel = p.state.relationships.get(PLAYER, {"affinity": 0.0})
    if rel.get("affinity", 0) < cfg_pb["contract_enemy_aff"]:
        return None
    r = _make_contract(npc, "offered", ctx=mctx) if explicit else _make_contract(npc, "offered")
    if r:
        st.flag_set(wid, f"coffer|{npc}", str(now_gt))
    return r


def _make_contract(
    npc: str,
    status: str,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> dict | None:
    """Core contract generation for NPC (request/announcement): agenda → candidates → LLM → steps."""
    explicit = _has_explicit(ctx, session, store, pb)
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    p = sess["people"][npc]
    mgr = sess.get("model") if explicit and sess.get("model") is not None else _model()
    if not (p.state.agendas or []):
        ag0 = plan_agenda(p.state, MWorld(), {"roles": {npc: p.role}}, mgr)
        if ag0:
            p.state.agendas.append(ag0)
    if not (p.state.agendas or []):
        return None
    _mat_npc(npc, "pockets", mctx, explicit)
    purse = st.purse_get(wid, npc)
    reward_item = None
    if purse < cfg_pb["contract_poor_purse"]:
        rows = [(r["item_id"], st.get_item(r["item_id"])) for r in st.inventory(wid, npc)]
        rows = [(i, it) for i, it in rows if it and it["kind"] != "key"]
        if not rows:
            return None
        reward_item = max(rows, key=lambda x: x[1]["worth"])
    cands = _contract_candidates(npc, ctx=mctx)
    random.Random(f"cands|{npc}").shuffle(cands)
    others = [(pid, o) for pid, o in sorted((sess.get("people") or {}).items()) if pid != npc]
    own = [(r["item_id"], st.get_item(r["item_id"])) for r in st.inventory(wid, npc)]
    own = [(i, it) for i, it in own if it and it["kind"] != "key"]
    places = [k["label"] for k in sess["geom"]["keys"]]
    ag = p.state.agendas[0]
    pay_line = (
        f"Наличность: {purse} зм."
        if not reward_item
        else f"Монет у тебя нет — в награду отдашь свою вещь «{reward_item[1]['name']}» (reward=0)."
    )
    user = (
        f"ТЫ: {p.name}, {p.role}. Натура: {trait_hints_str(p)}. "
        f"ТВОЯ ДОЛГАЯ ЦЕЛЬ: {getattr(ag, 'summary', '')}. {pay_line}\n"
        f"bring-КАНДИДАТЫ (вещь → где): "
        + ("; ".join(f"«{c['name']}» → {c['where']}" for c in cands) or "нет")
        + "\n"
        "deliver-ТВОИ ВЕЩИ: " + ("; ".join(f"«{it['name']}»" for _i, it in own[:4]) or "нет") + "\n"
        "ЛЮДИ (для deliver/befriend): "
        + ("; ".join(o.name for _pid, o in others[:10]) or "нет")
        + "\n"
        "МЕСТА (для visit): " + ", ".join(places) + "\n"
        "ВРАГИ (для dead): "
        + (
            "; ".join(
                o.name
                for oid, o in others
                if (p.state.relationships.get(oid) or {}).get("affinity", 0) < -0.15
            )
            or "нет"
        )
    )
    resp = mgr.call(
        "narrator",
        [{"role": "system", "content": _CONTRACT_SYS}, {"role": "user", "content": user}],
        options={"temperature": 0.7},
    )
    from aidnd.inference.schemas import parse_json_object, validate_contract_offer

    d = parse_json_object(resp.get("content") if resp else None)
    if d is None:
        return None
    offer = validate_contract_offer(d, default_reward=5)
    specs = offer["steps"]
    steps = []
    for spec in specs[:3]:
        step_obj = _build_step(spec, npc, p, cands, own, others, session=sess)
        if not step_obj:
            return None
        steps.append(step_obj)
    if not steps:
        return None
    raw_reward = offer["reward"]
    first = steps[0]
    data = {
        "giver": npc,
        "giver_name": p.name,
        "step": 0,
        "steps": steps,
        **first,
        "reward": (
            0
            if reward_item
            else max(cfg_pb["contract_reward_min"], min(raw_reward, purse))
        ),
        "reward_item": (reward_item[0] if reward_item else None),
        "reward_name": (reward_item[1]["name"] if reward_item else None),
        "pitch": _trim_text(str(d.get("pitch") or ""), 320),
        "why": getattr(ag, "summary", ""),
    }
    cid = f"ct:{npc}:{_mt()}"
    st.save_contract(wid, cid, status, data)
    return {"id": cid, **data}


_KIND_VERB = {
    "bring": "добыть",
    "deliver": "отнести",
    "visit": "наведаться",
    "befriend": "расположить к себе",
    "dead": "покончить с",
}

_KIND_DONE_TEXT = {
    "dead": "цель устранена",
    "visit": "поручение исполнено",
    "befriend": "дружба сведена",
}


def _ct_steps(ct: dict) -> list:
    """Contract steps. Old single-step contract (no steps) — wrap in one step."""
    if ct.get("steps"):
        return ct["steps"]
    return [
        {
            "kind": ct.get("kind", "bring"),
            "want": ct.get("want"),
            "target": ct.get("target"),
            "target_name": ct.get("target_name"),
            "where": ct.get("where", ""),
            "deliver_item": ct.get("deliver_item"),
        }
    ]


def _ct_cur(ct: dict) -> dict:
    steps = _ct_steps(ct)
    return steps[min(ct.get("step", 0), len(steps) - 1)]


def _step_desc(step: dict) -> str:
    v = _KIND_VERB.get(step.get("kind"), "сделать")
    tgt = step.get("want") or step.get("target_name") or ""
    return f"{v} «{tgt}»" + (f" ({step['where']})" if step.get("where") else "")


def _ct_advance(
    ct: dict,
    step_narr: str,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> str:
    """Current step complete: if last — payout; else step++ and hint for next."""
    explicit = _has_explicit(ctx, session, store, pb)
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    steps = _ct_steps(ct)
    nstep = ct.get("step", 0) + 1
    if nstep >= len(steps):
        return _contract_complete(ct, ctx=mctx) if explicit else _contract_complete(ct)
    data = {k: v for k, v in ct.items() if k not in ("id", "status")}
    data["step"] = nstep
    st.save_contract(wid, ct["id"], "active", data)
    from aidnd.server.play.engine.journal import j_beat

    j_beat(
        ct["id"],
        "step",
        {
            "step_narr": step_narr,
            "next": _step_desc(steps[nstep]),
            "n": nstep + 1,
            "total": len(steps),
        },
    )
    return f"{step_narr} Шаг {nstep} из {len(steps)}. Дальше: {_step_desc(steps[nstep])}."


def _contract_complete(
    ct: dict,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> str:
    """Full payout of ANY completed contract: reward, trust, memory, log."""
    explicit = _has_explicit(ctx, session, store, pb)
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    giver = ct["giver"]
    p = (sess.get("people") or {}).get(giver)
    if p is None:
        data = {k: v for k, v in ct.items() if k not in ("id", "status")}
        if ct.get("src") == "sift":
            data["arc"] = {**(data.get("arc") or {}), "beat": "closed"}
        st.save_contract(wid, ct["id"], "done", data)
        return f"Уговор исполнен, но заказчика ({ct.get('giver_name', 'его')}) уже нет в городе."
    _mat_npc(giver, "pockets", mctx, explicit)
    if ct.get("reward_item"):
        held = any(r["item_id"] == ct["reward_item"] for r in st.inventory(wid, giver))
        if held:
            st.inv_move(wid, ct["reward_item"], "pc")
            paid = f"{p.name} отдаёт обещанное — «{ct.get('reward_name')}»"
        else:
            reward = min(ct.get("reward") or 5, st.purse_get(wid, giver))
            if reward > 0:
                st.purse_add(wid, giver, -reward)
                coins = st.purse_add(wid, "pc", reward)
                paid = f"обещанной вещи у {p.name} уже нет — отдаёт {reward} зм (кошель: {coins})"
            else:
                paid = f"обещанной вещи у {p.name} уже нет, а кошель пуст"
    else:
        reward = min(ct["reward"], st.purse_get(wid, giver))
        st.purse_add(wid, giver, -reward)
        coins = st.purse_add(wid, "pc", reward)
        paid = f"{p.name} отсыпает тебе {reward} зм (кошель: {coins})"
    data = {k: v for k, v in ct.items() if k not in ("id", "status")}
    if ct.get("src") == "sift":
        data["arc"] = {**(data.get("arc") or {}), "beat": "closed"}
    st.save_contract(wid, ct["id"], "done", data)
    what = ct.get("want") or ct.get("target_name")
    if what:
        _suf = " доставлен" if ct.get("kind") in ("bring", "deliver") else ""
        summary = f"{what}{_suf}"
    else:
        summary = _KIND_DONE_TEXT.get(ct.get("kind"), "исполнено")
    from aidnd.server.play.engine.journal import j_beat

    j_beat(
        ct["id"],
        "done",
        {
            "giver_name": p.name,
            "what": summary,
            "kind": ct.get("kind"),
        },
    )
    p.state.rel(PLAYER)["trust"] = min(1.0, p.state.rel(PLAYER)["trust"] + cfg_pb["complete_trust"])
    p.state.rel(PLAYER)["affinity"] = min(
        1.0, p.state.rel(PLAYER)["affinity"] + cfg_pb["complete_aff"]
    )
    p.state.rel(PLAYER)["anchored"] = True
    p.state.memory.add("чужак исполнил мою просьбу. Надёжный человек", _mt(), 0.85, about=[PLAYER])
    from aidnd.server.play.engine import deeds as _deeds

    _deeds.record(
        PLAYER,
        "favor",
        obj=giver,
        place=ct.get("where") or "",
        data={"kind": ct.get("kind"), "what": ct.get("want") or ct.get("target_name")},
    )
    _pc_remember(
        f"исполнил просьбу {p.name} ({ct['kind']}: {ct.get('want') or ct.get('target_name')})",
        0.6,
        about=[giver],
    )
    _npc_save(giver)
    if ct.get("src") == "sift":
        from aidnd.server.play.engine.quests import bridge as _qb

        try:
            gw = _giver_world(ct, ctx=mctx) if explicit else _giver_world(ct)
            mgr = sess.get("model") if explicit and sess.get("model") is not None else _model()
            if gw is not None and _qb.quest_writeback(ct, gw, mgr):
                _npc_save(giver)
        except Exception:  # noqa: BLE001
            pass
    return f"Уговор исполнен! {paid}."


def _giver_world(
    ct: dict,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> tuple | None:
    """Build the giver-relative (state, world) the bridge consumes."""
    from aidnd.mind import Body as _MBody
    from aidnd.mind import Item as _MItem
    from aidnd.mind import World as _MWorld

    explicit = _has_explicit(ctx, session, store, pb)
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    giver = ct["giver"]
    p = (sess.get("people") or {}).get(giver)
    if p is None:
        return None
    _mat_npc(giver, "pockets", mctx, explicit)
    loot = []
    coins = st.purse_get(wid, giver)
    if coins > 0:
        loot.append(_MItem("кошель", float(coins), kind="coin", amount=coins))
    for r in st.inventory(wid, giver):
        it = st.get_item(r["item_id"])
        if it:
            loot.append(_MItem(it["name"], min(1.0, (it.get("worth") or 0) / 40)))
    w = _MWorld()
    w.add(_MBody(id=giver, place="", loot=loot))
    for cond in ct.get("done_any") or []:
        if cond.get("type") == "dead":
            vid = cond.get("id")
            if vid and vid not in w.bodies:
                dead = bool(st.flag_get(wid, f"dead|{vid}"))
                w.add(_MBody(id=vid, place="", hp=0 if dead else 10, alive=not dead))
    return p.state, w


def _sift_maybe_close(
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> str | None:
    """Predicate-driven close for emergent (src:'sift') contracts."""
    from aidnd.server.play.engine.quests import bridge as _qb

    explicit = _has_explicit(ctx, session, store, pb)
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    for ct in st.contracts(wid, "active"):
        if ct.get("src") != "sift":
            continue
        gw = _giver_world(ct, ctx=mctx) if explicit else _giver_world(ct)
        if gw is not None and _qb.done_any_met(ct, gw):
            return _contract_complete(ct, ctx=mctx) if explicit else _contract_complete(ct)
    return None


def _contract_on_give(
    npc: str,
    it: dict,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> str | None:
    """give closes CURRENT step: bring (brought to giver) and deliver (handed to recipient)."""
    explicit = _has_explicit(ctx, session, store, pb)
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    hit = _sift_maybe_close(ctx=mctx) if explicit else _sift_maybe_close()
    if hit:
        return hit
    for ct in st.contracts(wid, "active"):
        cur = _ct_cur(ct)
        kind = cur.get("kind", "bring")
        want = cur.get("want") or ""
        if (
            kind == "bring"
            and ct["giver"] == npc
            and want
            and (_tokens_ru(want) & _tokens_ru(it["name"]))
        ):
            return _ct_advance(ct, "Есть, добыто.", ctx=mctx) if explicit else _ct_advance(
                ct, "Есть, добыто."
            )
        if (
            kind == "deliver"
            and cur.get("target") == npc
            and want
            and (_tokens_ru(want) & _tokens_ru(it["name"]))
        ):
            tgt = sess["people"][npc]
            tgt.state.memory.add(
                f"чужак передал мне «{it['name']}» от {ct['giver_name']}",
                _mt(),
                0.5,
                about=[PLAYER, ct["giver"]],
            )
            _npc_save(npc)
            return _ct_advance(ct, "Передал из рук в руки.", ctx=mctx) if explicit else _ct_advance(
                ct, "Передал из рук в руки."
            )
    return None


def _contract_on_move(
    loc: int,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> str | None:
    """visit: reached location — current step complete."""
    from aidnd.server.play.engine.quests import twist as _twist

    explicit = _has_explicit(ctx, session, store, pb)
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    node_of = (sess.get("crof") or {}).get
    _twist.on_visit(loc, node_of)
    hit = _sift_maybe_close(ctx=mctx) if explicit else _sift_maybe_close()
    if hit:
        return hit
    for ct in st.contracts(wid, "active"):
        cur = _ct_cur(ct)
        if cur.get("kind") == "visit" and cur.get("target") == loc:
            return _ct_advance(ct, "Место осмотрено.", ctx=mctx) if explicit else _ct_advance(
                ct, "Место осмотрено."
            )
    return None


def _contract_on_talk(
    npc: str,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> str | None:
    """befriend: target took to you — current step complete."""
    explicit = _has_explicit(ctx, session, store, pb)
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    hit = _sift_maybe_close(ctx=mctx) if explicit else _sift_maybe_close()
    if hit:
        return hit
    for ct in st.contracts(wid, "active"):
        cur = _ct_cur(ct)
        if cur.get("kind") == "befriend" and cur.get("target") == npc:
            rel = sess["people"][npc].state.relationships.get(PLAYER, {})
            if rel.get("affinity", 0) >= cfg_pb["befriend_aff"]:
                return _ct_advance(ct, "Он проникся к тебе.", ctx=mctx) if explicit else _ct_advance(
                    ct, "Он проникся к тебе."
                )
    return None


def _board_ads(
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> list:
    """Announcements on pole — contracts with board status (NPCs posted by their agendas)."""
    _sess, st, _cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    out = []
    for ct in st.contracts(wid, "board"):
        cur = _ct_cur(ct)
        out.append(
            {
                "id": ct["id"],
                "giver_name": ct["giver_name"],
                "kind": cur.get("kind"),
                "want": cur.get("want"),
                "target_name": cur.get("target_name"),
                "where": cur.get("where", ""),
                "reward": ct.get("reward", 0),
                "reward_name": ct.get("reward_name"),
                "steps": len(_ct_steps(ct)),
            }
        )
    return out


def _board_publish(
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> list:
    """Morning: busy townsperson posts announcement on pole (same contract generator)."""
    explicit = _has_explicit(ctx, session, store, pb)
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    people = sess.get("people") or {}
    ads = st.contracts(wid, "board")
    if len(ads) >= cfg_pb["board_max_ads"]:
        return []
    taken = {a["giver"] for a in ads}
    cands = [pid for pid, p in sorted(people.items()) if p.work and pid not in taken]
    if not cands:
        return []
    now_gt = sess["gt"] if explicit and "gt" in sess else _gt()
    npc = random.Random(f"boardpub|{now_gt // 1440}").choice(cands)
    try:
        r = _make_contract(npc, "board", ctx=mctx) if explicit else _make_contract(npc, "board")
    except Exception:  # noqa: BLE001
        return []
    return [f"{people[npc].name} повесил объявление на городскую доску"] if r else []


def _consume_world_item(
    want: str,
    where: str,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> None:
    """Thing from announcement completed by NPC → it REALLY leaves the world."""
    sess, st, _cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    m = re.search(r"\(([^)]+)\)\s*$", where or "")
    if not m:
        return
    bname = m.group(1)
    for bid in set((sess.get("cr2b") or {}).values()):
        bd = st.get_building(wid, bid)
        if not bd or _binfo(bid)["name"] != bname:
            continue
        data = bd["data"]
        for cnt in data.get("containers") or []:
            holder = _cont_holder(bid, cnt["name"])
            if st.flag_get(wid, f"seeded|{holder}"):
                for r in st.inventory(wid, holder):
                    it = st.get_item(r["item_id"])
                    if it and (_tokens_ru(it["name"]) & _tokens_ru(want)):
                        st.inv_drop(wid, r["item_id"])
                        return
            else:
                cts = cnt.get("contents") or []
                hit = next((x for x in cts if _tokens_ru(x) & _tokens_ru(want)), None)
                if hit:
                    cnt["contents"] = [x for x in cts if x != hit]
                    node = bd.get("node") or 0
                    st.save_building(
                        wid, bid, bool(bd.get("is_key")), node, bd.get("sign"), data
                    )
                    return
        return


def _board_npc_fulfill(
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> list:
    """Morning: someone from townspeople removes announcement and fulfills it."""
    explicit = _has_explicit(ctx, session, store, pb)
    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    now_gt = sess["gt"] if explicit and "gt" in sess else _gt()
    rng = random.Random(f"boardful|{now_gt // 1440}")
    news = []
    for ct in st.contracts(wid, "board"):
        if rng.random() > cfg_pb["board_npc_fulfill"]:
            continue
        cur = _ct_cur(ct)
        if cur.get("kind") == "bring" and cur.get("want"):
            try:
                _consume_world_item(cur["want"], cur.get("where", ""), ctx=mctx)
            except Exception:  # noqa: BLE001
                pass
        st.save_contract(
            wid, ct["id"], "done", {k: v for k, v in ct.items() if k not in ("id", "status")}
        )
        news.append(f"с доски сняли: «{_step_desc(_ct_cur(ct))}» — выполнено горожанином")
    return news


def _contracts_targeting(
    pid: str,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> list[dict]:
    """Active hostile contracts targeting `pid` (kill contract or theft directly off `pid`)."""
    sess, st, _cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    p = (sess.get("people") or {}).get(pid)
    if not p:
        return []
    out = []
    p_tag = f"при {p.name}".lower()
    for ct in st.contracts(wid, "active"):
        cur = _ct_cur(ct)
        kind = cur.get("kind")
        if kind == "dead" and cur.get("target") == pid:
            out.append({"id": ct["id"], "kind": "dead", "giver_name": ct.get("giver_name", "?")})
        elif kind == "bring" and p_tag in (cur.get("where") or "").lower():
            out.append(
                {
                    "id": ct["id"],
                    "kind": "bring",
                    "want": cur.get("want", ""),
                    "giver_name": ct.get("giver_name", "?"),
                }
            )
    return out


def _warn_contract_target(
    pid: str,
    cid: str,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> dict:
    """Nonlinear twist: warn the target of an active kill/theft contract instead of executing it."""
    from aidnd.server.play.engine import deeds as _deeds
    from aidnd.server.play.engine.journal import j_beat

    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    people = sess.get("people") or {}
    tgt = people.get(pid)
    if not tgt:
        return {"error": "нет такого человека"}
    ct = next((c for c in st.contracts(wid, "active") if c["id"] == cid), None)
    if not ct:
        return {"error": "нет такого активного дела"}
    allowed = {x["id"] for x in _contracts_targeting(pid, ctx=mctx)}
    if cid not in allowed:
        return {"error": "это дело не касается этого человека"}

    data = {k: v for k, v in ct.items() if k not in ("id", "status")}
    data["outcome"] = "warned_target"
    st.save_contract(wid, cid, "closed", data)

    giver_id = ct.get("giver")
    giver_name = ct.get("giver_name") or "заказчик"
    rel_t = tgt.state.relationships.setdefault(
        PLAYER, {"affinity": 0.0, "trust": 0.0, "fear": 0.0, "anchored": False}
    )
    rel_t["affinity"] = min(1.0, float(rel_t.get("affinity", 0.0)) + 0.30)
    rel_t["trust"] = min(1.0, float(rel_t.get("trust", 0.0)) + 0.35)
    rel_t["anchored"] = True
    tgt.state.memory.add(
        f"Странник предупредил меня: {giver_name} нанял(а) его против меня",
        _mt(),
        0.95,
        about=[PLAYER, giver_id] if giver_id else [PLAYER],
    )
    _npc_save(pid)

    if giver_id and giver_id in people:
        g = people[giver_id]
        rel_g = g.state.relationships.setdefault(
            PLAYER, {"affinity": 0.0, "trust": 0.0, "fear": 0.0, "anchored": False}
        )
        rel_g["affinity"] = max(-1.0, float(rel_g.get("affinity", 0.0)) - 0.35)
        rel_g["trust"] = max(0.0, float(rel_g.get("trust", 0.0)) - 0.40)
        rel_g["anchored"] = True
        g.state.memory.add(
            f"Странник сдал мой уговор и предупредил {tgt.name}",
            _mt(),
            0.9,
            about=[PLAYER, pid],
        )
        _npc_save(giver_id)

    tip = min(8, st.purse_get(wid, pid) // 3)
    if tip > 0:
        st.purse_add(wid, pid, -tip)
        st.purse_add(wid, "pc", tip)

    j_beat(cid, "twist", {"text": f"Ты предупредил {tgt.name} о замысле {giver_name}."})
    _deeds.record(
        PLAYER,
        "favor",
        obj=f"предупредил {tgt.name} о замысле {giver_name}",
        data={"target": pid, "giver": giver_id},
    )
    _pc_remember(f"предупредил {tgt.name} о заказе от {giver_name}", 0.8, about=[pid])
    from aidnd.progression.state import (
        grant_xp,
        has_skill,
        load_prog,
        record_skill_use,
        unlock_achievement,
    )

    prog_narr = unlock_achievement("ach_double_agent", ctx=mctx)
    if has_skill(load_prog(ctx=mctx), "dip_double_game"):
        prog_narr.extend(grant_xp(40, "двойная игра", ctx=mctx))
        prog_narr.extend(record_skill_use("dip_double_game", 18, ctx=mctx))
    tip_s = f" В благодарность {tgt.name} суёт тебе {tip} зм." if tip > 0 else ""
    return {
        "warned": True,
        "contract_id": cid,
        "coins": _pc_coins(ctx=mctx),
        "narr": [
            f"Ты открываешь {tgt.name} замысел {giver_name}. "
            f"Дело сорвано — но у тебя появился благодарный союзник.{tip_s}",
            *prog_narr,
        ],
    }


def trait_hints_str(p) -> str:
    from aidnd.worldgen.persona_llm import trait_hints

    return trait_hints(p.state.config.traits, p.charisma, p.appearance)
