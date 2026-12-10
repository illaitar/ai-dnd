"""Dialogue domain (handlers /talk /say) — split from world.py (docs/loop.md). Introductions, lines; tone
of player's words → relationships/trust/fear/emotions. NPC voice — service world._voice.

Key functions
-------------
talk(request)  [POST /api/play/talk] : the player walks up to an NPC — first contact reveals the
    name, marks the NPC as busy in this conversation, seeds a 'social' need bump, writes the
    introduction into both memories, materializes the NPC's visible gear, and returns the portrait
    + relationship + topic snapshot. Advances the world by PB['talk_min']. Greeting only — no
    contract card; if the NPC has a pending errand it's stashed (_S['pending_offer']) and merely
    HINTED at in the greeting (voice._voice has_offer=True).
say(request)   [POST /api/play/say] : one spoken line to the current NPC — tone of the player's
    words shifts affinity/trust/fear/emotion; the NPC answers in its own voice (world._voice) and
    both sides remember it. If the player's words show interest in work (_WORK_INTEREST_RE) AND an
    errand is stashed for this NPC, the «Уговор» contract card is attached here instead.
npc_card(request) [POST /api/play/npc] : view-only NPC card (portrait, acquainted, relationship,
    remembered history) — no world tick, no side effects on the conversation.
"""

from __future__ import annotations

import os
import re

import anyio
from fastapi import Request

from aidnd.inference import LLMBadOutput, LLMUnavailable
from aidnd.server.play.engine.core import (
    _PORT_DIR,
    _S,
    PB,
    PLAYER,
    _display,
    _emo,
    _gt,
    _gt_add,
    _here_settled,
    _met,
    _mt,
    _npc_save,
    _pc,
    _pc_hp,
    _pc_remember,
    _portrait_url,
    _store,
    _topics_for,
    _wid,
    router,
)
from aidnd.server.play.engine.resolve import _voice
from aidnd.server.play.engine.world import _play, _scene_dict, _world_tick_fast
from aidnd.server.play.handlers.freeform import _say_aloud
from aidnd.server.play.handlers.trade import _wares_price
from aidnd.server.play.mechanics.contracts import (
    _contract_offer,
    _contract_on_talk,
    _contracts_targeting,
    _warn_contract_target,
)
from aidnd.server.play.mechanics.items import (
    _ROLE_NODE,
    _materialize_npc,
    _npc_cap,
    _npc_sees,
    _pc_coins,
)

_GNAW_BEATS = {"foreshadow", "offered", "active"}          # live-arc beats — not queued-pending/closed/expired
_GNAW_STATUSES = ("queued", "offered", "board", "active")


def _gnaw_for(npc: str) -> str | None:
    """Card-level signal that `npc` is a live sift giver (severe playtest bug: the card read only
    'спокойное' — zero visible clue). Foreshadow.open_lines() already feeds his TROUBLE into his mind
    prompt (Fix D) — this is the cheap, honest CARD-level counterpart: the same foreshadow line
    (or, failing that, the pitch's first clause) surfaced straight into the talk/card payload,
    alongside the existing init/role/aff fields."""
    for status in _GNAW_STATUSES:
        for ct in _store().contracts(_wid(), status):
            if ct.get("src") != "sift" or ct.get("giver") != npc:
                continue
            if (ct.get("arc") or {}).get("beat") not in _GNAW_BEATS:
                continue
            line = (ct.get("framer") or {}).get("foreshadow") or ct.get("pitch") or ""
            if not line:
                continue
            return re.split(r"[.!?,]", line, maxsplit=1)[0].strip() or None
    return None


