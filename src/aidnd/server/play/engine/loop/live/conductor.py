"""Ring-A live tick conductor: lazy agenda planning, impulse ranking, anti-chorus
decision waves, sequential action/theft/speech/promise execution, and scene persistence.

Key functions
-------------
_live_tick(people) -> tuple[list, list] : Advance the live scene one tick; returns (feed, address).
"""

from __future__ import annotations

import contextvars
import logging
import random
from concurrent.futures import ThreadPoolExecutor

from aidnd import config
from aidnd.inference import LLMBadOutput, LLMUnavailable
from aidnd.mind import advance_agendas
from aidnd.mind import perceive as mind_perceive
from aidnd.mind.llm_agent import apply_actions
from aidnd.mind.tick import _decay_emotion, _decay_needs
from aidnd.server.play.engine.attention import (
    audibility_weight,
    collect_tick_events,
    duty_goal,
    rank_events,
    reaction_goals,
    record_npc_overheard,
)
from aidnd.server.play.engine.convo import (
    conv_block,
    conv_debt_to,
    conv_note_say,
    conv_of,
    conv_tick,
)
from aidnd.server.play.engine.core import (
    _PHASE_RU,
    _S,
    PB,
    PLAYER,
    _gt,
    _gt_add,
    _mt,
    _npc_save,
    _pc,
    _pc_remember,
    _pc_save,
    _phase,
    _tokens_ru,
    _topics_for,
    _trim_text,
)
from aidnd.server.play.engine.sound import room_center
from aidnd.server.play.mechanics.items import _pc_coins

from .gossip import _gossip
from .helpers import (
    _accrue_familiarity,
    _body_attention,
    _greet_impulse,
    _greeted_toward,
    _idle_ambient,
    _overheard,
    _pc_heard,
    _pc_said_impulse,
    _pick_newcomer,
    _pick_rumor,
    _player_in_scene,
    _select_actors,
)
from .trade import _market_view, _npc_trade_step


def _w():
    """Facade hook so tests monkeypatching engine.world.* stay compatible."""
    from aidnd.server.play.engine import world

    return world


def _plan_missing_agendas(order: list, w, lv: dict, mgr) -> None:
    """Lazy agenda planning off the fast enter/move path."""
    wmod = _w()
    todo = [pid for pid in order if not (w.npc_minds[pid].agendas or [])]
    if not todo:
        return

    def _plan_one(pid):
        st = w.npc_minds[pid]
        ag = wmod.plan_agenda(st, w, {"roles": lv["roles"]}, mgr)
        if ag:
            st.agendas.append(ag)

    with ThreadPoolExecutor(max_workers=config.LIVE_CONCURRENCY) as ex:
        futs = [ex.submit(contextvars.copy_context().run, _plan_one, pid) for pid in todo]
        for f in futs:
            f.result()


