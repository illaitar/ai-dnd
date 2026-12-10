"""Movement verb executors (zone steps inside a scene and city landmark/seen-building routes).

Key functions
-------------
_door_node(city, bid: str) : Walkable approach node for any key building or residential house.
_route_len(city, from_node, bid: str) -> float : Route length for nearest-match tie-breaking.
verb_move_zone(intent: dict, out: dict) -> dict : Move to a named zone inside the current location.
verb_move_place(intent: dict, city, loc, out: dict) -> dict : Route to a landmark or revealed building.
"""

from __future__ import annotations

from aidnd.server.play.engine.core import _S

from . import _ff


def _door_node(city, bid: str):
    """Walkable approach (door) node for ANY building id — key building or residential house.
    Matches what geom keys use (kb.node) and what the front's goto expects; never the interior."""
    kb = getattr(city, "key_buildings", {}).get(bid)
    if kb is not None:
        return kb.node
    ho = getattr(city, "houses", {}).get(bid)
    return ho.node if ho is not None else None


def _route_len(city, from_node, bid: str) -> float:
    """Route length from_node → bid for nearest-of-several tie-breaking; unreachable sorts last."""
    r = city.route(from_node, bid)
    return r.length if getattr(r, "found", False) else 1e30


def verb_move_zone(intent: dict, out: dict) -> dict:
    """Move between zones inside the current room/location."""
    from aidnd.server.play.engine.world import _scene_zones
    from aidnd.server.play.handlers.travel import _zone_go

    zn = {z["id"]: z["name"] for z in _scene_zones()}
    zid = str(intent["zone"])
    if zid in zn:
        out["narr"].append(_zone_go(zid, zn[zid]))
        out["refresh"] = True
        return out
    out["narr"].append("Такого места в этом помещении нет.")
    out["fail"] = True
    return out


def verb_move_place(intent: dict, city, loc, out: dict) -> dict:
    """Resolve a city landmark or previously revealed building into a front-end goto node."""
    ff = _ff()
    want = str(intent["place"]).lower()
    tgt = next(
        (
            k
            for k in _S["geom"]["keys"]
            if k["label"].lower() in want or want in k["label"].lower()
        ),
        None,
    )
    if tgt:
        out["goto"] = tgt["node"]
        return out

    from aidnd.server.play.engine.pc.hero import _seen

    matches = []
    for bid in _seen():
        nm = ff._binfo(bid)["name"].lower()
        if nm and (nm in want or want in nm):
            nd = _door_node(city, bid)
            if nd is not None:
                matches.append((bid, nd))
    if matches:
        if len(matches) > 1:
            matches.sort(key=lambda bn: _route_len(city, loc, bn[0]))
        out["goto"] = matches[0][1]
        return out
    out["narr"].append("Ты не знаешь, где это. Спроси у людей.")
    out["fail"] = True
    return out
