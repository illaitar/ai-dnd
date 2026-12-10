"""Give and use verb executors: coin gifts, item transfers, and item consumption/durability.

Key functions
-------------
verb_give_coins(intent: dict, npc: str, people: dict, out: dict) -> dict : Gift coins to an NPC.
verb_give_item(intent: dict, npc: str, people: dict, out: dict) -> dict : Gift an inventory item to an NPC.
verb_use_item(intent: dict, out: dict) -> dict : Consume or spend durability on a carried item.
"""

from __future__ import annotations

from aidnd.server.play.engine.core import PB, PLAYER

from . import _ff


def verb_give_coins(intent: dict, npc: str, people: dict, out: dict) -> dict:
    """Transfer coins from the player's purse to a present NPC and update affinity/contracts."""
    ff = _ff()
    try:
        amount = int(intent["coins"])
    except (TypeError, ValueError):
        out["narr"].append("Сколько монет отдать?")
        out["fail"] = True
        return out
    have = ff._store().purse_get(ff._wid(), "pc")
    if amount <= 0:
        out["narr"].append("Сколько монет отдать?")
        out["fail"] = True
        return out
    if have < amount:
        out["narr"].append(f"У тебя всего {have} зм — столько не отсчитать.")
        out["fail"] = True
        return out
    p = people[npc]
    ff._store().purse_add(ff._wid(), "pc", -amount)
    ff._store().purse_add(ff._wid(), npc, amount)
    rel = p.state.rel(PLAYER)
    rel["affinity"] = min(
        1.0,
        rel["affinity"]
        + min(PB["gift_aff_cap"], PB["gift_aff_base"] + amount / PB["gift_aff_div"]),
    )
    rel["anchored"] = True
    p.state.memory.add(f"игрок дал мне {amount} зм", ff._mt(), 0.55, about=[PLAYER])
    ff._pc_remember(f"дал {p.name} {amount} зм", 0.4, about=[npc])
    ff._npc_save(npc)
    ff._gt_add(PB["give_min"])
    done = ff._sift_maybe_close()
    out["narr"].append(
        f"Ты отсчитываешь {amount} монет и вкладываешь в ладонь {p.name}."
        + (f" {done}" if done else "")
    )
    out["refresh"] = True
    return out


def verb_give_item(intent: dict, npc: str, people: dict, out: dict) -> dict:
    """Transfer an inventory item from the player to an NPC and advance matching contracts."""
    ff = _ff()
    iid = intent["item"]
    it = ff._store().get_item(iid)
    if not it or not any(r["item_id"] == iid for r in ff._store().inventory(ff._wid(), "pc")):
        out["narr"].append("У тебя нет этой вещи.")
        out["fail"] = True
        return out
    p = people[npc]
    ff._store().inv_move(ff._wid(), iid, npc)
    rel = p.state.rel(PLAYER)
    rel["affinity"] = min(
        1.0,
        rel["affinity"]
        + min(PB["gift_aff_cap"], PB["gift_aff_base"] + it["worth"] / PB["gift_aff_div"]),
    )
    rel["anchored"] = True
    p.state.memory.add(f"игрок подарил мне «{it['name']}»", ff._mt(), 0.55, about=[PLAYER])
    ff._pc_remember(f"подарил {p.name} «{it['name']}»", 0.4, about=[npc])
    ff._npc_save(npc)
    ff._gt_add(PB["give_min"])
    done = ff._contract_on_give(npc, it)
    out["narr"].append(f"«{it['name']}» переходит к {p.name}." + (f" {done}" if done else ""))
    out["refresh"] = True
    return out


def verb_use_item(intent: dict, out: dict) -> dict:
    """Consume a consumable item or decrement durability on a carried tool/gear item."""
    ff = _ff()
    iid = intent["item"]
    it = ff._store().get_item(iid)
    if not it or not any(r["item_id"] == iid for r in ff._store().inventory(ff._wid(), "pc")):
        out["narr"].append("У тебя нет этой вещи.")
        out["fail"] = True
        return out
    ff._gt_add(PB["give_min"])
    if it["kind"] == "consumable" or not it.get("durability"):
        fx = ff._apply_consumable(it)
        ff._store().inv_move(ff._wid(), iid, "used")
        tail = (" — " + ", ".join(fx)) if fx else ""
        out["narr"].append(f"«{it['name']}» — израсходовано{tail}.")
    else:
        ev = ff.item_use(it, 1)
        ff._store().save_item(it)
        out["narr"].append(
            f"«{it['name']}» ломается." if ev["broke"] else f"«{it['name']}»: {ev['label']}."
        )
    out["refresh"] = True
    return out
