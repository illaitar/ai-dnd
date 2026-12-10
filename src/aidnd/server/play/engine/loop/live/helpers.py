"""Pure Ring-A live-scene helpers: body projection, audibility/overheard, affordances,
surface projection, churn diff, familiarity/greet pass-throughs, and LOD actor selection.

Key functions
-------------
_body_power / _activity_of / _body_attention / _body_faction : Entity → Body attributes.
_overheard / _player_in_scene / _idle_ambient : Spatial sound & direct-address gates.
_live_affordances / _npc_surface / _work_lift / _afford_need : Venue & surface signals.
_pc_said_impulse / _pc_heard / _pick_rumor / _salient / _churn_items : Scene cues & churn.
_active_budget / _select_actors : LOD actor budget & round-robin selection.
"""

from __future__ import annotations

import math

from aidnd import society
from aidnd.mind import Item as MItem
from aidnd.mind import attention as _attn
from aidnd.mind import social as _social
from aidnd.server.play.engine.core import (
    _S,
    PB,
    PLAYER,
    _display,
    _gt,
    _phase,
    _store,
    _wid,
)
from aidnd.server.play.engine.sound import audibility, audible_ambient, overheard_line, room_center


def _body_power(cfg) -> float:
    """Combat power for a Body from the entity's `skills.combat` (§3.5 → C7). Replaces the
    flat 1.0 every NPC carried. Un-enriched row (no skills) → 1.0 fallback (legacy parity)."""
    combat = (getattr(cfg, "skills", None) or {}).get("combat")
    return float(combat) if combat is not None else 1.0


def _activity_of(state, gt: int) -> str:
    """Play-side call-through (U5): resolves the day phase from the play clock and delegates to
    aidnd.mind.attention._activity_of."""
    return _attn._activity_of(state, gt, _phase(gt))


def _body_attention(cfg, state=None, _activity=None) -> float:
    """Play-side call-through (U5): supplies the play clock (_gt/_phase) to the moved
    aidnd.mind.attention._body_attention only when the runtime derivation is actually needed."""
    if _activity is None and state is not None:
        gt = _gt()
        return _attn._body_attention(cfg, state, gt=gt, phase=_phase(gt))
    return _attn._body_attention(cfg, state, _activity=_activity)


def _body_faction(cfg) -> str:
    """Faction for a Body = the primary allegiance group (§3.3 → C3), else 'town'."""
    al = getattr(cfg, "allegiances", None) or []
    return al[0].get("group", "town") if al else "town"


def _overheard(text, player_zone, speaker_zone, zone_name, seed, boost=0):
    """(tier_int|None, display_text, mem_weight) for a conversation line the player
    overhears — spatial audibility tier drives the fidelity (docs/sound-attention.md)."""
    tier = audibility(player_zone, speaker_zone, PB["sound_voice"], boost=boost)
    if tier is None:
        return None, "", 0.0
    disp, w = overheard_line(text, tier, zone_name, seed)
    return int(tier[1]), disp, w


def _player_in_scene(zones_l, pid, w, lv) -> bool:
    """Gate: may `pid` address the player DIRECTLY ('— тебе')? Only if the player is actually
    present in the scene (inside the building, not merely approaching/at the door) AND within
    conversational proximity — same zone, or L1 (near) via the existing audibility() tiering."""
    if lv.get("bid") and not _S.get("inside"):
        return False
    if PLAYER not in w.bodies:
        return False
    if not zones_l:
        return True
    zn_by_place = {z["name"]: z for z in zones_l}
    p_place, s_place = w.bodies[PLAYER].place, w.bodies[pid].place
    pz = zn_by_place.get(p_place)
    if pz is None:
        pz = room_center(zones_l) or {"id": p_place}
    tier = audibility(pz, zn_by_place.get(s_place, {"id": s_place}), PB["sound_voice"])
    return tier == "L1"


