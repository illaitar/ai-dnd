"""Combat-entry and weapon-brandishing verb executors.

Key functions
-------------
_lethal_present_npc(text, npc, people, loc, crof) -> str | None : Catch lethal phrasing targeting a present NPC.
_start_duel(npc, people, crof, loc, cr2b, out) -> dict : Enter tactical combat against a present NPC.
_brandish(text, people, crof, loc, out) -> dict : Radiate targetless weapon menace across the room.
"""

from __future__ import annotations

import re

from aidnd.server.play.engine.core import _S, PB

from . import _ff

# a violent/lethal act the intent parser failed to recognize as verb=="attack" — the free-narration
# fallback must NOT describe an unrolled kill; catch it here and route into the duel branch instead.
_LETHAL_RE = re.compile(
    r"б[ьъ]ю\b|убива\w*|убить\b|режу\b|заре[зж]\w*|душу\b|душ[иу]\w*|добива\w*|вонза\w*"
    r"|пытаюсь удар\w*|пытаюсь убить|наношу удар|перере[зж]\w*|ломаю (кости|шею)"
    r"|сворачиваю шею|проткну\w*|заруба\w*|бью кулаком по (лиц|голов)",
    re.IGNORECASE,
)


def _lethal_present_npc(text: str, npc: str | None, people: dict, loc, crof) -> str | None:
    """A present (REAL, in-scene) NPC the violent text targets, if any — used to redirect
    unrecognized attack phrasings away from free narration and into the duel branch."""
    if not text or not _LETHAL_RE.search(text):
        return None
    if npc and npc in people:
        return npc
    low = text.lower()
    return next(
        (
            pid
            for pid in _ff()._here_settled(loc, crof)
            if pid in people and people[pid].name.lower() in low
        ),
        None,
    )


def _start_duel(npc: str, people: dict, crof: dict, loc, cr2b: dict, out: dict) -> dict:
    """Enter combat against a present NPC (shared by verb=="attack" and the lethal-phrasing
    catch in the free-narration fallback)."""
    from aidnd.progression.combat_exec import apply_combat_start_rules
    from aidnd.server.play.mechanics.party import party_combatants, party_remove

    ff = _ff()
    p = people[npc]
    party_remove(npc)
    ff._materialize_npc(npc, "visible")
    foe = ff._combatant_from_npc(npc, p)
    foe.side = "foes"
    party_side = [ff._pc_combatant(), *party_combatants(exclude={npc})]
    enc = ff.Encounter(party_side, [foe], seed=f"duel|{npc}|{ff._mt()}", w=9, h=7)
    apply_combat_start_rules(enc)
    _S["combat"] = {
        "enc": enc,
        "npc": npc,
        "loc": loc,
        "head": {
            "name": f"Стычка: {p.name}",
            "sub": ff._binfo(cr2b.get(loc))["name"] if cr2b.get(loc) else "улица",
        },
    }
    ff._witness_crime(
        people, crof, loc, npc, "бросился на меня с оружием", weight=PB["crime_assault"]
    )
    lv = _S.get("live")
    if lv is not None:
        lv["salient"] = f"чужак выхватил оружие на {p.name}!"
        lv["tension"] = 1.0
        lv["tension_cause"] = lv["salient"]
    out["combat"] = True
    out["narr"].append(f"Ты бросаешься на {p.name}. Назад дороги нет.")
    return out


def _brandish(text: str, people: dict, crof: dict, loc, out: dict) -> dict:
    """Attack with NO named target — a bared blade radiates fear across the co-present crowd."""
    ff = _ff()
    wit = ff._here(loc, crof)
    ff._menace_affect(people, wit, loc)
    lv = _S.get("live")
    if lv is not None:
        lv["salient"] = "чужак обнажил оружие, никого не назвав!"
        lv["tension"] = 1.0
        lv["tension_cause"] = lv["salient"]
    out["narr"].append(
        "Сталь со свистом выходит из ножен. Разговоры обрываются, взгляды напрягаются — "
        "никто не знает, на кого ты бросишься."
    )
    return out
