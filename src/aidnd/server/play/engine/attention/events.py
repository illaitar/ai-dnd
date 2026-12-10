"""Per-tick scene event model and novelty-decaying ledger (Pillar 2, docs/sound-attention.md).

Key functions
-------------
SceneEvent : Salient scene occurrence (steel | shout | arrival | speech | ambient).
novelty(event, clock, pb) -> float : Per-tick exponential novelty decay.
EventLedger : Per-scene active event buffer with emit + decay/prune.
collect_tick_events(lv, world, zones_l, clock, pb) -> list[SceneEvent] : Gather tick events into lv.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from ..session.config import PB, PLAYER

EVENT_KINDS = ("steel", "shout", "arrival", "speech", "ambient")

_STEEL_RE = re.compile(
    r"оруж|клин|меч|нож|сталь|обнажил|выхватил|драк|удар|напал|кров",
    re.IGNORECASE,
)
_SHOUT_RE = re.compile(
    r"крик|крич|ор[ёеу]|заор|во весь голос|грохот|взрыв|швыр|разби|угрож|душегуб",
    re.IGNORECASE,
)


@dataclass
class SceneEvent:
    """One perceivable event emitted inside a live scene at a specific zone and tick."""

    id: str
    kind: str
    actor: str | None
    zone: dict[str, Any]
    loudness: float
    text: str = ""
    created_tick: int = 0
    target: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)


def novelty(event: SceneEvent, clock: int, pb: Mapping[str, Any] = PB) -> float:
    """Exponential per-tick novelty decay: fresh events spike at 1.0, older ones fade."""
    age = max(0, int(clock) - int(event.created_tick))
    decay = float(pb["attn_novelty_decay"])
    return decay**age


class EventLedger:
    """Per-scene rolling buffer of active salient events, automatically pruned by novelty floor."""

    def __init__(self) -> None:
        self._events: dict[str, SceneEvent] = {}

    def emit(self, event: SceneEvent) -> None:
        """Insert or refresh an event by id."""
        self._events[event.id] = event

    def decay_and_prune(self, clock: int, pb: Mapping[str, Any] = PB) -> list[SceneEvent]:
        """Drop stale events whose novelty fell below `attn_novelty_floor` and return active ones."""
        floor = float(pb["attn_novelty_floor"])
        alive: list[SceneEvent] = []
        for eid in list(self._events):
            ev = self._events[eid]
            if novelty(ev, clock, pb) < floor:
                self._events.pop(eid, None)
            else:
                alive.append(ev)
        return alive

    def active_events(self, clock: int, pb: Mapping[str, Any] = PB) -> list[SceneEvent]:
        return self.decay_and_prune(clock, pb)


def _zone_for_body(pid: str | None, world, zones_l: list[dict], lv: dict) -> dict:
    """Resolve a zone dict (with centroid if available) for an entity id or scene entrance."""
    zn_by_place = {z["name"]: z for z in zones_l if z.get("name")}
    zn_by_id = {z["id"]: z for z in zones_l if z.get("id")}
    if pid and pid in (lv.get("zonemap") or {}):
        zid = lv["zonemap"][pid]
        if zid in zn_by_id:
            return zn_by_id[zid]
    if pid and world is not None and pid in getattr(world, "bodies", {}):
        pl = world.bodies[pid].place
        if pl in zn_by_place:
            return zn_by_place[pl]
        return {"id": pl, "name": pl}
    if zones_l:
        return zones_l[0]
    return {"id": lv.get("place", "room"), "name": lv.get("place", "room")}


def _classify_salient(text: str) -> tuple[str, float]:
    """Classify a salient room cue into (kind, loudness)."""
    if _STEEL_RE.search(text):
        return "steel", 1.15
    if _SHOUT_RE.search(text):
        return "shout", 1.05
    return "shout", 0.95


def collect_tick_events(
    lv: dict,
    world,
    zones_l: list[dict],
    clock: int,
    *,
    salient: str | None = None,
    pc_said: str | None = None,
    newcomers: list[str] | None = None,
    pb: Mapping[str, Any] = PB,
) -> list[SceneEvent]:
    """Update and return the scene's active EventLedger for this tick."""
    ledger = lv.get("attn_ledger")
    if not isinstance(ledger, EventLedger):
        ledger = EventLedger()
        lv["attn_ledger"] = ledger

    if salient:
        kind, loud = _classify_salient(str(salient))
        actor = PLAYER if "чужак" in str(salient).lower() else None
        ledger.emit(
            SceneEvent(
                id=f"salient:{clock}:{kind}",
                kind=kind,
                actor=actor,
                zone=_zone_for_body(actor, world, zones_l, lv),
                loudness=loud,
                text=str(salient),
                created_tick=clock,
            )
        )

    if pc_said:
        txt = str(pc_said).strip()
        is_shout = bool(_SHOUT_RE.search(txt) or "!" in txt)
        ledger.emit(
            SceneEvent(
                id=f"pc_said:{clock}",
                kind="shout" if is_shout else "speech",
                actor=PLAYER,
                zone=_zone_for_body(PLAYER, world, zones_l, lv),
                loudness=1.05 if is_shout else float(pb["sound_voice"]),
                text=txt,
                created_tick=clock,
            )
        )

    for pid in newcomers or ():
        ledger.emit(
            SceneEvent(
                id=f"arrival:{pid}",
                kind="arrival",
                actor=pid,
                zone=_zone_for_body(pid, world, zones_l, lv),
                loudness=float(pb["sound_voice"]) * 0.85,
                text="",
                created_tick=clock,
            )
        )

    for c in (lv.get("convs") or [])[-4:]:
        log = c.get("log") or []
        if not log:
            continue
        sp_id, line = log[-1]
        if c.get("quiet", 0) > 1:
            continue
        ledger.emit(
            SceneEvent(
                id=f"conv:{c.get('id', sp_id)}:{len(log)}",
                kind="speech",
                actor=sp_id,
                zone=_zone_for_body(sp_id, world, zones_l, lv),
                loudness=float(pb["sound_voice"]),
                text=str(line or ""),
                created_tick=clock,
            )
        )

    return ledger.decay_and_prune(clock, pb)
