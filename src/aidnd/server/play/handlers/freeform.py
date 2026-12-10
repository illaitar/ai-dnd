"""Thin HTTP endpoint and compatibility facade for freeform player actions (/api/play/act).

Action resolution and per-verb execution now live in `engine/action/attempt.py` and
`engine/action/verbs/*`. This module keeps the FastAPI route and re-exports the engine
symbols and dependency hooks so existing callers and test monkeypatches keep working.

Key functions
-------------
_act_sync(text: str) -> dict : Synchronous /act pipeline (dungeon guard → arbiter → plan → tick).
act(request: Request) -> dict : POST /api/play/act endpoint; offloads _act_sync off the event loop.
"""

from __future__ import annotations

from fastapi import Request

from aidnd.combat import Encounter
from aidnd.items import use as item_use
from aidnd.server.play.engine.action import (
    _DISRUPTIVE_RE,
    _LETHAL_RE,
    _TAKE_STOP,
    _TAVERN_MEAL_RE,
    _attempt,
    _brandish,
    _content_tokens,
    _door_node,
    _lethal_present_npc,
    _route_len,
    _run_plan,
    _say_aloud,
    _start_duel,
    _stem_hits_name,
    _try_tavern_meal,
)
from aidnd.server.play.engine.core import (
    _DM_SYS,
    _PC_CAP,
    _S,
    PB,
    PLAYER,
    _binfo,
    _gt,
    _gt_add,
    _gt_set,
    _here,
    _here_settled,
    _mana_sleep,
    _menace_affect,
    _model,
    _mt,
    _npc_save,
    _pc_hp,
    _pc_remember,
    _pc_save,
    _phase,
    _store,
    _wid,
    _witness_crime,
    router,
)
from aidnd.server.play.engine.resolve import _dm_snapshot, _voice, resolve
from aidnd.server.play.engine.world import (
    _apply_routine,
    _play,
    _scene_dict,
    _world_tick_fast,
)
from aidnd.server.play.mechanics.combat import _combatant_from_npc, _pc_combatant
from aidnd.server.play.mechanics.contracts import _contract_on_give, _sift_maybe_close
from aidnd.server.play.mechanics.items import (
    _apply_consumable,
    _do_craft,
    _materialize_npc,
    _pc_coins,
)

__all__ = [
    "Encounter",
    "PB",
    "PLAYER",
    "_DISRUPTIVE_RE",
    "_DM_SYS",
    "_LETHAL_RE",
    "_PC_CAP",
    "_S",
    "_TAKE_STOP",
    "_TAVERN_MEAL_RE",
    "_act_sync",
    "_apply_consumable",
    "_apply_routine",
    "_attempt",
    "_binfo",
    "_brandish",
    "_combatant_from_npc",
    "_content_tokens",
    "_contract_on_give",
    "_dm_snapshot",
    "_do_craft",
    "_door_node",
    "_gt",
    "_gt_add",
    "_gt_set",
    "_here",
    "_here_settled",
    "_lethal_present_npc",
    "_mana_sleep",
    "_materialize_npc",
    "_menace_affect",
    "_model",
    "_mt",
    "_npc_save",
    "_pc_coins",
    "_pc_combatant",
    "_pc_hp",
    "_pc_remember",
    "_pc_save",
    "_phase",
    "_play",
    "_route_len",
    "_run_plan",
    "_say_aloud",
    "_scene_dict",
    "_sift_maybe_close",
    "_start_duel",
    "_stem_hits_name",
    "_store",
    "_try_tavern_meal",
    "_voice",
    "_wid",
    "_witness_crime",
    "_world_tick_fast",
    "act",
    "item_use",
    "resolve",
    "router",
]


def _act_sync(text: str) -> dict:
    if _S.get("dungeon") and not _S.get("combat"):
        return {
            "narr": [
                "Ты в подземелье — здесь действуют ходы: осмотреться, идти в проём, "
                "взять, выйти."
            ],
            "fail": True,
            "gt": _gt(),
        }
    city, people, crof, cr2b, loc = _play()
    sc = _scene_dict(city, people, crof, cr2b, loc)
    it = resolve(text, sc)
    if it is None:
        return {"narr": ["(мир задумался и не понял — попробуй иначе)"], "gt": _gt()}
    res = _run_plan(it.get("plan") or [it], sc, text)
    if it.get("creative") and not res.get("fail") and len(text) >= 16:
        from aidnd.progression.skill_forge import forge_creative_skill_llm
        from aidnd.progression.state import add_situational_skill, load_prog, unlock_achievement

        prog = load_prog()
        used = {c.get("icon", "") for c in (prog.get("custom_skills") or {}).values()}
        forged = forge_creative_skill_llm(sc["location"]["name"], text, _model(), used_icons=used)
        if forged:
            c_skill, c_ach = forged
            extra = add_situational_skill(c_skill) + unlock_achievement(c_ach["id"], custom=c_ach)
            res.setdefault("narr", []).extend(extra)
    _pc_remember(f"я: {text[:80]}", 0.2)
    t = _world_tick_fast() if not res.get("combat") else {"feed": [], "address": []}
    return {**res, **t, "gt": _gt(), "coins": _pc_coins(), "hp": _pc_hp()}


@router.post("/api/play/act")
async def act(request: Request):
    """Free-form action: text → LLM-intent → single resolver. Offloaded off the event loop."""
    import anyio

    text = str((await request.json()).get("text") or "").strip()
    if not text:
        return {"narr": []}
    return await anyio.to_thread.run_sync(_act_sync, text)