def _idle_ambient(w, zones_l, order, zone_ids) -> str:
    """Audible soundscape around the player's CURRENT position — authored zone sources +
    occupancy crowd murmur (sound/ambient.py)."""
    if not zones_l or PLAYER not in w.bodies:
        return ""
    lz = (next((z for z in zones_l if z.get("id") == zone_ids.get(w.bodies[PLAYER].place)), None)
          or room_center(zones_l))
    if lz is None:
        return ""
    occ: dict = {}
    for pid in order:
        zid = zone_ids.get(w.bodies[pid].place)
        if zid:
            occ[zid] = occ.get(zid, 0) + 1
    return "; ".join(audible_ambient(zones_l, lz, occ))


_LIVE_GAP = PB["live_gap_s"]

_NEED_ITEM = {
    "hunger": "горячая похлёбка",
    "comfort": "кружка эля у очага",
    "fatigue": "тюфяк наверху",
    "purpose": "дело по хозяйству",
    "social": "застольная беседа",
    "wealth": "честный заработок",
    "novelty": "новые лица",
}


def _live_affordances(bid) -> list:
    """What location satisfies needs — FROM UNIFIED place catalog (society.advertises per
    building fact sheet): same needs ads that bring residents here. Street — novelty/bustle."""
    if not bid:
        return [MItem("уличная суета", 0.15, satisfies="novelty")]
    data = (_store().get_building(_wid(), bid) or {}).get("data") or {}
    out = [
        MItem(_NEED_ITEM.get(need, need), min(0.4, round(rate * 1.8, 2)), satisfies=need)
        for need, rate in society.advertises(data).items()
    ]
    return out or [MItem("уличная суета", 0.15, satisfies="novelty")]


_SQUALOR_HINTS = ("оборван", "грязн", "рвань", "лохмот")


def _npc_surface(p) -> dict:
    """Project a Townsperson's persona onto the visible surface the mind's appraisal reads."""
    per = p.persona or {}
    look = per.get("look") if isinstance(per.get("look"), dict) else {}
    squalor = round(min(1.0, max(0.0, 0.55 - p.appearance)), 2)
    clothing = str(look.get("clothing") or "").lower()
    if any(hint in clothing for hint in _SQUALOR_HINTS):
        squalor = round(min(1.0, squalor + 0.35), 2)
    return {
        "race": str(per.get("race") or "человек").strip() or "человек",
        "squalor": squalor,
        "marks": list(look.get("marks") or []),
    }


def _work_lift(pid, workers, info: str, gt: int) -> float:
    """On-shift 'keep working' lift: a worker at their workplace during open hours."""
    from aidnd.server.play.engine import open_hours

    if pid in workers and open_hours.is_open(info or "", gt):
        return PB["workplace_purpose_lift"]
    return 0.0


_PC_SAID_TIER = {"L1": 1.0, "L2": 0.65, "L3": 0.4}


def _pc_said_impulse(tier: str) -> float:
    """Tier-scaled pull to react to the player's spoken line."""
    return round(PB["pc_said_impulse"] * _PC_SAID_TIER.get(tier, 0.0), 2)


def _pc_heard(pz, order, place_of, zn_by_place, zones_l) -> dict:
    """Present NPCs who hear the player's spoken line, tier by audibility."""
    heard = {}
    for pid in order:
        if not zones_l:
            heard[pid] = "L1"
            continue
        nz = zn_by_place.get(place_of(pid), {"id": place_of(pid)})
        t = audibility(pz, nz, PB["sound_voice"]) if pz else None
        if t:
            heard[pid] = t
    return heard


def _pick_rumor(pool, seed_key, heat: dict, hot: float):
    """Rotated pick from the NON-hot subset of `pool`."""
    avail = [r for r in pool if heat.get(r, 0.0) < hot]
    return avail[hash(seed_key) % len(avail)] if avail else None


def _afford_need(afford: dict, zone_kind: str, is_post: bool) -> tuple[str | None, float]:
    """(need, rate) a zone object should satisfy: at a worker's post, purpose wins."""
    if not afford:
        return None, 0.0
    if is_post and afford.get("purpose", 0) > 0:
        return "purpose", afford["purpose"]
    need, rate = max(afford.items(), key=lambda kv: kv[1])
    if need == "fatigue" and zone_kind not in ("beds", "cell"):
        need = "comfort"
    return need, rate


