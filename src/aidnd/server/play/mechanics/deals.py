"""Player deal — deal-gate chain: want × stake × DC-from-mind × roll → COMMITMENT.

Pitched speech = world state: success creates contract giver=pc + gold escrow + objective in
executor's agenda + word-deed with deadline; dirty offer to honest NPC — search, memory and
deed "offered blood" (fodder for investigators). DC built from mind-traits (honesty/malice),
relationships and ADEQUACY of stake against deal price; formulas in PB (principle 4).
Blood-deal execution — morning step _deal_jobs: auto-resolve with SAME engine as
NPC-clears; outcome is real (flag dead, deed murder, escrow payout / stake return).

Key functions
-------------
deal_attempt(...) -> dict | None : Deal chain gate—validate stakes, roll
  persuasion vs. NPC DC (honesty/malice), create contract on success.
_deal_jobs(...) -> list : Execute active hired jobs at dawn.
"""

from __future__ import annotations

import random

from aidnd.mind.agenda import Agenda
from aidnd.server.play.engine.core import (
    _PC_CAP,
    _S,
    PB,
    PLAYER,
    _gt,
    _gt_add,
    _mt,
    _npc_save,
    _pc_remember,
    _store,
    _wid,
    _witness_crime,
)

from .context import MechanicsContext, resolve_ctx

DEAL_KINDS = ("dead", "bring", "visit", "befriend")


def _clean(d: dict) -> dict:
    return {k: v for k, v in d.items() if k not in ("id", "status")}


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


def _scene_witnesses(npc: str, manner: str, *, session=None) -> list:
    """Who heard the pitch: people in YOUR zone (scene audibility); whisper — no one else."""
    if manner == "stealthily":
        return []
    sess = _S if session is None else session
    lv = sess.get("live") or {}
    zmap = lv.get("zonemap") or {}
    mine = zmap.get(PLAYER)
    return [
        pid
        for pid, z in zmap.items()
        if pid not in (PLAYER, npc) and z is not None and z == mine
    ]


