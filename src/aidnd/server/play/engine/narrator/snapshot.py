"""DM narrator scene snapshot and ambient-sound note for non-mechanical player actions.

Key functions
-------------
_dm_snapshot(sc: dict) -> str : narrator snapshot of the live scene (place/time, who is where,
    audible lines, nearby items) so the DM describes THIS world, not an invented one.
_ambient_note(lv: dict, listener_zone: dict, occupancy: dict) -> str : Russian one-liner of audible
    ambient sound for the DM snapshot; '' if silent.
"""

from __future__ import annotations

from ..core import _display
from ..session.config import PB, PLAYER
from ..session.state import _S
from ..session.time import _PHASE_RU, _gt, _phase
from ..sound import audibility, audible_ambient, overheard_line, room_center


def _dm_snapshot(sc: dict) -> str:
    """Snapshot of live scene for narrator: place/time/weather, who is where and what they do, last
    lines, items around player. Narrator DESCRIBES this world, not inventing their own."""
    lv = _S.get("live") or {}
    amb = (sc or {}).get("ambient") or {}
    parts = [f"МЕСТО: {(sc.get('location') or {}).get('name', lv.get('place', 'улица'))}. "
             f"{lv.get('pdesc', '')}",
             f"ВРЕМЯ: {amb.get('time', _PHASE_RU[_phase()])}, {_gt() // 60 % 24:02d}:{_gt() % 60:02d}; "
             f"погода: {amb.get('weather', '—')}; в зале {amb.get('mood', '—')}."]
    w = lv.get("world")
    people = _S.get("people") or {}
    if w is not None:
        pb = w.bodies.get(PLAYER)
        if pb is not None:
            parts.append(f"ИГРОК сейчас: {pb.place}.")
            objs = [i.name for i in (w.ground.get(pb.place) or [])][:8]
            if objs:
                parts.append("Рядом с игроком: " + ", ".join(objs) + ".")
        folks = []
        for pid in list(w.npc_minds)[:8]:
            if pid == PLAYER or w.bodies[pid].down():
                continue
            folks.append(f"{_display(pid, people)} ({w.bodies[pid].place}) — "
                         f"{(lv.get('last') or {}).get(pid, 'занят собой')}")
        if folks:
            parts.append("ЛЮДИ: " + "; ".join(folks) + ".")
        zonemap = lv.get("zonemap") or {}
        occ: dict = {}
        for zid in zonemap.values():
            occ[zid] = occ.get(zid, 0) + 1
        listener_zone_id = zonemap.get(PLAYER)
        lz = next((z for z in (lv.get("zones") or []) if z.get("id") == listener_zone_id), None)
        if lz is not None:
            note = _ambient_note(lv, lz, occ)
            if note:
                parts.append(note)
        lines = []
        zones_l = lv.get("zones") or []
        zn_by_id = {z["id"]: z for z in zones_l if z.get("id")}
        zn_by_place = {z["name"]: z for z in zones_l if z.get("name")}
        my_id = (lv.get("zonemap") or {}).get(PLAYER)
        znames = lv.get("zone_names") or {}
        my_place = znames.get(my_id) or (pb.place if pb is not None else None)
        plz = zn_by_id.get(my_id) or zn_by_place.get(my_place) or (
            room_center(zones_l) if zones_l and _S.get("inside") else {"id": my_place or "room"}
        )
        ev = _S.get("eaves") or {}
        ev_ok = (ev.get("loc") in (None, lv.get("loc"))
                 and (lv.get("clock") or 0) <= ev.get("until", -1))
        for c in (lv.get("convs") or [])[-3:]:
            cz = c.get("zone")
            znm = znames.get(cz, cz)
            src_z = zn_by_id.get(cz) or zn_by_place.get(znm) or {"id": znm or cz or "room"}
            is_member = PLAYER in (c.get("members") or [])
            boost = 1 if (ev_ok and znm and znm == ev.get("place")) else 0
            tier = "L1" if is_member else audibility(plz, src_z, PB["sound_voice"], boost=boost)
            if tier is None and cz in (my_id, my_place):
                tier = "L1"
            if tier is None:
                continue
            for idx_l, (who, txt) in enumerate(c.get("log", [])[-2:]):
                rendered, _mw = overheard_line(
                    str(txt), tier, str(znm or ""), f"snap|{lv.get('clock', 0)}|{who}|{idx_l}"
                )
                if rendered:
                    lines.append(f"{lv.get('names', {}).get(who, who)}: «{rendered[:90]}»")
        if lines:
            parts.append("ПОСЛЕДНИЕ РЕПЛИКИ (что игроку слышно): " + " | ".join(lines[-5:]))
    return "\n".join(parts)


def _ambient_note(lv: dict, listener_zone: dict, occupancy: dict) -> str:
    """Russian one-liner of audible ambient sound for the DM snapshot; '' if silent."""
    phrases = audible_ambient(lv.get("zones") or [], listener_zone, occupancy)
    return f"слышно: {', '.join(phrases)}" if phrases else ""
