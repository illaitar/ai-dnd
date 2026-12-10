"""Action engine package: arbiter intent resolution, attempt dispatcher, and per-verb executors.

Key functions
-------------
_attempt(intent: dict, sc: dict) -> dict : Core resolver for any player action.
_run_plan(steps: list, sc: dict, text: str) -> dict : Multi-step plan executor.
"""

from __future__ import annotations

from .attempt import _attempt, _run_plan
from .verbs.combat import _LETHAL_RE, _brandish, _lethal_present_npc, _start_duel
from .verbs.move import _door_node, _route_len
from .verbs.social import _DISRUPTIVE_RE, _TAVERN_MEAL_RE, _say_aloud, _try_tavern_meal
from .verbs.take import _TAKE_STOP, _content_tokens, _stem_hits_name

__all__ = [
    "_DISRUPTIVE_RE",
    "_LETHAL_RE",
    "_TAKE_STOP",
    "_TAVERN_MEAL_RE",
    "_attempt",
    "_brandish",
    "_content_tokens",
    "_door_node",
    "_lethal_present_npc",
    "_route_len",
    "_run_plan",
    "_say_aloud",
    "_start_duel",
    "_stem_hits_name",
    "_try_tavern_meal",
]