def _build_tick_ctx(order: list, people: dict, w, lv: dict, deeds_mod) -> tuple[dict, list, dict]:
    """Prepare prompt context (silence note, active dialogue, zone map, rumor heat, topics)."""
    awaiting = lv.get("awaiting") or []
    spoke = lv.pop("pc_spoke", False)
    if awaiting and not spoke:
        for pid in awaiting:
            if pid in w.npc_minds:
                w.npc_minds[pid].memory.add(
                    "я окликнул(а) чужака, но он ПРОМОЛЧАЛ — не хочет говорить, навязываться дальше стыдно",
                    lv["clock"],
                    0.55,
                    kind="note",
                    about=[PLAYER],
                )
        lv["last"][PLAYER] = "молчит — на обращения не отвечает, в разговоры не вступает"
    lv["awaiting"] = []

    roles = dict(lv["roles"])
    dlg = _S.get("dlg")
    if dlg and dlg in people and dlg in order:
        roles[PLAYER] = (
            f"{roles.get(PLAYER, 'чужак')} — прямо сейчас увлечён разговором "
            f"с {lv['names'].get(dlg, 'кем-то')}; встревать в чужую беседу — дело наглое"
        )
    personas = dict(lv.get("personas", {}))
    if dlg in personas or (dlg and dlg in order):
        personas[dlg] = (
            personas.get(dlg, "") + ". Ты ПРЯМО СЕЙЧАС беседуешь с чужаком — вы уже "
            "в разговоре: НЕ окликай и не приветствуй заново; отвечай на его слова, "
            "а если он молчит — не дёргай, дай ему выпить/подумать, займись делом"
        ).lstrip(". ")

    zones_l = lv.get("zones") or []
    zmap = lv.setdefault("zonemap", {})
    if zones_l:
        pbody = w.bodies.get(PLAYER)
        if pbody is not None:
            pbody.place = lv["zone_names"].get(_S.get("zone")) or lv.get("ent", "у входа")
        for pid in list(w.npc_minds):
            zmap[pid] = lv["zone_ids"].get(w.bodies[pid].place)
        zmap[PLAYER] = _S.get("zone")
    zname_of = {}
    if zones_l and w.bodies.get(PLAYER) and w.bodies[PLAYER].place != lv.get("ent", "у входа"):
        zname_of[PLAYER] = w.bodies[PLAYER].place
    if lv["clock"] >= 3 and "незнакомец" in str(roles.get(PLAYER, "")):
        roles[PLAYER] = ("чужак, который тут уже посидел — к нему пригляделись и вернулись "
                         "к своим делам; лезть к нему без причины незачем")
    if zname_of.get(PLAYER):
        roles[PLAYER] = f"{roles.get(PLAYER, 'чужак')}; он сейчас — {zname_of[PLAYER]}"

    news = [str(x) for x in ((_S.get("guild_news") or []) + (_S.get("board_news") or []))[-2:]]
    news += deeds_mod.town_talk(lv["names"], limit=2)
    rums = lv.get("rumors") or []
    heat = lv.setdefault("rumor_heat", {})
    for _k in list(heat):
        heat[_k] = max(0.0, heat[_k] - PB["rumor_cool"])
        if heat[_k] <= 0.0:
            del heat[_k]
    _rot = _gt() // PB["rumor_rot_min"]
    rumor_of = {}
    for _pid in order:
        _r = _pick_rumor(rums, (_pid, _rot), heat, PB["rumor_hot"])
        if _r:
            rumor_of[_pid] = _r
    news = [n for n in news if heat.get(n, 0.0) < PB["rumor_hot"]]
    for _s in set(rumor_of.values()) | set(news):
        heat[_s] = heat.get(_s, 0.0) + PB["rumor_warm"]

    ctx = {
        "player_id": PLAYER,
        "roles": roles,
        "names": lv["names"],
        "last_actions": lv["last"],
        "history": lv["hist"],
        "clock": lv["clock"],
        "place_desc": ({p_: f"Это часть зала «{lv['place']}». {lv['pdesc']}"
                        for p_ in (lv.get("zone_places") or ())}
                       if zones_l else {lv["place"]: lv["pdesc"]}),
        "personas": personas,
        "zones": zname_of,
        "news": news[:3],
        "rumor_of": rumor_of,
        "topics_of": {pid: [t for t in _topics_for(people[pid])
                            if heat.get(t, 0.0) < PB["rumor_hot"]]
                      for pid in order},
        "sexes": {pid: ("женщина" if (people[pid].persona or {}).get("sex") == "f" else "мужчина")
                  for pid in order},
        "time": f"{_PHASE_RU[_phase()]}, {_gt() // 60 % 24:02d}:{_gt() % 60:02d}",
    }
    return ctx, zones_l, zmap


def _listener_zone(pid: str, w, lv: dict, zones_l: list | None) -> dict:
    """Resolve a listener's zone dict (with centroid when available) for Pillar 1/2 scoring."""
    zl = zones_l or []
    zn_by_id = {z["id"]: z for z in zl if z.get("id")}
    zn_by_place = {z["name"]: z for z in zl if z.get("name")}
    zid = (lv.get("zonemap") or {}).get(pid)
    if zid in zn_by_id:
        return zn_by_id[zid]
    if pid in w.bodies:
        pl = w.bodies[pid].place
        if pl in zn_by_place:
            return zn_by_place[pl]
        return {"id": pl, "name": pl}
    return zl[0] if zl else {"id": lv.get("place", "room"), "name": lv.get("place", "room")}


_TENSION_DECAY = 0.70
_TENSION_ACTIVE = 0.35
_KEEPER_ROLES = frozenset({"стражник", "трактирщик", "хозяин", "вышибала", "комендант"})


def _update_tension(lv: dict, salient: str | None) -> float:
    """Spike room tension on steel/shout events; otherwise decay smoothly over multiple ticks."""
    from aidnd.server.play.engine.attention.events import _classify_salient

    cur = float(lv.get("tension") or 0.0)
    if salient:
        kind, _loud = _classify_salient(str(salient))
        spike = 1.0 if kind == "steel" else 0.70
        cur = max(cur, spike)
        lv["tension_cause"] = str(salient)
    else:
        cur = round(cur * _TENSION_DECAY, 3)
        if cur < 0.25:
            cur = 0.0
            lv.pop("tension_cause", None)
    lv["tension"] = cur
    return cur