def _price_line(p, cr2b, loc) -> str | None:
    """Ground price/lodging talk in code truth (same arithmetic as /wares) — but ONLY for the NPC
    who actually works at the building the player is standing in; random townsfolk keep free-speech
    gossip, ungrounded (no injection, no lodging/wares talk)."""
    bid = (cr2b or {}).get(loc)
    if not bid or p.work != bid:
        return None
    clauses = []
    data = (_store().get_building(_wid(), bid) or {}).get("data") or {}
    if "lodging" in (data.get("services") or []):
        clauses.append(f"ночлег: {PB['rest_cost']} зм за ночь")
    if p.role in _ROLE_NODE:
        _materialize_npc(p.id, "visible")
        _materialize_npc(p.id, "pockets")
        rel = p.state.relationships.get(PLAYER, {"affinity": 0.0})
        greed = p.state.config.traits.get("greed", 0.5)
        wares = []
        for r in _store().inventory(_wid(), p.id):
            it = _store().get_item(r["item_id"])
            if not it or it["kind"] in ("key", "valuable"):
                continue  # keys and personal valuables are not for sale — same as /wares
            seen = _npc_sees(it, _npc_cap(p), p.id)
            price = _wares_price(it, seen, rel, greed)
            wares.append(f"{it['name']}: {price} зм")
        if wares:
            clauses.append(", ".join(wares[:3]))
    return "; ".join(clauses) or None


# Player's words signal interest in work/errands — gates the «Уговор» card reveal in say().
_WORK_INTEREST_RE = re.compile(
    # asking about WORK/business — deliberately NOT bare "дел[оа]" (that matches the greeting "как дела")
    r"работ|заработ|подработ|на[её]м|поручен|задани|дельц"
    r"|(?:по|за|о|какое|что за)\s+дел|помо(?:чь|гу|жешь|щь)|ищу зара",
    re.IGNORECASE,
)

_APOLOGY_RE = re.compile(
    r"(прости|извини|виноват|не хотел|погорячил|помирим|мир\b|зря я)",
    re.IGNORECASE,
)


@router.post("/api/play/talk")
async def talk(request: Request):
    npc = (await request.json()).get("npc")
    return await anyio.to_thread.run_sync(_talk_sync, npc)