_RU_COUNT = {1: "один", 2: "двое", 3: "трое", 4: "четверо", 5: "пятеро", 6: "шестеро"}


def _ru_count(n: int) -> str:
    """Small RU count word for the churn summary; fallback «N человек» past шестеро."""
    return _RU_COUNT.get(n, f"{n} человек")


def _salient(pid, people, active_givers: set, active_targets: set) -> bool:
    """Is this joiner/leaver worth a NAMED churn line?"""
    p = people.get(pid)
    if p is None:
        return False
    st = p.state
    return (
        PLAYER in st.relationships
        or pid in active_givers
        or pid in active_targets
        or p.role == "стражник"
        or st.hp < st.config.max_hp
    )


def _churn_items(prev_who, here, people, active_givers: set, active_targets: set) -> list[dict]:
    """Diff prev occupant set vs new → feed items: NAMED for salient, summary for background."""
    prev_s, here_s = set(prev_who or ()), set(here or ())
    joined = [p for p in (here_s - prev_s) if p in people]
    left = [p for p in (prev_s - here_s) if p in people]
    cap = PB["churn_named_max"]
    out: list[dict] = []
    for pids, arriving in ((joined, True), (left, False)):
        if not pids:
            continue
        sal = [q for q in pids if _salient(q, people, active_givers, active_targets)]
        named = sal[:cap]
        for q in named:
            verb = "вошёл(ла) в зал" if arriving else "поднялся(лась) и вышел(ла)"
            hint = ", ищет тебя взглядом" if (q in active_givers and arriving) else ""
            out.append({"k": "deed", "who": _display(q, people), "pid": q,
                        "text": f"{verb}{hint}"})
        rest = len(pids) - len(named)
        if rest == 1:
            phrase = "народ прибывает — вошёл один" if arriving else "зал редеет — вышел один"
        elif rest > 1:
            phrase = (f"народ прибывает — вошли {_ru_count(rest)}" if arriving
                      else f"зал редеет — вышли {_ru_count(rest)}")
        else:
            phrase = None
        if phrase:
            out.append({"k": "deed", "who": "зал", "text": phrase})
    return out


_MUST_WHY = frozenset({"событие", "долг ответа", "слово", "тень дела", "эмоция",
                       "услышал чужака", "новичок"})


def _greet_impulse(sociability: float) -> float:
    return _social._greet_impulse(sociability)


def _accrue_familiarity(st, other_id: str) -> None:
    _social._accrue_familiarity(st, other_id)


def _greeted_toward(d: dict, newcomer: str, w) -> bool:
    return _social._greeted_toward(d, newcomer, w)


def _pick_newcomer(st, others, greeted: set) -> str | None:
    return _social._pick_newcomer(st, others, greeted)


def _active_budget(present: int) -> int:
    """LOD: how many NPCs get an LLM decision this tick, by crowd size."""
    if present <= PB["live_full_upto"]:
        return present
    return max(PB["live_full_upto"],
               min(PB["live_active_cap"], int(math.ceil(present * PB["live_active_ratio"]))))


def _select_actors(ranked_imp: list, impulses: dict, lv: dict) -> list:
    """Pick this tick's LLM actors (LOD layers): salient actors always think; background rotates."""
    present = len(ranked_imp)
    budget = _active_budget(present)
    if present <= budget:
        return ranked_imp
    must_ranked = [p for p in ranked_imp if impulses[p][1] in _MUST_WHY]
    hard = PB["live_hard_cap"]
    if len(must_ranked) >= hard:
        return must_ranked[:hard]
    must = set(must_ranked)
    bg = sorted((p for p in ranked_imp if p not in must), key=str)
    slots = max(0, budget - len(must))
    if bg and slots < len(bg):
        cur = lv.get("rot_cursor", 0) % len(bg)
        picked = {bg[(cur + i) % len(bg)] for i in range(slots)}
        lv["rot_cursor"] = (cur + slots) % len(bg)
    else:
        picked = set(bg)
    keep = must | picked
    return [p for p in ranked_imp if p in keep]