def deal_attempt(
    npc: str,
    deal: dict,
    manner: str,
    out: dict,
    people,
    crof,
    loc,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> dict | None:
    """Deal gate. None — "not a deal" (empty stake/kind): let the phrase go as dialogue."""
    from aidnd.server.play.engine import deeds as _deeds

    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    p = people[npc]
    kind = str(deal.get("kind") or "").strip()
    try:
        stake = max(0, int(deal.get("stake_gold") or 0))
    except (TypeError, ValueError):
        stake = 0
    if kind not in DEAL_KINDS or stake <= 0:
        return None
    raw_t = str(deal.get("target") or "").strip()
    target = raw_t if raw_t in people else None
    want_txt = str(deal.get("want") or "")[:60]
    if kind == "dead" and (not target or target == npc):
        out["narr"].append(f"{p.name} щурится: «Кого? Говори прямо — или не говори вовсе».")
        out["fail"] = True
        return out
    coins = st.purse_get(wid, "pc")
    if coins < stake:
        out["narr"].append(f"Сулишь {stake} зм, а в кошеле {coins}. {p.name} не дурак.")
        out["fail"] = True
        return out

    tr = p.state.config.traits
    rel = p.state.rel(PLAYER)
    wit = _scene_witnesses(npc, manner, session=sess)
    tname = people[target].name if target else want_txt
    if kind == "dead":
        t_aff = p.state.relationships.get(target, {}).get("affinity", 0)
        kin = p.name.split()[-1] == people[target].name.split()[-1]
        if kin or t_aff > cfg_pb["deal_kin_aff"]:
            p.state.memory.add(
                f"чужак предлагал мне убить {tname} — СВОЕГО",
                _mt(),
                0.9,
                about=[PLAYER, target],
            )
            rel["affinity"] = min(rel["affinity"], -0.4)
            rel["anchored"] = True
            _deeds.record(
                PLAYER,
                "solicit",
                obj=npc,
                place=str(loc),
                witnesses=wit,
                data={"kind": kind, "target": target, "stake": stake},
            )
            _npc_save(npc)
            out["narr"].append(f"{p.name} каменеет: «{tname} мне не чужой. Уйди с глаз».")
            out["fail"] = True
            return out
        if (
            tr.get("honesty", 0.5) >= cfg_pb["deal_flat_honesty"]
            and tr.get("malice", 0.5) <= cfg_pb["deal_flat_malice"]
        ):
            wn = _witness_crime(
                people,
                crof,
                loc,
                npc,
                f"предлагал мне золото за убийство ({tname}!)",
                weight=cfg_pb["crime_solicit"],
            )
            _deeds.record(
                PLAYER,
                "solicit",
                obj=npc,
                place=str(loc),
                witnesses=wit,
                data={"kind": kind, "target": target, "stake": stake},
            )
            _npc_save(npc)
            lv = sess.get("live")
            if lv is not None:
                lv["salient"] = f"{p.name} кричит: чужак сулил золото за душегубство!"
            out["narr"].append(
                f"{p.name} отшатывается: «Да ты душегуб!» — и не понижает "
                f"голоса. Свидетелей: {wn}. Город такое помнит."
            )
            out["fail"] = True
            return out

    price = cfg_pb[f"deal_price_{kind}"]
    dc = cfg_pb[f"deal_dc_{kind}"]
    dc += tr.get("honesty", 0.5) * (
        cfg_pb["deal_honesty_dead_k"] if kind == "dead" else cfg_pb["deal_honesty_k"]
    )
    if kind == "dead":
        dc -= tr.get("malice", 0.5) * cfg_pb["deal_malice_dead_k"]
    adq = (stake / price - 1.0) * cfg_pb["deal_adq_k"]
    dc -= max(-cfg_pb["deal_adq_clamp"], min(cfg_pb["deal_adq_clamp"], adq))
    dc -= rel["affinity"] * cfg_pb["deal_aff_k"] + rel.get("fear", 0) * cfg_pb["deal_fear_k"]
    dc = round(dc)
    n = int(st.flag_get(wid, f"deal|{npc}") or 0) + 1
    st.flag_set(wid, f"deal|{npc}", str(n))
    roll = random.Random(f"deal|{npc}|{n}").randint(1, 20)
    mod = _PC_CAP.mod("cha")
    _gt_add(cfg_pb["talk_min"])
    verdict = f"Убеждение: {roll}+{mod} против {dc}"
    if roll + mod < dc:
        p.state.memory.add(
            (
                f"чужак сговаривался со мной о тёмном деле ({tname}) — не сошлись в цене"
                if kind == "dead"
                else f"чужак предлагал уговор ({stake} зм) — я отказался"
            ),
            _mt(),
            0.7,
            about=[PLAYER],
        )
        if kind == "dead":
            _deeds.record(
                PLAYER,
                "solicit",
                obj=npc,
                place=str(loc),
                witnesses=wit,
                data={"kind": kind, "target": target, "stake": stake},
            )
        _npc_save(npc)
        out["narr"].append(f"{verdict} — {p.name} долго смотрит и качает головой: «Не пойдёт».")
        out["fail"] = True
        return out

    st.purse_add(wid, "pc", -stake)
    summary = {
        "dead": f"убрать {tname}",
        "bring": f"добыть {want_txt or 'обещанное'}",
        "visit": f"прийти: {want_txt or 'куда уговорились'}",
        "befriend": f"сойтись с {tname}",
    }[kind]
    now_gt = sess["gt"] if (session is not None or ctx is not None) and "gt" in sess else _gt()
    cid = f"deal|{npc}|{now_gt}"
    st.save_contract(
        wid,
        cid,
        "active",
        {
            "giver": "pc",
            "executor": npc,
            "kind": kind,
            "target": target,
            "want": want_txt,
            "stake": stake,
            "made_gt": now_gt,
            "due_gt": now_gt + cfg_pb["deal_due_min"],
            "title": summary,
        },
    )
    p.state.agendas.insert(
        0, Agenda(f"исполнить уговор с чужаком: {summary} (задаток взят, {stake} зм)", "hired", 0.9)
    )
    _deeds.promise_make(
        npc,
        PLAYER,
        what=summary,
        when_ru="утром",
        where="",
        node=None,
        place_label=str(loc),
        witnesses=wit,
    )
    p.state.memory.add(
        f"взял у чужака задаток {stake} зм: {summary}",
        _mt(),
        0.9,
        about=[PLAYER] + ([target] if target else []),
    )
    _pc_remember(f"нанял {p.name}: {summary} за {stake} зм", 0.8, about=[npc])
    _npc_save(npc)
    out["narr"].append(
        f"{verdict} — сговорились. {stake} зм уходят задатком. "
        f"{p.name}, не глядя: «Сделаю. Не ищи меня до срока»."
    )
    out["refresh"] = True
    return out


def _deal_jobs(
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> list:
    """Morning: hired jobs execute in REAL world — blood contract = auto-resolve
    executor vs target (same engine as clears); overdue = stake return."""
    from aidnd.combat.auto import resolve as combat_resolve
    from aidnd.server.play.engine import deeds as _deeds
    from aidnd.server.play.mechanics.combat import _combatant_from_npc, _contract_on_death

    sess, st, cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    people = sess.get("people") or {}
    dead = {k.split("|", 1)[1] for k in st.flags_prefix(wid, "dead|")}
    now_gt = sess["gt"] if (session is not None or ctx is not None) and "gt" in sess else _gt()
    news = []
    for d in st.contracts(wid, "active"):
        if d.get("giver") != "pc" or not d.get("executor"):
            continue
        ex, cid = d["executor"], d["id"]
        if ex not in people or ex in dead:
            st.purse_add(wid, "pc", d["stake"])
            st.save_contract(wid, cid, "failed", _clean(d))
            continue
        if d["kind"] != "dead":
            if now_gt > d["due_gt"]:
                st.purse_add(wid, "pc", d["stake"])
                st.save_contract(wid, cid, "failed", _clean(d))
                _pc_remember(
                    f"{people[ex].name} не исполнил уговор — задаток вернулся",
                    0.5,
                    about=[ex],
                )
            continue
        if now_gt < d["made_gt"] + cfg_pb["deal_night_min"]:
            continue
        tgt = d.get("target")
        if not tgt or tgt in dead or tgt not in people:
            st.purse_add(wid, ex, d["stake"])
            st.save_contract(wid, cid, "done", _clean(d))
            continue
        hunter = _combatant_from_npc(ex, people[ex])
        prey = _combatant_from_npc(tgt, people[tgt])
        prey.side = "foes"
        r = combat_resolve([hunter], [prey], seed=f"dealkill|{cid}")
        tname = people[tgt].name
        if r["status"] == "won":
            st.flag_set(wid, f"dead|{tgt}")
            (sess.get("crof") or {}).pop(tgt, None)
            _contract_on_death(tgt, ctx=mctx)
            _deeds.record(
                ex,
                "murder",
                obj=tgt,
                place="глухой час",
                witnesses=[],
                data={"hired_by": "pc", "stake": d["stake"]},
            )
            st.purse_add(wid, ex, d["stake"])
            st.save_contract(wid, cid, "done", _clean(d))
            people[ex].state.memory.add(
                f"сделал грязную работу ({tname}) — задаток отработан",
                _mt(),
                0.9,
                about=[PLAYER, tgt],
            )
            _npc_save(ex)
            news.append(f"{tname} — найден(а) мёртвым(ой). Город гудит, стража рыщет.")
        else:
            st.purse_add(wid, "pc", d["stake"])
            st.save_contract(wid, cid, "failed", _clean(d))
            ex_fell = ex in (r.get("fallen") or [])
            if ex_fell:
                st.flag_set(wid, f"dead|{ex}")
                (sess.get("crof") or {}).pop(ex, None)
                _contract_on_death(ex, ctx=mctx)
                _pc_remember(f"{people[ex].name} погиб на деле — задаток вернулся", 0.6, about=[ex])
                news.append(f"ночью у {tname} была драка — нападавший ({people[ex].name}) убит")
            else:
                people[ex].state.memory.add(
                    f"не смог: {tname} отбился(лась) — я едва ушёл", _mt(), 0.9, about=[tgt]
                )
                _npc_save(ex)
                _pc_remember(f"{people[ex].name} не сдюжил — задаток вернулся", 0.6, about=[ex])
                news.append(f"ночью у {tname} была драка — отбился(лась) от ночного гостя")
    return news
