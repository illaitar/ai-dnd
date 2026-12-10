"""Salience scoring — Pillar 2 seam on top of Pillar 1 audibility and shipped perception.

salience(E, obs) = base(type) × audibility_tier(E, obs) × relevance(E, obs) × novelty(E)

Key functions
-------------
audibility_weight(listener_zone, event_zone, loudness, pb, boost=0) -> tuple[str|None, float]
relevance(event, observer_state, actor_body, ...) -> float
salience(event, observer_state, listener_zone, ...) -> tuple[float, str|None]
rank_events(events, observer_state, listener_zone, world, ...) -> list[tuple[SceneEvent, float, str]]
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from aidnd.mind.appraisal import _race_rel, impression

from ..session.config import PB
from ..sound.audibility import audibility
from .events import SceneEvent, novelty

_BASE_KEY = {
    "steel": "attn_base_steel",
    "shout": "attn_base_shout",
    "arrival": "attn_base_arrival",
    "speech": "attn_base_speech",
    "ambient": "attn_base_ambient",
}

_TIER_KEY = {
    "L1": "attn_tier_l1",
    "L2": "attn_tier_l2",
    "L3": "attn_tier_l3",
}


def audibility_weight(
    listener_zone: dict[str, Any],
    event_zone: dict[str, Any],
    loudness: float,
    pb: Mapping[str, Any] = PB,
    boost: int = 0,
) -> tuple[str | None, float]:
    """Map Pillar 1 spatial audibility tier to Pillar 2 salience weight.

    Inaudible events return `(None, 0.0)` — the event does not exist for that listener.
    If zones lack centroids (unplaced street/minimal test room) but share the same id/name,
    `audibility()` treats distance as 0.0 (L1); otherwise unplaced falls back to L2 only when
    loudness is high (shout/steel), else inaudible.
    """
    tier = audibility(listener_zone, event_zone, loudness, boost=boost)
    if tier is None:
        if "cx" not in listener_zone or "cx" not in event_zone:
            if loudness >= 0.95:
                tier = "L2"
            else:
                return None, 0.0
        else:
            return None, 0.0
    return tier, float(pb[_TIER_KEY[tier]])


def _self_reference_boost(text: str, observer_state, pb: Mapping[str, Any]) -> float:
    """Large boost when the observer's name/surname, faction, or race is spoken."""
    if not text:
        return 0.0
    low = text.lower()
    cfg = observer_state.config
    boost = 0.0
    name = (getattr(cfg, "name", "") or "").strip().lower()
    if name:
        tokens = [t for t in name.split() if len(t) >= 3]
        if any(t[: max(3, min(5, len(t)))] in low for t in tokens):
            boost += float(pb["attn_rel_self_name"])
    race = (getattr(cfg, "race", "") or "").strip().lower()
    if race and race != "человек" and len(race) >= 3 and race[:4] in low:
        boost += float(pb["attn_rel_self_group"])
    faction = (
        getattr(cfg, "faction", "")
        or (getattr(cfg, "worldview", None) or {}).get("faction", "")
        or ""
    ).strip().lower()
    if faction and faction != "town" and len(faction) >= 3 and faction[:4] in low:
        boost += float(pb["attn_rel_self_group"])
    return boost


def relevance(
    event: SceneEvent,
    observer_state,
    actor_body=None,
    *,
    is_on_shift: bool = False,
    race_rel: dict | None = None,
    pb: Mapping[str, Any] = PB,
) -> float:
    """Compute relevance multiplier (>= 0.6) for observer toward event:
    self-reference (name/faction/race) + goal-relevance (duty/predator mark) + |impression.valence|."""
    rel = 1.0
    rel += _self_reference_boost(event.text, observer_state, pb)

    if event.target and event.target == observer_state.config.id:
        rel += float(pb["attn_rel_self_name"])

    if is_on_shift and event.kind in ("speech", "shout"):
        rel += float(pb["attn_rel_duty"])

    tr = observer_state.config.traits
    if actor_body is not None:
        predatory = (
            tr.get("greed", 0.5)
            * (1.0 - tr.get("honesty", 0.5))
            * (1.0 - 0.5 * tr.get("lawful", 0.5))
        )
        if predatory > 0.25 and getattr(actor_body, "appearance", 0.0) >= 0.45:
            rel += float(pb["attn_rel_mark"]) * float(actor_body.appearance)

        rr = _race_rel() if race_rel is None else race_rel
        imp = impression(observer_state, actor_body, rr)
        rel += abs(float(imp.valence)) * float(pb["attn_rel_impression_k"])
        # Beggar parity: a squalid unknown entering has lower arrival pull for a neutral bystander
        if event.kind == "arrival" and actor_body.id not in observer_state.relationships:
            squalor = float(getattr(actor_body, "squalor", 0.0))
            if squalor > 0.4 and abs(imp.valence) < 0.3:
                rel *= max(0.55, 1.0 - 0.35 * squalor)

    return rel


def salience(
    event: SceneEvent,
    observer_state,
    listener_zone: dict[str, Any],
    *,
    actor_body=None,
    clock: int = 0,
    is_on_shift: bool = False,
    race_rel: dict | None = None,
    pb: Mapping[str, Any] = PB,
    boost: int = 0,
) -> tuple[float, str | None]:
    """Score one event for one listener: `base(type) × audibility_tier × relevance × novelty`.
    Returns `(score, tier)`. Self-emitted events return `(0.0, None)`."""
    if event.actor and event.actor == observer_state.config.id:
        return 0.0, None
    tier, t_w = audibility_weight(listener_zone, event.zone, event.loudness, pb=pb, boost=boost)
    if tier is None or t_w <= 0.0:
        return 0.0, None
    base = float(pb.get(_BASE_KEY.get(event.kind, "attn_base_ambient"), 0.2))
    nov = novelty(event, clock, pb)
    rel = relevance(
        event,
        observer_state,
        actor_body,
        is_on_shift=is_on_shift,
        race_rel=race_rel,
        pb=pb,
    )
    return round(base * t_w * rel * nov, 4), tier


def rank_events(
    events: list[SceneEvent],
    observer_state,
    listener_zone: dict[str, Any],
    world=None,
    *,
    clock: int = 0,
    is_on_shift: bool = False,
    race_rel: dict | None = None,
    pb: Mapping[str, Any] = PB,
    limit: int = 3,
) -> list[tuple[SceneEvent, float, str]]:
    """Return top audible events for observer, sorted by descending salience."""
    scored: list[tuple[SceneEvent, float, str]] = []
    bodies = getattr(world, "bodies", {}) if world is not None else {}
    min_s = float(pb["attn_min_salience"])
    for ev in events:
        ab = bodies.get(ev.actor) if ev.actor else None
        sc, tier = salience(
            ev,
            observer_state,
            listener_zone,
            actor_body=ab,
            clock=clock,
            is_on_shift=is_on_shift,
            race_rel=race_rel,
            pb=pb,
        )
        if tier is not None and sc >= min_s:
            scored.append((ev, sc, tier))
    scored.sort(key=lambda x: -x[1])
    return scored[:limit]
