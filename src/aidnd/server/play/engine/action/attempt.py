"""Action attempt dispatcher and multi-step plan runner.

Key functions
-------------
_attempt(intent: dict, sc: dict) -> dict : Core resolver for any player action — gates, rolls, transfers, memory.
_run_plan(steps: list, sc: dict, text: str) -> dict : Chain executor; halts on fail, contour change, or salient event.
"""

from __future__ import annotations

import logging

from aidnd.server.play.engine.core import _S, PB

from .verbs import _ff
from .verbs.items import verb_give_coins, verb_give_item, verb_use_item
from .verbs.move import verb_move_place, verb_move_zone
from .verbs.social import verb_listen, verb_rest
from .verbs.take import verb_take_from_npc, verb_take_zone_item


def _resolve_target_npc(intent: dict, city, people: dict, crof: dict, loc) -> str | None:
    """Resolve intent['npc'] (by id or case-insensitive name) against settled occupants here."""
    raw_npc = str(intent.get("npc") or "").strip()
    if not raw_npc:
        return None
    here_ids = set(_ff()._here_settled(loc, crof)) if (crof or city is not None) else set(people)
    if raw_npc in here_ids and raw_npc in people:
        return raw_npc
    low = raw_npc.lower()
    return next((pid for pid in here_ids if pid in people and people[pid].name.lower() == low), None)


def _attempt_fallback(text: str, npc: str | None, people: dict, crof: dict, loc, cr2b: dict, sc: dict, out: dict) -> dict:
    """Handle non-mechanical freeform intents: combat lock, lethal phrasing catch, or speak aloud."""
    ff = _ff()
    if _S.get("combat"):
        out["narr"].append("Бой уже идёт — действуй в бою.")
        out["combat"] = True
        return out
    lethal_npc = ff._lethal_present_npc(text, npc, people, loc, crof)
    if lethal_npc:
        return ff._start_duel(lethal_npc, people, crof, loc, cr2b, out)
    return ff._say_aloud(text, sc)


def _attempt(intent: dict, sc: dict) -> dict:
    """Single resolver for all player actions: gates, rolls, transfers, memory, consequences.
    Returns {narr:[strings], open_talk?, refresh?}."""
    ff = _ff()
    city, people, crof, cr2b, loc = ff._play()
    verb = intent.get("verb") or "wait"
    manner = intent.get("manner") or "openly"
    npc = _resolve_target_npc(intent, city, people, crof, loc)
    detail = str(intent.get("detail") or "")
    out: dict = {"narr": [], "refresh": False}

    if verb == "talk" and npc:
        out["open_talk"] = npc
        return out
    if verb == "move" and intent.get("zone"):
        return verb_move_zone(intent, out)
    if verb == "move" and intent.get("place"):
        return verb_move_place(intent, city, loc, out)
    if verb == "take" and intent.get("container"):
        return {"loot": intent["container"], "narr": [], "refresh": True}
    if verb == "take" and intent.get("item"):
        res = verb_take_zone_item(intent, sc, people, crof, loc, manner, out)
        if res is not None:
            return res
    if verb == "take" and npc:
        return verb_take_from_npc(npc, people, crof, loc, manner, out)
    if verb == "say" and npc and isinstance(intent.get("deal"), dict):
        from aidnd.server.play.mechanics.deals import deal_attempt

        r = deal_attempt(npc, intent["deal"], manner, out, people, crof, loc)
        if r is not None:
            return r
    if verb == "say" and npc and manner == "persuasively":
        out["open_talk"] = npc
        out["say_first"] = detail or None
        return out
    if verb == "give" and npc and intent.get("coins"):
        return verb_give_coins(intent, npc, people, out)
    if verb == "give" and npc and intent.get("item"):
        return verb_give_item(intent, npc, people, out)
    if verb == "use" and intent.get("item"):
        return verb_use_item(intent, out)
    if verb == "inspect" and intent.get("item"):
        return {"inspect": intent["item"], "narr": [], "refresh": True}
    if verb == "listen":
        return verb_listen(intent, out)
    if verb == "map":
        out["map_open"] = True
        out["narr"].append("Ты разворачиваешь карту.")
        return out
    if verb == "craft":
        return ff._do_craft(str(intent.get("detail") or intent.get("_text") or ""), out)
    if verb == "rest":
        return verb_rest(cr2b, loc, out)
    if verb == "attack" and npc:
        return ff._start_duel(npc, people, crof, loc, cr2b, out)
    if verb == "attack" and not npc:
        return ff._brandish(str(intent.get("_text") or detail or ""), people, crof, loc, out)
    if verb == "take":
        if ff._try_tavern_meal(str(intent.get("_text") or detail or ""), out):
            out["refresh"] = True
            return out
        out["narr"].append("Этого здесь нет — брать нечего.")
        out["fail"] = True
        return out

    text = str(intent.get("_text") or detail or "")
    return _attempt_fallback(text, npc, people, crof, loc, cr2b, sc, out)


def _run_plan(steps: list, sc: dict, text: str) -> dict:
    """Chain executor: links in order, NO rollback. Breaks plan: link fails, contour change
    (talk/combat/loot/move) and SALIENT scene event."""
    ff = _ff()
    logging.getLogger("aidnd.scene").debug(
        "план игрока: %s ← «%s»",
        " → ".join(str(st.get("verb")) for st in steps[:PB["plan_cap"]]),
        text[:80],
    )
    res: dict = {"narr": [], "refresh": False}
    steps = steps[:PB["plan_cap"]]
    sal0 = bool((_S.get("live") or {}).get("salient"))

    def _cut(i, why):
        if i + 1 < len(steps):
            res["stopped"] = True
            res["remaining"] = " → ".join(str(st.get("verb")) for st in steps[i + 1:])
            res["narr"].append(why)

    for i, step in enumerate(steps):
        step["_text"] = text
        if (
            len(steps) > 1
            and step.get("verb") in ("take", "give", "use", "inspect")
            and not any(step.get(k) for k in ("item", "container", "npc"))
        ):
            if ff._try_tavern_meal(text, res):
                continue
            res["narr"].append("Этого нет под рукой — план обрывается.")
            break
        r = ff._attempt(step, sc)
        narr = res["narr"] + (r.get("narr") or [])
        refresh = res["refresh"] or bool(r.get("refresh"))
        res.update(r)
        res["narr"], res["refresh"] = narr, refresh
        if not sal0 and (_S.get("live") or {}).get("salient"):
            _cut(i, "Зал взрывается — не до задуманного: план обрывается.")
            break
        if r.get("fail"):
            _cut(i, "Задуманное дальше не идёт — план оборвался здесь.")
            break
        if any(k in r for k in ("open_talk", "goto", "combat", "loot", "inspect", "map_open")):
            break
    return res