def _talk_sync(npc):
    _city, people, crof_, _cr2b, loc_ = _play()
    if npc not in people:
        return {"error": "нет такого"}
    if npc not in _here_settled(loc_, crof_):  # interaction surface: a transit walker is not a talk target
        return {"error": "его здесь нет — говорить можно с тем, кто рядом"}
    p = people[npc]
    first = npc not in _met()
    _pc().rel(npc)  # spoke = met (name revealed)
    _S["dlg"] = npc  # world knows: stranger is busy IN THIS conversation
    lv = _S.get("live")
    if lv:  # scene sees the player's action
        lv["last"][PLAYER] = f"подошёл и заговорил с {p.name}"
        lv["pc_spoke"] = True
        from aidnd.server.play.engine.convo import conv_note_say
        zplace = lv["world"].bodies[PLAYER].place if PLAYER in lv["world"].bodies else None
        conv_note_say(lv, PLAYER, npc, "(подходит и заговаривает)", zplace)
    _gt_add(PB["talk_min"])
    st = p.state
    st.needs["social"] = max(st.needs.get("social", 0.0), 0.4)
    _materialize_npc(npc, "visible")  # visible (gear+keys) — real items
    rel = st.relationships.get(PLAYER, {"affinity": 0.0, "trust": 0.0, "fear": 0.0})
    per = p.persona or {}
    emo = _emo(st)
    ports = {
        e: "/portraits/" + path
        for e, path in (p.portraits or {}).items()
        if os.path.exists(os.path.join(_PORT_DIR, path))
    }
    known = [
        m.text
        for m in _pc().memory.recall(f"{p.name} {p.role}", now=_mt(), k=3)
        if npc in (m.about or [])
    ]  # what the player KNOWS about this person
    try:
        from aidnd.server.play.engine.quests.offer import emergent_offer

        offer = emergent_offer(npc)             # emergent quest outranks improvised while live
        if offer is None:
            offer = _contract_offer(npc)  # he might have business with you (from agenda) — not shown yet
    except (LLMUnavailable, LLMBadOutput):  # without the model, we don't pretend (principle 1)
        raise
    except Exception:  # noqa: BLE001 — other request failures don't break dialogue
        offer = None
    pending = _S.setdefault("pending_offer", {})
    if offer:
        pending[npc] = offer  # stashed — say() reveals it once the player asks about work
    has_offer = bool(pending.get(npc))
    offer_pitch = (pending.get(npc) or {}).get("pitch") or None
    gnl = None
    active_pitch = None
    for _ct in _store().contracts(_wid(), "active"):
        if _ct.get("src") != "sift" or _ct.get("giver") != npc:
            continue
        active_pitch = active_pitch or _ct.get("pitch")  # he's already agreed — keep his own quest in mind
        if _ct.get("giver_next_line"):
            gnl = _ct["giver_next_line"]
            data = {k: v for k, v in _ct.items() if k not in ("id", "status")}
            data.pop("giver_next_line", None)           # spoken once
            _store().save_contract(_wid(), _ct["id"], "active", data)
            break
    line = _voice(p, rel, "greet", has_offer=has_offer, offer_pitch=offer_pitch,
                  twist_line=gnl, active_pitch=active_pitch)
    if first:  # record first-contact memory AFTER greeting so _voice sees true first contact
        st.memory.add("незнакомец (игрок) подошёл и заговорил со мной", _mt(), 0.4, about=[PLAYER])
        _pc_remember(f"я познакомился с {p.name} ({p.role})", 0.45, about=[npc])
        _npc_save(npc)
    return {
        "name": p.name,
        "role": p.role,
        "init": p.name[0],
        "color": "#8a6fae",
        "aff": round(rel.get("affinity", 0), 2),
        "trust": round(rel.get("trust", 0), 2),
        "fear": round(rel.get("fear", 0), 2),
        "emotion": emo,
        "portrait": _portrait_url(p, emo),
        "portraits": ports,
        "sex": per.get("sex"),
        "age": per.get("age"),
        "origin": per.get("origin"),
        "look": (per.get("look") or {}).get("clothing") or None,
        "keys": [k["name"] for k in (p.keys or [])],
        "crafter": p.role in _ROLE_NODE,
        "recipe": _ROLE_NODE.get(p.role),
        "known": known,
        "gt": _gt(),
        "topics": _topics_for(p),
        "line": line,
        "twist_line": gnl,
        "gnaw": _gnaw_for(npc),
    }


@router.post("/api/play/say")
async def say(request: Request):
    b = await request.json()
    return await anyio.to_thread.run_sync(_say_sync, b)


