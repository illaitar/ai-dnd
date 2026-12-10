"""Adapter between world and society: builds available locations from real buildings/graph for
each NPC and runs their routine (aidnd.society). Here — only "translation" of world to candidates;
selection logic lives in society.

routine_step() — cheap recalculation of spots for ALL residents based on needs (replacement for
hardcoded _routine_spot). Called on time phase change from world tick (see engine.world._world_tick).

Key functions
-------------
routine_step(people, crof) -> None : Recalculate where each NPC is based on
  needs/traits/time; mutates placement and needs state.
predict(pid, phase=None) -> dict : Forecast NPC direction and purpose (node,
  kind, route) in a phase; deterministic query with no stored state.
forecast(pid) -> dict : Daily schedule as {phase: activity_kind} for UI
  display; shows how NPC spends each day phase.
crosses(pid, node, phase=None) -> bool : Check if NPC route passes through
  node in a phase; used for ambush planning.
set_commit(pid, kind, node=None, until_gt=None) -> None : Override routine
  with commitment (follow/shift/errand); can expire.
clear_commit(pid) -> None : Remove commitment override, freeing routine.
"""

from __future__ import annotations

import random
import zlib
from collections import Counter

from aidnd import society
from aidnd.server.play.engine.core import _S, PB, _gt, _npc_save, _phase, _store, _wid

_PHASE_END_MIN = {"night": 360, "morning": 660, "day": 1020, "evening": 1320}


def _stable_idx(key: str, n: int) -> int:
    return zlib.crc32(key.encode("utf-8")) % n


