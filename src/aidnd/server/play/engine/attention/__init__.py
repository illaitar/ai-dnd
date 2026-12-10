"""Attention economy (Pillar 2, docs/sound-attention.md).

Salience is a utility term, not a separate interrupt gate: audible scene events are scored
per listener via `base(type) × audibility_tier × relevance × novelty`, turned into candidate
Goals (`reaction_goals`), and arbitrated alongside derived on-shift `duty_goal` inside the
existing mind utility core.

Key functions
-------------
collect_tick_events(...) -> list[SceneEvent] : Gather and novelty-decay active scene events.
salience(...) -> tuple[float, str|None] : Per-listener salience score + audibility tier.
rank_events(...) -> list[tuple[SceneEvent, float, str]] : Top audible events for an observer.
reaction_goals(...) -> list[Goal] : Convert salient events into standard Goal candidates.
duty_goal(...) -> Goal | None : Derived 'keep working' duty candidate for on-shift workers.
record_npc_overheard(...) -> str | None : Symmetric tier-weighted overheard memory for NPCs.
"""

from __future__ import annotations

from .events import EVENT_KINDS, EventLedger, SceneEvent, collect_tick_events, novelty
from .reactions import duty_goal, reaction_goals, record_npc_overheard
from .salience import audibility_weight, rank_events, relevance, salience

__all__ = [
    "EVENT_KINDS",
    "EventLedger",
    "SceneEvent",
    "audibility_weight",
    "collect_tick_events",
    "duty_goal",
    "novelty",
    "rank_events",
    "reaction_goals",
    "record_npc_overheard",
    "relevance",
    "salience",
]