def _say_sync(b: dict):
    _city, people, crof_, cr2b, loc_ = _play()
    npc = b.get("npc")
    text = str(b.get("text", ""))
    if not npc:  # no addressee — speak aloud to whoever's in earshot (same path as /act freeform speech)
        sc = _scene_dict(_city, people, crof_, cr2b, loc_)
        res = _say_aloud(text, sc)
        _pc_remember(f"я: {text[:80]}", 0.2)
        t = _world_tick_fast()  # crowd reaction defers to the client's next /live (streamed)
        return {**res, **t, "gt": _gt(), "coins": _pc_coins(), "hp": _pc_hp()}
    if npc not in people:
        return {"error": "нет такого — рядом никого с таким именем"}
    if npc not in _here_settled(loc_, crof_):  # interaction surface: a transit walker isn't a talk partner
        return {"error": "он уже не рядом — разговор оборвался"}
    p = people[npc]
    rel_view = p.state.relationships.get(PLAYER) or {
        "affinity": 0.0, "trust": 0.0, "fear": 0.0, "anchored": False,
    }
    _S["dlg"] = npc  # conversation continues
    lv = _S.get("live")
    if lv:  # scene sees: stranger talks (line — in conversation-object)
        lv["last"][PLAYER] = f"беседует с {p.name}: «{text[:50]}»"
        lv["pc_spoke"] = True
        from aidnd.server.play.engine.convo import conv_note_say
        zplace = lv["world"].bodies[PLAYER].place if PLAYER in lv["world"].bodies else None
        conv_note_say(lv, PLAYER, npc, text[:100], zplace)
    _gt_add(PB["talk_min"])
    pending = _S.setdefault("pending_offer", {})
    stashed = pending.get(npc)
    if stashed is None:  # not stashed by talk() in this session (e.g. say() called directly) —
        from aidnd.server.play.engine.quests.offer import emergent_offer  # look up the real offer

        stashed = emergent_offer(npc)
        if stashed:
            pending[npc] = stashed
    offer_pitch = (stashed or {}).get("pitch") or None
    active_pitch = None  # a quest he's ALREADY accepted (status 'active') — keep it in his mind
    for _ct in _store().contracts(_wid(), "active"):
        if _ct.get("src") == "sift" and _ct.get("giver") == npc and _ct.get("pitch"):
            active_pitch = _ct["pitch"]
            break
    geo_line = None
    from aidnd.server.play.engine import geo

    ga = geo.geo_answer(npc, text, _S.get("loc"))
    if ga:
        geo_line = ga["geo_line"]
        rv = ga.get("reveal")
        if rv:                                            # share only — reveal + told journal row
            from aidnd.server.play.engine.pc.hero import _mark_seen

            _mark_seen(rv["bid"], prov="told", text=rv["text"])
    price_line = _price_line(p, cr2b, loc_)
    line = _voice(p, rel_view, "reply", text, offer_pitch=offer_pitch, active_pitch=active_pitch,
                  geo_line=geo_line, price_line=price_line)
    rel = p.state.relationships.setdefault(
        PLAYER, {"affinity": 0.0, "trust": 0.0, "fear": 0.0, "anchored": False}
    )
    tone = _S.get("last_tone", "neutral")  # tone of player's words — from NPC's own lips
    angry_at_pc = (
        p.state.emotion.get("anger", 0.0) >= 0.20
        and p.state.emotion_target.get("anger") == PLAYER
    )
    scared_of_pc = rel.get("fear", 0.0) >= 0.15 or (
        p.state.emotion.get("fear", 0.0) >= 0.25
        and p.state.emotion_target.get("fear") == PLAYER
    )
    if tone == "friendly":
        if angry_at_pc or scared_of_pc:
            # Friendly chatter cannot spam a threatened/angry NPC into liking you; a real apology
            # gently cools anger/fear first.
            if _APOLOGY_RE.search(text):
                p.state.emotion["anger"] = max(0.0, p.state.emotion.get("anger", 0.0) - 0.12)
                rel["fear"] = max(0.0, float(rel.get("fear", 0.0)) - 0.05)
                if rel["affinity"] < -0.05:
                    rel["affinity"] = min(-0.05, rel["affinity"] + PB["tone_friendly_aff"] * 0.5)
        else:
            rel["affinity"] = min(1.0, rel["affinity"] + PB["tone_friendly_aff"])
    elif tone == "neutral" and (angry_at_pc or scared_of_pc) and _APOLOGY_RE.search(text):
        p.state.emotion["anger"] = max(0.0, p.state.emotion.get("anger", 0.0) - 0.10)
        rel["fear"] = max(0.0, float(rel.get("fear", 0.0)) - 0.05)
    elif tone == "rude":
        rel["affinity"] = max(-1.0, rel["affinity"] - PB["tone_rude_aff"])
        p.state.emotion["anger"] = min(1.0, p.state.emotion.get("anger", 0) + 0.2)
        p.state.emotion_target["anger"] = PLAYER
    elif tone == "threat":
        rel["affinity"] = max(-1.0, rel["affinity"] - PB["tone_threat_aff"])
        rel["fear"] = min(1.0, rel["fear"] + PB["tone_threat_fear"])
        p.state.emotion["anger"] = min(1.0, p.state.emotion.get("anger", 0) + 0.35)
        p.state.emotion_target["anger"] = PLAYER
        p.state.memory.add(f"игрок УГРОЖАЛ мне: «{text[:80]}»", _mt(), 0.8, about=[PLAYER])
    if tone in ("friendly", "rude", "threat"):
        rel["anchored"] = True                            # разговор сдвинул симпатию → медленный носитель
    p.state.memory.add(
        f"игрок сказал мне: «{text[:100]}», я ответил(а): «{line[:100]}»",
        _mt(),
        0.4,
        about=[PLAYER],
    )  # dialogue remains in NPC's memory
    _pc_remember(f"{p.name} на «{text[:60]}» ответил(а): «{line[:90]}»", 0.35, about=[npc])
    _npc_save(npc)
    emo = _emo(p.state)
    ct_done = _contract_on_talk(npc)  # befriend-contract: target bought in
    contract = None
    if _WORK_INTEREST_RE.search(text):  # player asked about work — reveal the stashed errand, if any
        contract = (_S.get("pending_offer") or {}).pop(npc, None)
        if contract:                    # the pitch is now SHOWN as the «Уговор» card → journal it
            from aidnd.server.play.engine.journal import j_beat

            look = (getattr(p, "persona", None) or {}).get("look") or {}
            j_beat(contract["id"], "offer", {
                "giver_name": p.name, "giver_role": p.role,
                "appearance": look.get("clothing") or "",
                "pitch": contract.get("pitch") or "",
            })
    # the addressed NPC's reply (`line`) was produced synchronously above; only the CROWD tick
    # defers to the client's next /live (streamed) so /say stays snappy in a crowd
    t = _world_tick_fast()
    return {
        **t,
        "line": line,
        "line_who": _display(npc, people),  # fog-aware speaker → replay names the voice, not «голос»
        "aff": round(rel["affinity"], 2),
        "trust": round(rel.get("trust", 0), 2),
        "fear": round(rel.get("fear", 0), 2),
        "emotion": emo,
        "portrait": _portrait_url(p, emo),
        "gt": _gt(),
        "contract": contract,
        "contract_done": ct_done,
        "coins": _pc_coins(),
    }