def _promise_due_end(made_gt: int, due: str) -> int:
    end_mod = _PHASE_END_MIN.get(due, 660)
    day_base = (made_gt // 1440) * 1440
    end_gt = day_base + end_mod
    while end_gt <= made_gt + 60:
        end_gt += 1440
    return end_gt


def _place_index(people, keynode: dict) -> dict:
    """City nodes by place types (from building fact sheets): {kind: [node,...]}. Computed once per step."""
    idx: dict = {}
    for bid, node in keynode.items():
        data = (_store().get_building(_wid(), bid) or {}).get("data") or {}
        for kind in society.kinds_of(data):
            idx.setdefault(kind, []).append(node)
    return idx


def _gate_ok(kind: str, p) -> bool:
    """Who a place applies to: work — if employed; patrol — guards; prowl — rogues/malice."""
    pk = society.PLACE[kind]
    if pk.gate == "job":
        return bool(p.work)
    if pk.gate == "guard":
        return p.role == "стражник"
    if pk.gate == "rogue":
        return (
            p.role in ("головорез", "бродяга", "наёмник")
            or p.state.config.traits.get("malice", 0.5) > 0.6
        )
    return True


_BCAP: dict = {}
_NOT_SOCIAL = {"private", "storage", "cell", "beds"}   # not "common hall" — don't count as crowd
_NONCRAFT = {"горожанин", "дитя", "старик"}            # no craft — homes NOT productive (D2 dependents)


def _building_cap(bid) -> int:
    """Building capacity = Σ cap of social zones (places "where you can be with people"); cached by (wid, bid)."""
    from aidnd.server.play.engine.session.state import _wid

    key = (_wid(), bid)
    if key not in _BCAP:
        from aidnd.server.play.engine.zones import building_zones
        _zd, zs = building_zones(bid)
        cap = sum(int(z.get("cap", 0)) for z in zs if z.get("kind") not in _NOT_SOCIAL)
        _BCAP[key] = max(6, cap) if zs else 14        # reasonable default without zones
    return _BCAP[key]


def _sqd(xy: dict, a, b) -> float:
    """Squared distance between two nodes by their (x,y); large if either is unplaced."""
    if a not in xy or b not in xy:
        return 1e18
    (ax, ay), (bx, by) = xy[a], xy[b]
    return (ax - bx) ** 2 + (ay - by) ** 2


def _candidates(p, place_idx: dict, keynode: dict, kps: list, rng,
                work_kinds: dict | None = None, load: dict | None = None,
                n2b: dict | None = None, xy: dict | None = None) -> list:
    """Available places for this NPC as list of society.Candidate. Home/work personal;
    tavern — the LOCAL nearest home (regulars = neighbours, so acquaintances gather); temple/market
    seeded "own"; street/patrol/prowl — graph node."""
    out = []
    home = p.home if p.home is not None else (rng.choice(kps) if kps else None)
    if home is not None:
        out.append(society.Candidate("home", home))
    if p.work:
        wk = (work_kinds or {}).get(p.work)          # establishment window: tavern calls in evening
        out.append(society.Candidate("work", keynode.get(p.work, home), window_kind=wk))
    elif home is not None and p.role not in _NONCRAFT:  # craftsman works AT HOME (historical norm)
        out.append(society.Candidate("work", home))
    for kind in ("tavern", "temple", "market"):  # tied to buildings places
        nodes = place_idx.get(kind)
        if nodes and _gate_ok(kind, p):
            if kind == "tavern" and xy and home in xy:   # local pub — nearest first, then overflow out
                ordered = sorted(nodes, key=lambda n: _sqd(xy, home, n))
            else:                                        # temple/market: hashed "own" first, then
                first = nodes[_stable_idx(f"{p.state.config.id}|{kind}", len(nodes))]  # stable across runs
                ordered = [first] + sorted(n for n in nodes if n != first)   # so overflow can reach them
            node = ordered[0]
            if load is not None and n2b is not None:     # capacity: walk to the next non-full venue
                node = None
                for cand in ordered[:1 + PB["overflow_max_hops"]]:
                    bid = n2b.get(cand)
                    if bid and load.get(cand, 0) >= _building_cap(bid):
                        continue                          # full — try the next same-kind node
                    node = cand
                    break
            if node is not None:
                out.append(society.Candidate(kind, node))
    for kind in ("street", "patrol", "prowl"):  # mobile places — graph node
        if kps and _gate_ok(kind, p):
            out.append(
                society.Candidate(
                    kind, kps[_stable_idx(f"{p.state.config.id}|{kind}|{_gt() // 1440}", len(kps))]
                )
            )
    return out


def _place_context(people: dict):
    """Context of city places (building index, work windows) — shared for routine_step and predict."""
    keynode, kps = _S.get("keynode") or {}, _S.get("kps") or []
    place_idx = _place_index(people, keynode)
    work_kinds = {}                                  # bid → establishment type (work window)
    for bid in keynode:
        data = (_store().get_building(_wid(), bid) or {}).get("data") or {}
        ks = society.kinds_of(data)
        if ks:
            work_kinds[bid] = ks[0]
    city = _S.get("city")
    xy = {n.id: (n.x, n.y) for n in city.nodes()} if city is not None else {}
    return keynode, kps, place_idx, work_kinds, xy


# ── LAYER A: INTENT as FORECAST (docs/citysim.md §A) — query-shaped, zero persist ──


def predict(pid: str, phase: str | None = None) -> dict:
    """Where and WHY an NPC is headed in a phase (run utility forward by CURRENT needs + phase
    windows; approx — phase windows dominate daily rhythm). Commitments override utility.
    Returns {node, kind, route}. Zero stored state — deterministic query."""
    people = _S.get("people") or {}
    crof = _S.get("crof") or {}
    p = people.get(pid)
    if p is None:
        return {"node": None, "kind": None, "route": []}
    phase = phase or _phase()
    node = _commit_node(pid, phase, people, crof)     # commitment (follow/shift/appt)?
    kind = None
    if node is None:
        keynode, kps, place_idx, work_kinds, xy = _place_context(people)
        rng = random.Random(f"pred|{pid}|{phase}|{_gt() // 30}")
        cands = _candidates(p, place_idx, keynode, kps, rng, work_kinds=work_kinds, xy=xy)
        c = society.routine.choose_c(p.state.needs, p.state.config.traits, cands, phase, rng,
                                     stay=crof.get(pid))
        if c is not None:
            node, kind = c.node, c.kind
    else:
        kind = (_S.get("commit") or {}).get(pid, {}).get("kind", "appointment")
    cur = crof.get(pid)
    route = []
    if node is not None and cur is not None and cur != node:
        city = _S.get("city")
        if city is not None:
            r = city.route(cur, node)
            route = list(r.nodes) if getattr(r, "found", False) else [cur, node]
    return {"node": node, "kind": kind, "route": route}


def _transit_node(row: dict, gt: int) -> int:
    """Derived position of a walker at time gt — O(1), nothing ticks. `to` once arrived."""
    if gt >= row["arrive_gt"]:
        return row["to"]
    i = max(0, (gt - row["depart_gt"]) // PB["step_min"])   # not yet departed (stale/rewound gt) → origin
    return row["path"][min(i, len(row["path"]) - 1)]


def transit_of(pid: str) -> dict | None:
    """A live walker's «в пути» summary for read paths (schedule card / geo) — None if settled.
    Honors §10: does NOT touch predict/crosses (forecast stays on the utility path)."""
    row = (_S.get("transit") or {}).get(pid)
    if not row:
        return None
    return {"kind": "в пути", "node": _transit_node(row, _gt()), "to": row["to"]}


def _plan_move(pid: str, origin, path: list, gt: int):
    """Decide instant flip vs transit row for a settled reassignment. Returns (node, row):
      • short hop (< transit_min_steps) or no usable path → (dest, None): caller flips crof now;
      • long hop → (None, row): caller writes _S['transit'][pid]=row and does NOT flip crof."""
    if not path or len(path) < 2:
        return (path[-1] if path else None), None
    steps = len(path) - 1
    if steps < PB["transit_min_steps"]:
        return path[-1], None
    return None, {"from": origin, "to": path[-1], "depart_gt": gt,
                  "arrive_gt": gt + steps * PB["step_min"], "path": list(path)}


def forecast(pid: str) -> dict:
    """NPC's daily schedule: {phase: activity_kind} — for schedule card (observability)."""
    return {ph: predict(pid, ph)["kind"] for ph in ("morning", "day", "evening", "night")}


def crosses(pid: str, node: int, phase: str | None = None) -> bool:
    """Does NPC route pass through node in phase — intercept/ambush at PLAN level, not position."""
    pr = predict(pid, phase)
    return node in (pr["route"] or []) or pr["node"] == node


def set_commit(pid: str, kind: str, node: int | None = None, until_gt: int | None = None) -> None:
    """Commitment (follow/shift/errand) — routine override for external systems.
    kind=follow: node dynamic (player node); crit-need still pulls away to eat/sleep."""
    _S.setdefault("commit", {})[pid] = {"kind": kind, "node": node, "until": until_gt}


def clear_commit(pid: str) -> None:
    (_S.get("commit") or {}).pop(pid, None)


_CRIT = {"fatigue": 0.85, "hunger": 0.82}             # need above — overrides follow (RimWorld)


def _commit_node(pid: str, phase: str, people: dict, crof: dict) -> int | None:
    """Node override by commitment (priority flee>appointment>shift>follow>errand).
    follow yields to crit-need (hungry companion leaves to eat). None — routine free."""
    c = (_S.get("commit") or {}).get(pid)
    if not c:
        return None
    if c.get("until") is not None and _gt() > c["until"]:
        clear_commit(pid)
        return None
    kind = c["kind"]
    if kind == "follow":
        st = people.get(pid)
        if st is not None and any(st.state.needs.get(n, 0) >= thr for n, thr in _CRIT.items()):
            return None                               # crit-need matters more — leaves follow
        return _S.get("loc")                          # to player (dynamic)
    return c.get("node")


def routine_step(people: dict, crof: dict) -> None:
    """Recalculate where each resident is based on needs/traits/time. Cheap (no LLM/DB in loop):
    one building index + O(people×places) utility. Mutates crof (spot) and needs in people[*].state.
    (Inc4) Present scene NPCs are NO LONGER pinned out — ring B may relocate anyone; a departure
    from the player's node rides Inc1's leaver-diff. The one exception is the polite one-slot
    postpone below for an NPC mid-conversation with the player (world politeness, not a mind gate)."""
    phase = _phase()
    keynode, kps, place_idx, work_kinds, xy = _place_context(people)
    gt = _gt()
    node2kind = {}  # where NPC stands now → place type (sates needs)
    for kind, nodes in place_idx.items():
        for n in nodes:
            node2kind.setdefault(n, kind)
    from aidnd.server.play.engine import deeds as _deeds

    # commitments: on time routine pulls both to meeting; overdue = promise broken
    appts: dict = {}
    for d in _deeds.promises_active():
        node = d["data"].get("node")
        due = d["data"].get("due")
        if node is None:
            continue
        if due == phase:
            appts.setdefault(d["actor"], node)
            appts.setdefault(d["obj"], node)
        elif gt >= _promise_due_end(int(d["data"].get("made_gt", gt)), str(due or "morning")):
            both = crof.get(d["actor"]) == node and crof.get(d["obj"]) == node
            _deeds.promise_resolve(d, both)
            actor_p, obj_p = people.get(d["actor"]), people.get(d["obj"])
            if actor_p and obj_p:
                if both:
                    actor_p.state.memory.add(f"я сдержал(а) слово ({obj_p.name})", gt // 10, 0.55,
                                             about=[d["obj"]])
                    obj_p.state.memory.add(f"{actor_p.name} сдержал(а) слово", gt // 10, 0.55,
                                           about=[d["actor"]])
                    obj_p.state.rel(d["actor"])["trust"] = min(
                        1.0, obj_p.state.rel(d["actor"]).get("trust", 0) + 0.15)
                else:
                    obj_p.state.memory.add(f"{actor_p.name} НЕ сдержал(а) слово", gt // 10, 0.6,
                                           about=[d["actor"]])
                    obj_p.state.rel(d["actor"])["trust"] = max(
                        -1.0, obj_p.state.rel(d["actor"]).get("trust", 0) - 0.25)
                _npc_save(d["actor"])
                _npc_save(d["obj"])
    n2b = _S.get("cr2b") or {}
    kind_of: dict = _S.setdefault("crof_kind", {})    # pid → activity kind (for GIF/observability)
    load: dict = Counter(crof.values())               # durable: every resident (incl. pinned/scene)
    ploc = _S.get("loc")
    if ploc is not None:
        load[ploc] = load.get(ploc, 0) + 1            # + the player (counted, never a mover — §6)
    last = _S.setdefault("needs_gt", {})
    order = sorted(people.items(), key=lambda kv: (kv[1].work is None, kv[0]))  # workers first
    for pid, p in order:
        # (Inc4) NO pin skip — scene NPCs relocate; ring A/ring B overlap resolved by the postpone
        # guard below + Inc1's leaver-diff (a departing present NPC surfaces as a leave event).
        st = p.state
        origin = crof.get(pid)
        if origin is not None:
            load[origin] = load.get(origin, 0) - 1    # leave their own seat — deciding anew, not
                                                        # a phantom extra body (else a settled resident
                                                        # reads their OWN occupancy as "full" and
                                                        # self-evicts every slot — revolving door)
        mins = max(0, gt - last.get(pid, gt - 360))  # time since last step (start: ~phase)
        here = node2kind.get(origin)  # where stood → what sated
        if here is None and p.work and origin == keynode.get(p.work):
            here = "work"
        elif here is None and origin == p.home:
            here = "home"
        rng = random.Random(f"rout|{pid}|{phase}|{gt // 30}")
        # needs advance ALWAYS (even under commitment — else follow won't yield to crit-need)
        society.advance(st.needs, mins,
                               society.PLACE[here].sates if here in society.PLACE else {})
        cnode = appts.get(pid) or _commit_node(pid, phase, people, crof)  # commitment?
        if cnode is not None:                         # override: meeting place/shift/after player
            cbid = n2b.get(cnode)
            if cbid and load.get(cnode, 0) >= _building_cap(cbid):
                kind_of[pid] = "у входа (ждёт)"        # venue full — waits outside, not stacked (§5);
                                                        # crof_kind is debug-only today (GIF/UI), not
                                                        # read back as sim state
                if origin is not None:
                    load[origin] = load.get(origin, 0) + 1   # they stay put — re-credit the ORIGIN
                                                                # seat, not the full venue they didn't enter
                last[pid] = gt
                continue                               # crof unchanged this slot
            node, akind = cnode, ((_S.get("commit") or {}).get(pid, {}).get("kind")
                                  or "appointment")
        else:
            cands = _candidates(p, place_idx, keynode, kps, rng, work_kinds=work_kinds,
                                load=load, n2b=n2b, xy=xy)
            node, akind = society.routine.choose(st.needs, st.config.traits, cands, phase, rng,
                                                 stay=origin), None
            if node is not None:
                akind = next((c.kind for c in cands if c.node == node), None)
        if node is not None and node != origin:            # this is a real DEPARTURE from where they stand
            post = _S.setdefault("depart_postpone", {})
            if _S.get("dlg") == pid and post.get(pid, 0) < PB["depart_postpone_slots"]:
                post[pid] = post.get(pid, 0) + 1            # «не срывается на полуслове» — one slot only
                if origin is not None:
                    load[origin] = load.get(origin, 0) + 1  # stays put — re-credit the ORIGIN seat
                last[pid] = gt
                continue                                    # skip the move: no crof/transit change, no event
            post.pop(pid, None)                             # bound reached / not talking → move normally
        if node is not None:
            row = None
            if cnode is None:   # only a FREE routine reassignment may become a walker; a commitment
                                # (follow/appointment/shift) must land THIS slot — the destination
                                # itself may be dynamic (follow tracks the player), so it can't be
                                # "walked toward" over ticks
                city = _S.get("city")
                path: list = []
                if city is not None and origin is not None and origin != node:
                    r = city.route(origin, node)
                    path = list(r.nodes) if getattr(r, "found", False) else [origin, node]
                flip, row = _plan_move(pid, origin, path, gt) if path else (node, None)
                node = flip if row is None else node   # instant dest unchanged; else keep node for load
            if row is not None:
                _S.setdefault("transit", {})[pid] = row    # walker: crof stays at origin till arrive_gt
            else:
                (_S.get("transit") or {}).pop(pid, None)   # clear any stale transit row before landing
                crof[pid] = node                            # instant (commitment / short hop / no route)
            kind_of[pid] = akind
        dest = node if node is not None else origin   # wherever they END UP (same node for a stay —
                                                        # net zero; frees origin for real moves) — the
                                                        # DESTINATION counts toward load NOW even mid-transit.
                                                        # This charge holds only WITHIN the current slot: a
                                                        # walker still in flight at the NEXT routine slot
                                                        # re-reads origin==dest (crof hasn't flipped yet) and
                                                        # is charged again there, so oversubscription is
                                                        # possible in principle — but only for paths longer
                                                        # than one routine slot (> 30/step_min nodes), which
                                                        # doesn't happen inside a town. Accepted (§5-A).
        if dest is not None and n2b.get(dest):         # stood in building — took spot
            load[dest] = load.get(dest, 0) + 1
        last[pid] = gt