def _score_impulses(order: list, w, lv: dict, inz, salient, pc_heard: dict,
                    oaths_due: set, fore_impulse: set,
                    attn_events: list | None = None, zones_l: list | None = None) -> tuple[dict, dict, set]:
    """Compute per-NPC impulse & reason, accrue familiarity, and select greet opportunities."""
    impulses: dict = {}
    greeted = lv.setdefault("greeted", set())
    claimed_this_tick: set = set()
    greet_target: dict = {}
    tension = float(lv.get("tension") or 0.0)
    pc_here = PLAYER in w.bodies and (
        w.bodies[PLAYER].place in inz if inz else w.bodies[PLAYER].place == lv["place"])
    for pid in order:
        st = w.npc_minds[pid]
        imp, why = 0.35, "фон"
        c = conv_of(lv, pid)
        if salient:
            imp, why = 3.5, "событие"
        elif conv_debt_to(lv, pid):
            imp, why = 4.0, "долг ответа"
        elif pid in oaths_due:
            imp, why = 2.6, "слово"
        elif pid in fore_impulse:
            imp, why = 2.4, "тень дела"
        elif max(st.emotion.get("fear", 0), st.emotion.get("anger", 0)) >= 0.5:
            imp, why = 3.0, "эмоция"
        elif c is not None and c.get("quiet", 9) <= 1:
            imp, why = 1.6, "беседа"
        else:
            hot = max(st.needs.values(), default=0.0)
            if hot >= 0.65:
                imp, why = 1.2 + hot, "нужда"
            elif st.agendas:
                jit = random.Random(f"agimp|{pid}|{lv['clock']}").random()
                imp, why = 0.6 + 0.7 * jit, "агенда"
        if tension >= _TENSION_ACTIVE and not salient:
            role_l = str((lv.get("roles") or {}).get(pid, "")).lower()
            is_keeper = bool(getattr(st, "on_shift", 0.0) > 0.0) or any(
                rk in role_l for rk in _KEEPER_ROLES
            )
            bravery = float(st.config.traits.get("bravery", 0.5))
            if is_keeper or bravery >= 0.65:
                t_imp = 2.2 + tension * 1.2
                if t_imp > imp:
                    imp, why = t_imp, "напряжение"
        ph = _pc_said_impulse(pc_heard.get(pid, ""))
        if ph > imp:
            imp, why = ph, "услышал чужака"
        if attn_events:
            lz = _listener_zone(pid, w, lv, zones_l)
            top_ev = rank_events(
                attn_events, st, lz, w,
                clock=lv["clock"],
                is_on_shift=bool(getattr(st, "on_shift", 0.0) > 0.0),
                limit=1,
            )
            if top_ev:
                attn_imp = top_ev[0][1] * 2.2
                if attn_imp > imp:
                    imp, why = attn_imp, f"внимание:{top_ev[0][0].kind}"
        soc = st.config.traits.get("sociability", 0.5)
        copresent = ([PLAYER] if pc_here else []) + [q for q in order if q != pid]
        for other in copresent:
            _accrue_familiarity(st, other)
        newcomer = _pick_newcomer(st, copresent, greeted | claimed_this_tick)
        if newcomer is not None:
            gi = _greet_impulse(soc)
            if gi > imp:
                imp, why = gi, "новичок"
                claimed_this_tick.add(newcomer)
                greet_target[pid] = newcomer
        imp += (soc - 0.5) * 0.5
        impulses[pid] = (round(imp, 2), why)
    return impulses, greet_target, greeted