@router.post("/api/play/npc")
async def npc_card(request: Request):
    """View-only NPC card (portrait/map click) — portrait, acquainted flag, PLAYER→npc relationship,
    remembered history. No world tick, no dialogue side effects."""
    from aidnd.server.play.mechanics.party import party_ids, recruit_terms

    _city, people, crof_, _cr2b, loc_ = _play()
    npc = (await request.json()).get("npc")
    if npc not in people:
        return {"error": "нет такого"}
    p = people[npc]
    acquainted = npc in _met()
    rel = _pc().relationships.get(npc) or {"affinity": 0.0, "trust": 0.0, "fear": 0.0}
    history = [m.text for m in _pc().memory.items if npc in (m.about or [])][-6:][::-1]
    in_party = npc in party_ids()
    return {
        "name": p.name,
        "role": p.role,
        "portrait": _portrait_url(p, _emo(p.state)),
        "acquainted": acquainted,
        "rel": {
            "affinity": round(rel.get("affinity", 0.0), 2),
            "trust": round(rel.get("trust", 0.0), 2),
            "fear": round(rel.get("fear", 0.0), 2),
        },
        "history": history,
        "gnaw": _gnaw_for(npc),
        "in_party": in_party,
        "recruit_terms": None if in_party else recruit_terms(p),
        "warn_contracts": _contracts_targeting(npc),
    }


@router.post("/api/play/contract_warn")
async def contract_warn(request: Request):
    """Warn a present NPC that someone hired the player to harm or rob them."""
    _city, people, crof_, _cr2b, loc_ = _play()
    b = await request.json()
    npc = str(b.get("npc") or "")
    cid = str(b.get("contract_id") or "")
    if npc not in people or npc not in _here_settled(loc_, crof_):
        return {"error": "этого человека нет рядом"}
    res = _warn_contract_target(npc, cid)
    if res.get("error"):
        return res
    _gt_add(PB["talk_min"])
    return {**res, "gt": _gt()}
