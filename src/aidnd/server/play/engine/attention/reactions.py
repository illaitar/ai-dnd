"""Attention reactions as candidate Goals, derived on-shift duty, and symmetric NPC overheard memory.

Key functions
-------------
reaction_goals(ranked_events, observer_state, world, pb) -> list[Goal] : Salience → Goal candidates.
duty_goal(observer_state, place, pb) -> Goal | None : Derived "keep working" duty for on-shift NPCs.
record_npc_overheard(...) -> str | None : Symmetric tier-weighted overheard memory for bystander NPCs.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from aidnd.mind.goals import Goal

from ..session.config import PB
from ..sound.fidelity import overheard_line
from .events import SceneEvent

_MEM_WEIGHT_KEY = {
    "L1": "sound_mem_l1",
    "L2": "sound_mem_l2",
    "L3": "sound_mem_l3",
}


def reaction_goals(
    ranked_events: list[tuple[SceneEvent, float, str]],
    observer_state,
    world=None,
    *,
    pb: Mapping[str, Any] = PB,
) -> list[Goal]:
    """Turn the top salient events into standard `Goal` candidates for `propose_goals`.

    No new decision path — reactions compete with needs, agendas, and duty inside the
    existing utility arbiter (`mind.act.score` / `mind.value.utility`).
    """
    goals: list[Goal] = []
    bodies = getattr(world, "bodies", {}) if world is not None else {}
    me_id = observer_state.config.id
    bravery = observer_state.config.traits.get("bravery", 0.5)
    curiosity = observer_state.config.traits.get("curiosity", 0.5)

    for ev, score, tier in ranked_events[:3]:
        actor = ev.actor
        actor_present = bool(actor and actor != me_id and actor in bodies and not bodies[actor].down())
        src_place = ev.zone.get("name") or (bodies[actor].place if actor_present else None)

        if ev.kind == "steel":
            if actor_present and bravery < 0.65:
                goals.append(
                    Goal(
                        "safe",
                        actor,
                        min(1.2, score * (1.2 - 0.5 * bravery)),
                        {"attn_event": ev.id, "tier": tier},
                    )
                )
            elif actor_present:
                goals.append(
                    Goal(
                        "inform",
                        actor,
                        min(1.2, score * float(pb["attn_react_investigate_k"])),
                        {"source": src_place, "attn_event": ev.id, "tier": tier},
                    )
                )
        elif ev.kind in ("shout", "speech") and actor_present:
            goals.append(
                Goal(
                    "converse",
                    actor,
                    min(1.2, score * float(pb["attn_react_address_k"])),
                    {"attn_event": ev.id, "tier": tier},
                )
            )
            if ev.kind == "shout" and tier in ("L2", "L3"):
                goals.append(
                    Goal(
                        "inform",
                        actor,
                        min(1.1, score * float(pb["attn_react_approach_k"])),
                        {"source": src_place, "attn_event": ev.id, "tier": tier},
                    )
                )
        elif ev.kind == "arrival" and actor_present:
            goals.append(
                Goal(
                    "converse",
                    actor,
                    min(1.0, score * float(pb["attn_react_notice_k"]) * (0.7 + 0.5 * curiosity)),
                    {"attn_event": ev.id, "tier": tier},
                )
            )
        elif src_place and ev.kind in ("ambient", "shout"):
            goals.append(
                Goal(
                    "inform",
                    actor or ev.id,
                    min(0.9, score * float(pb["attn_react_investigate_k"])),
                    {"source": src_place, "attn_event": ev.id, "tier": tier},
                )
            )
    return goals


def duty_goal(
    observer_state,
    *,
    place: str | None = None,
    pb: Mapping[str, Any] = PB,
) -> Goal | None:
    """Derived 'keep working' duty candidate for an on-shift entity at its workplace.

    No per-role task lists: utility is derived from `purpose` need + on-shift presence,
    so a stranger's low-salience arrival loses to the keeper's duty while drawn steel or
    a direct loud shout still breaks through.
    """
    shift = float(getattr(observer_state, "on_shift", 0.0) or 0.0)
    if shift <= 0.0:
        return None
    purpose = float(observer_state.needs.get("purpose", 0.5))
    val = float(pb["attn_duty_base"]) + float(pb["attn_duty_purpose_k"]) * purpose + 0.5 * shift
    return Goal("need", "purpose", round(val, 3), {"source": place, "duty": True})


def record_npc_overheard(
    speaker_id: str,
    listener_id: str,
    listener_state,
    speaker_name: str,
    text: str,
    tier: str | None,
    *,
    clock: int = 0,
    place: str = "",
    pb: Mapping[str, Any] = PB,
) -> str | None:
    """Symmetric NPC overheard memory: applies Pillar 1's deterministic word-cutout and writes
    a tier-weighted low-importance memory line onto a bystander NPC (same hearing as player)."""
    if not tier or tier not in _MEM_WEIGHT_KEY or listener_id == speaker_id:
        return None
    heard, weight = overheard_line(text, tier, place, f"npc_oh|{speaker_id}|{listener_id}|{clock}")
    if not heard:
        return None
    weight = float(pb.get(_MEM_WEIGHT_KEY[tier], weight))
    note = f"(краем уха от {speaker_name}): «{heard[:100]}»"
    listener_state.memory.add(note, clock, weight, about=[speaker_id])
    return heard