def _run_decision_waves(actors: list, w, lv: dict, ctx: dict, mgr, pc_heard: dict,
                        attn_events: list | None = None, zones_l: list | None = None) -> dict:
    """Execute 3 anti-chorus LLM waves so later actors see earlier claims."""
    wmod = _w()

    def think_one(pid):
        st = w.npc_minds[pid]
        st.in_convo = conv_of(lv, pid) is not None
        if pid in w.bodies:
            w.bodies[pid].attention = _body_attention(st.config, st)
        _decay_needs(st)
        _decay_emotion(st)
        advance_agendas(st, w)
        st._heard_from = PLAYER if pid in pc_heard else None
        extra_attn = []
        if attn_events:
            lz = _listener_zone(pid, w, lv, zones_l)
            ranked_ev = rank_events(
                attn_events, st, lz, w,
                clock=lv["clock"],
                is_on_shift=bool(getattr(st, "on_shift", 0.0) > 0.0),
            )
            extra_attn.extend(reaction_goals(ranked_ev, st, w))
        place_now = w.bodies[pid].place if pid in w.bodies else lv.get("place")
        dg = duty_goal(st, place=place_now)
        if dg is not None:
            extra_attn.append(dg)
        st._attn_goals = extra_attn
        try:
            for _attempt in range(2):
                try:
                    return pid, wmod.decide_hybrid(st, w, mind_perceive(st, w), mgr, ctx)
                except (LLMBadOutput, LLMUnavailable) as exc:
                    if _attempt == 1:
                        logging.getLogger("aidnd").warning(
                            "npc думает мимо такта — не думает вовсе (%s): %s: %s",
                            pid, type(exc).__name__, exc,
                        )
                        return pid, None
        finally:
            st._heard_from = None
            st._attn_goals = ()
        return pid, None

    def _claim(pid, d) -> str:
        bits = []
        for a in (d.get("actions") or [])[:2]:
            if not isinstance(a, dict):
                continue
            if a.get("tool") == "say" and a.get("text"):
                tgt = str(a.get("to") or "").strip()
                tid = (w.aliases or {}).get(tgt.lower(), tgt)
                tname = "гостю" if tid == PLAYER else lv["names"].get(tid, tgt)
                bits.append(f"говорит{(' — ' + tname) if tname else ''}: «{str(a['text'])[:48]}…»")
            elif a.get("tool") == "use" and a.get("item"):
                bits.append(f"занят: {a['item']}")
            elif a.get("tool") == "move" and a.get("to"):
                bits.append(f"идёт: {a['to']}")
        what = "; ".join(bits) or str(d.get("does") or "")[:60]
        return f"{lv['names'].get(pid, pid)} — {what}" if what else ""

    decisions: dict = {}
    waves = [actors[:1], actors[1:3], actors[3:]]
    with ThreadPoolExecutor(max_workers=config.LIVE_CONCURRENCY) as ex:
        for wave in waves:
            if not wave:
                continue
            ctx["now"] = [c for pid_ in decisions
                          if decisions[pid_] is not None and (c := _claim(pid_, decisions[pid_]))]
            futs = [ex.submit(contextvars.copy_context().run, think_one, pid) for pid in wave]
            decisions.update(f.result() for f in futs)
    ctx.pop("now", None)
    return decisions


def _log_scene_debug(actors: list, order: list, decisions: dict, impulses: dict,
                     w, lv: dict, ctx: dict, zones_l: list) -> None:
    _slog = logging.getLogger("aidnd.scene")
    if not _slog.isEnabledFor(logging.DEBUG):
        return
    _slog.debug("─── ТИК %s · %s · «%s» · душ=%d · LLM-актёров=%d · разговоров=%d · "
                "в пути=%d · игрок@%s (zone=%s) ───",
                lv["clock"], ctx["time"], lv["place"], len(order), len(actors),
                len(lv.get("convs") or []),
                len(_S.get("transit") or {}),
                w.bodies[PLAYER].place if PLAYER in w.bodies else "?", _S.get("zone"))
    for pid in actors:
        d = decisions[pid]
        if d is None:
            continue
        st = w.npc_minds[pid]
        nm = lv["names"].get(pid, pid)
        zn = w.bodies[pid].place if zones_l else "—"
        needs = ", ".join(f"{k}:{v:.2f}" for k, v in st.needs.items() if v >= 0.35) or "норма"
        emo = ", ".join(f"{k}:{v:.2f}" for k, v in st.emotion.items() if v >= 0.2) or "спокоен"
        ag = st.agendas[0].summary if st.agendas else "—"
        acts = " | ".join(
            (a.get("tool", "?") + (f"→{a.get('to')}" if a.get("to") else "")
             + (f":«{str(a.get('text'))[:60]}»" if a.get("text") else "")
             + (f" item={a.get('item')}" if a.get("item") else "")
             + (f" need={a.get('need')}={a.get('value')}" if a.get("need") else ""))
            for a in (d.get("actions") or []) if isinstance(a, dict)) or "—"
        im, why = impulses[pid]
        _slog.debug(
            "  ▸ %s [%s] зона=%s имп=%.2f(%s)\n"
            "      нужды: %s | эмоции: %s | агенда: %s\n"
            "      src=%s think=«%s» does=«%s»\n"
            "      prefs=%s\n"
            "      actions: %s",
            nm, lv["roles"].get(pid, "?"), zn, im, why, needs, emo, ag,
            d.get("src", "?"), str(d.get("think", ""))[:120], str(d.get("does", ""))[:120],
            "; ".join(f"{p[0]}({p[1]},{p[2]:.2f})" for p in (d.get("prefs") or [])[:5]),
            acts)


def _apply_actor_turn(pid: str, d: dict, order: list, people: dict, w, lv: dict,
                      zones_l: list, pc, deeds_mod, feed: list, address: list,
                      used_items: set, say_ok) -> None:
    """Apply one actor's chosen actions sequentially: physical mutex, thefts, speech, promises, food pay."""
    wmod = _w()
    store, wid = wmod._store(), wmod._wid()
    for a in d.get("actions") or []:
        if not (isinstance(a, dict) and a.get("tool") == "use" and a.get("item")):
            continue
        key = (w.bodies[pid].place, str(a["item"]).lower())
        if key not in used_items:
            used_items.add(key)
            continue
        taken = {k[1] for k in used_items if k[0] == w.bodies[pid].place}
        alt = next((i for i in w.ground.get(w.bodies[pid].place, [])
                    if i.satisfies and i.name.lower() not in taken), None)
        if alt is not None:
            a["item"] = alt.name
            used_items.add((w.bodies[pid].place, alt.name.lower()))
        else:
            a["tool"] = "wait"

    st = w.npc_minds[pid]
    before = {vid: {i.name for i in b.loot} for vid, b in w.bodies.items() if vid != pid}
    my_place = w.bodies[pid].place
    gr_before = {i.name for i in (w.ground.get(my_place) or [])}
    evs = apply_actions(d.get("actions") or [], st, w, lv["clock"])
    for nm in gr_before - {i.name for i in (w.ground.get(my_place) or [])}:
        iid = (lv.get("zone_items") or {}).get(my_place, {}).pop(nm, None)
        if iid:
            store.inv_move(wid, iid, pid)
            st.memory.add(f"прибрал(а) к рукам: {nm}", lv["clock"], 0.5)

    for vid, names_before in before.items():
        b = w.bodies.get(vid)
        stolen = names_before - ({i.name for i in b.loot} if b else set())
        for nm in stolen:
            if vid == PLAYER:
                if nm == "кошель":
                    take = max(1, _pc_coins() // PB["purse_cut"])
                    store.purse_add(wid, "pc", -take)
                    store.purse_add(wid, pid, take)
                    feed.append({"k": "deed", "who": wmod._display(pid, people), "pid": pid,
                                 "text": f"ловко срезает твой кошель — минус {take} зм!"})
                    _pc_remember(
                        f"у меня срезали кошель ({take} зм) — это был {wmod._display(pid, people)}",
                        0.8, about=[pid])
                elif nm in (lv.get("pc_map") or {}):
                    store.inv_move(wid, lv["pc_map"][nm], pid)
                    feed.append({"k": "deed", "who": wmod._display(pid, people), "pid": pid,
                                 "text": f"вытягивает у тебя «{nm}»!"})
                    _pc_remember(f"у меня украли «{nm}»", 0.8, about=[pid])
                st.memory.add(f"я обчистил(а) чужака: взял(а) {nm}", lv["clock"], 0.7, about=[PLAYER])
                deeds_mod.record(pid, "theft", obj=PLAYER, place=lv["place"],
                                 witnesses=[o for o in order
                                            if o != pid and w.bodies[o].place == w.bodies[pid].place],
                                 data={"what": nm})
            else:
                if nm == "кошель":
                    take = max(1, store.purse_get(wid, vid) // PB["purse_cut"])
                    store.purse_add(wid, vid, -take)
                    store.purse_add(wid, pid, take)
                elif nm in (lv.get("npc_map", {}).get(vid) or {}):
                    store.inv_move(wid, lv["npc_map"][vid][nm], pid)
                feed.append({"k": "deed", "who": wmod._display(pid, people), "pid": pid,
                             "text": f"тянет что-то из добра ({wmod._display(vid, people)}) — ты это ВИДИШЬ"})
                st.memory.add(f"я взял(а) чужое ({nm}) у {lv['names'].get(vid, vid)}",
                              lv["clock"], 0.6, about=[vid])
                if vid in w.npc_minds:
                    w.npc_minds[vid].memory.add(f"меня обокрали — пропало {nm}", lv["clock"], 0.7, about=[pid])
                deeds_mod.record(pid, "theft", obj=vid, place=lv["place"],
                                 witnesses=[PLAYER], data={"what": nm})
                _pc_remember(f"видел, как {wmod._display(pid, people)} обокрал {wmod._display(vid, people)}",
                             0.5, about=[pid, vid])

    who = wmod._display(pid, people)
    said = False
    spoke = []
    for a in d.get("actions") or []:
        if isinstance(a, dict) and a.get("tool") == "say" and str(a.get("text") or "").strip():
            tgt = str(a.get("to") or "")
            tid = (w.aliases or {}).get(tgt.strip().lower(), tgt)
            txt = _trim_text(str(a["text"]), 180)
            if not say_ok(txt):
                continue
            said = True
            if tid == PLAYER and _player_in_scene(zones_l, pid, w, lv):
                conv_note_say(lv, pid, PLAYER, txt, w.bodies[pid].place)
                address.append({"npc": pid, "who": who, "text": txt})
                pc.memory.add(f"{who} обратился ко мне: «{txt[:100]}»", _mt(), 0.4, about=[pid])
                spoke.append(f"я сам(а) заговорил(а) с чужаком: «{txt[:60]}»")
                st.memory.add(f"я сам(а) заговорил(а) с чужаком: «{txt[:80]}»",
                              lv["clock"], 0.45, about=[PLAYER])
                lv.setdefault("awaiting", []).append(pid)
            else:
                conv_note_say(lv, pid, tid, txt, w.bodies[pid].place)
                zn_by_place = {z["name"]: z for z in zones_l}
                sp_place = w.bodies[pid].place
                pl_place = w.bodies[PLAYER].place if PLAYER in w.bodies else sp_place
                plz = zn_by_place.get(pl_place)
                if plz is None and _S.get("inside"):
                    plz = room_center(zones_l)
                elif plz is None and zones_l and not _S.get("inside"):
                    plz = {"id": "__outside__"}
                ev = _S.get("eaves") or {}
                boost = 1 if (ev.get("place") == sp_place
                              and ev.get("loc") in (None, lv.get("loc"))
                              and lv["clock"] <= ev.get("until", -1)) else 0
                tier, disp, mw = _overheard(
                    txt, plz or {"id": pl_place},
                    zn_by_place.get(sp_place, {"id": sp_place}),
                    sp_place, f"hear|{lv['clock']}|{pid}", boost=boost)
                if tier is None:
                    lv["murmur"] = lv.get("murmur", 0) + 1
                else:
                    feed.append({"k": "speech", "who": who, "tier": tier,
                                 "to": (wmod._display(tid, people) if tid in people
                                        else lv["names"].get(tid, tgt)),
                                 "text": disp})
                    pc.memory.add(f"слышал в «{lv['place']}»: {who} — {disp[:90]}",
                                  _mt(), mw, kind="heard", about=[pid])
                spoke.append(f"сказал(а) {lv['names'].get(tid, tgt)}: «{txt[:50]}»")
                if tid in w.npc_minds and ((not zones_l) or w.bodies[tid].place == w.bodies[pid].place):
                    _gossip(st, lv["names"].get(pid, pid), w.npc_minds[tid])
                if tid in w.npc_minds:
                    w.npc_minds[tid].memory.add(
                        f"ко мне обратился {who}: «{txt[:80]}» — стоит ответить",
                        lv["clock"], 0.55, about=[pid])
                # Symmetric NPC overheard memory (Pillar 1/2): co-present bystanders hear the
                # same spatial audibility tier & cutout as the player; write at L1 (adjacent)
                # or L2 when self-referenced, capped per listener per tick to avoid memory spam.
                from aidnd.server.play.engine.attention.salience import _self_reference_boost

                sp_zone = zn_by_place.get(sp_place, {"id": sp_place})
                sp_name = lv["names"].get(pid, who)
                oh_counts = lv.setdefault("_oh_tick", {})
                for oid in order:
                    if oid in (pid, tid) or oid not in w.npc_minds:
                        continue
                    if oh_counts.get(oid, 0) >= 2:
                        continue
                    oz = _listener_zone(oid, w, lv, zones_l)
                    o_tier, _ = audibility_weight(oz, sp_zone, PB["sound_voice"])
                    if o_tier == "L1" or (
                        o_tier == "L2" and _self_reference_boost(txt, w.npc_minds[oid], PB) > 0
                    ):
                        if record_npc_overheard(
                            pid, oid, w.npc_minds[oid], sp_name, txt, o_tier,
                            clock=lv["clock"], place=sp_place,
                        ):
                            oh_counts[oid] = oh_counts.get(oid, 0) + 1

    for a in d.get("actions") or []:
        if isinstance(a, dict) and a.get("tool") == "promise" and a.get("to"):
            to_id = (w.aliases or {}).get(str(a["to"]).strip().lower(), str(a["to"]))
            wtok = _tokens_ru(str(a.get("where") or ""))
            spot = next((k for k in _S["geom"]["keys"]
                         if wtok and _tokens_ru(k["label"]) & wtok), None)
            deeds_mod.promise_make(pid, to_id, str(a.get("what") or ""),
                                   str(a.get("when") or ""), str(a.get("where") or ""),
                                   spot["node"] if spot else None,
                                   spot["label"] if spot else str(a.get("where") or ""),
                                   witnesses=[o for o in order if o != pid])
            feed.append({"k": "deed", "who": who, "pid": pid,
                         "text": f"даёт слово: {str(a.get('what') or '')[:60]}"})

    if any(isinstance(a, dict) and a.get("tool") == "attack" for a in d.get("actions") or []):
        lv["salient"] = f"{who} бросается в драку!"

    owner = next((wk for wk in (lv.get("workers") or ()) if wk in order), None)
    if owner and owner != pid:
        for a in d.get("actions") or []:
            if isinstance(a, dict) and a.get("tool") == "use" and a.get("item"):
                itm = next((i for i in w.ground.get(w.bodies[pid].place, [])
                            if i.name == a["item"] and i.satisfies == "hunger"), None)
                if itm is not None and store.purse_get(wid, pid) >= 2:
                    store.purse_add(wid, pid, -2)
                    store.purse_add(wid, owner, 2)
                    if random.Random(f"pay|{pid}|{lv['clock']}").random() < 0.3:
                        feed.append({"k": "deed", "who": wmod._display(pid, people), "pid": pid,
                                     "text": f"кидает пару монет за {a['item']}"})

    acted = "; ".join(evs + spoke)
    lv["last"][pid] = acted[:110] or "—"
    lv["hist"].setdefault(pid, []).append(acted[:80])
    does = (d.get("does") or "").strip()
    if does and not said:
        feed.append({"k": "deed", "who": who, "pid": pid, "text": does[:150]})


def _live_tick(people) -> tuple:
    from aidnd.server.play.engine import deeds as _deeds
    from aidnd.server.play.engine.quests import foreshadow as _fore

    wmod = _w()
    lv, mgr = _S["live"], wmod._model()
    w = lv["world"]
    # Standing OUTSIDE a building's closed door: indoor occupants behind walls do NOT play out
    # their tabletop actions/dialogue onto the street. Only outdoor passersby and muffled hum!
    if lv.get("bid") and not _S.get("inside"):
        from aidnd.server.play.engine.core import _met, _scene_descriptors
        from aidnd.server.play.engine.worldsim import _transit_node

        feed = []
        _gt_now = _gt()
        tr_pids = [
            pid for pid, row in (_S.get("transit") or {}).items()
            if pid in people and _transit_node(row, _gt_now) == lv["loc"]
        ]
        if tr_pids:
            tr_desc = _scene_descriptors(people, tr_pids)
            met = _met()
            for pid in tr_pids[:2]:
                who = people[pid].name if pid in met else tr_desc.get(pid, wmod._display(pid, people))
                feed.append({"k": "deed", "who": who, "pid": pid,
                             "text": "проходит мимо по улице, не задерживаясь"})
        indoor_n = sum(1 for pid in w.npc_minds if not w.bodies[pid].down())
        if indoor_n >= 2:
            feed.append({"k": "deed", "who": "",
                         "text": "из-за закрытой двери доносится приглушённый гул голосов"})
        lv["clock"] += 1
        _gt_add(PB["live_tick_min"])
        _pc_save()
        return feed, []

    inz = lv.get("zone_places")
    order = [
        pid
        for pid in w.npc_minds
        if not w.bodies[pid].down()
        and (w.bodies[pid].place in inz if inz else w.bodies[pid].place == lv["place"])
    ]
    random.Random(f"tick|{lv['clock']}").shuffle(order)

    _plan_missing_agendas(order, w, lv, mgr)
    ctx, zones_l, zmap = _build_tick_ctx(order, people, w, lv, _deeds)

    conv_tick(lv, lambda m: w.bodies[m].place if m in w.bodies else None)
    salient = lv.pop("salient", None)
    tension = _update_tension(lv, salient)
    if salient and "чужак" not in str(salient):
        from aidnd.server.play.engine.pc.luck import _pc_inspire

        _pc_inspire()
    pc_said = lv.pop("pc_said", None)
    pc_heard: dict = {}
    if pc_said and PLAYER in w.bodies:
        zn_by_place = {z["name"]: z for z in zones_l} if zones_l else {}
        pz = (zn_by_place.get(w.bodies[PLAYER].place)
              or (room_center(zones_l) if zones_l else None))
        pc_heard = _pc_heard(pz, order, lambda p: w.bodies[p].place, zn_by_place, zones_l)

    oaths, oaths_due = {}, set()
    for d_ in _deeds.promises_active():
        if d_["actor"] in w.npc_minds:
            oaths[d_["actor"]] = _deeds.promise_line(d_, lv["names"])
            if d_["data"].get("due") == _phase():
                oaths_due.add(d_["actor"])
    fore = _fore.lines(order)
    fore_impulse = set(fore)
    for _gpid, _gln in _fore.open_lines(order).items():
        fore.setdefault(_gpid, _gln)

    attn_events = collect_tick_events(
        lv, w, zones_l, lv["clock"], salient=salient, pc_said=pc_said,
    )
    impulses, greet_target, greeted = _score_impulses(
        order, w, lv, inz, salient, pc_heard, oaths_due, fore_impulse,
        attn_events=attn_events, zones_l=zones_l,
    )
    ranked_imp = sorted(order, key=lambda p: -impulses[p][0])
    actors = _select_actors(ranked_imp, impulses, lv)
    actor_set = set(actors)
    for pid in order:
        if pid not in actor_set:
            st_bg = w.npc_minds[pid]
            _decay_needs(st_bg)
            _decay_emotion(st_bg)
            advance_agendas(st_bg, w)

    ctx["convs"] = {pid: b for pid in actors if (b := conv_block(lv, pid, lv["names"]))}
    if salient:
        ctx["event"] = salient
    elif tension >= _TENSION_ACTIVE:
        cause = lv.get("tension_cause") or "недавняя угроза"
        ctx["event"] = (
            f"В зале всё ещё висит тяжёлое напряжение ({cause}). "
            "Пустых бесед нет — хозяева и смелые держат нарушителя на прицеле, требуя убрать сталь или уйти."
        )
    ctx["oaths"] = oaths
    ctx["foreshadow"] = fore
    ctx["newcomer"] = {gp: ("новоприбывший гость" if nc == PLAYER
                            else lv["names"].get(nc, "новоприбывший"))
                       for gp, nc in greet_target.items()}
    ctx["market"] = _market_view(order, people, lv)
    ctx["pc_said"] = {pid: pc_said for pid in pc_heard} if pc_said else {}

    decisions = _run_decision_waves(
        actors, w, lv, ctx, mgr, pc_heard, attn_events=attn_events, zones_l=zones_l,
    )
    for _gp, _nc in greet_target.items():
        _gd = decisions.get(_gp)
        if _gd is not None and _greeted_toward(_gd, _nc, w):
            greeted.add(_nc)

    _log_scene_debug(actors, order, decisions, impulses, w, lv, ctx, zones_l)

    feed, address = _S["live"].pop("churn", []), []
    if not _S.get("inside"):
        from aidnd.server.play.engine.core import _met, _scene_descriptors
        from aidnd.server.play.engine.worldsim import _transit_node

        _gt_now = _gt()
        tr_pids = [
            pid for pid, row in (_S.get("transit") or {}).items()
            if pid in people and _transit_node(row, _gt_now) == lv["loc"]
        ]
        if tr_pids:
            tr_desc = _scene_descriptors(people, tr_pids)
            met = _met()
            for pid in tr_pids[:2]:
                who = people[pid].name if pid in met else tr_desc.get(pid, wmod._display(pid, people))
                feed.append({"k": "deed", "who": who, "pid": pid,
                             "text": "проходит мимо по улице, не задерживаясь"})

    topics = lv.setdefault("topics", [])
    pc = _pc()

    def _say_ok(txt: str) -> bool:
        sig = frozenset(list(_tokens_ru(txt))[:6])
        if sig and any(len(sig & s) >= max(2, len(sig) // 2 + 1) for s in topics):
            return False
        topics.append(sig)
        del topics[:-12]
        return True

    used_items: set = set()
    lv["_oh_tick"] = {}
    for pid in actors:
        d = decisions[pid]
        if d is None:
            continue
        _apply_actor_turn(pid, d, order, people, w, lv, zones_l, pc, _deeds,
                          feed, address, used_items, _say_ok)

    _npc_trade_step(people, order, decisions, lv, feed)
    if lv.pop("murmur", 0):
        feed.append({"k": "deed", "who": "зал", "text": "за столами гудит негромкий говор"})
    if not feed:
        amb = _idle_ambient(w, zones_l, order, lv["zone_ids"])
        if amb:
            feed.append({"k": "deed", "who": "зал", "text": amb})
    if zones_l:
        for pid in order:
            zmap[pid] = lv["zone_ids"].get(w.bodies[pid].place)
    lv["clock"] += 1
    _gt_add(PB["live_tick_min"])
    _pc_save()
    for pid in order:
        _npc_save(pid)
    return feed, address
