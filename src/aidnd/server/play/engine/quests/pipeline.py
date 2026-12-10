"""Morning orchestration (spec §3a/§5). Inc 2: window=1 hardcoded (exactly one seed surfaces per
morning; the director in Inc 3 replaces this). No LLM at either seam → honest absence, boards continue.

  sift → salience → judge → framer → casting → save_contract(status='queued') → surface (private/public)
  + expiry-compost of offers older than quest_offer_days (giver keeps his agenda; no board leak).
"""

from __future__ import annotations

import logging
import random

from aidnd.inference.client import LLMUnavailable
from aidnd.mind import World as MWorld
from aidnd.mind.llm_agent import plan_agenda
from aidnd.server.play.engine import core
from aidnd.server.play.engine.core import _S, PB, _binfo, _gt, _npc_save, _store, _wid
from aidnd.server.play.engine.quests import bridge, casting, framing, salience, seeds

log = logging.getLogger("aidnd.quests")

PUBLIC_PATTERNS = {"broken_promise", "unanswered_blood"}
GRIEVANCE_PATTERNS = {"broken_promise", "unanswered_blood"}   # no pre-existing giver milestone


def _ensure_milestone(seed: dict) -> None:
    """Grievance patterns (broken_promise/unanswered_blood) name a revenge predicate but the giver
    carries NO milestone for it. Insert a real revenge Agenda into the giver's LIVE state so
    done_any[0] lifts verbatim from a real milestone and the Inc-1 writeback advances a real cursor
    uniformly (spec §4 'each enforced disjunct is a real _met dict' + the honest bridge).

    Persistence mirrors deals.py:155 EXACTLY: the agenda is inserted into the in-memory
    _S["people"][giver].state.agendas and lives there for the session. save_npc_state intentionally
    persists only relationships/needs/memory — NOT agendas — so deals.py's hired-agenda and this
    revenge-agenda both survive purely on the live pool wrapper. No new persistence is invented."""
    if seed["pattern"] not in GRIEVANCE_PATTERNS:
        return                                       # milestone-anchored: giver already carries it
    from aidnd.mind.agenda import Agenda, Milestone
    giver = (_S.get("people") or {})[seed["giver"]]
    st = giver.state
    if st.agendas is None:
        st.agendas = []
    villain = seed["cast"].get("villain")
    villain_name = ((_S.get("people") or {}).get(villain).name if villain in (_S.get("people") or {})
                    else villain)
    done = dict(seed["goal"]["done"])                # the intended revenge predicate (real _met dict)
    for i, ag in enumerate(st.agendas):              # idempotent: reuse a matching live revenge agenda
        if getattr(ag, "status", "active") == "active" and ag.current() and ag.current().done == done:
            tag = f"agenda:{seed['giver']}:{i}"
            if tag not in seed["evidence"]:
                seed["evidence"].append(tag)
            return
    ms = Milestone(desc=f"свести счёты с обидчиком ({villain_name})", kind="harm",
                   target=villain, done=done)
    idx = len(st.agendas)
    # seed["summary"] IS this exact grievance text (seeds.py:_revenge_summary) — single source of truth
    st.agendas.append(Agenda(summary=seed.get("summary") or f"расквитаться с {villain_name} за нарушенное слово",
                             kind="revenge", importance=0.8, milestones=[ms]))
    seed["evidence"].append(f"agenda:{seed['giver']}:{idx}")   # anchor for bridge._anchor_idx
    _npc_save(seed["giver"])


def _gate_twist(seed: dict, cid: str) -> None:
    """PB['quest_twist_p'] gates whether a qualifying twist candidate is actually planted (spec §4/§5
    Step 5): not every villain-anchored seed carries a second fact, or every reveal would feel
    mechanical. Deterministic, seeded by the eventual contract id (house pattern) so the same world
    replays identically. Must run BEFORE framer() — framer only writes the reveal artifact when
    seed['twist'] is still truthy (framing.py:229-230)."""
    if seed.get("twist") and random.Random(f"twist|{cid}").random() >= PB["quest_twist_p"]:
        seed["twist"] = None


def _names() -> dict:
    return {pid: p.name for pid, p in (_S.get("people") or {}).items()}


def _adjacent(city, a, b) -> bool:
    if city is None or a is None or b is None:
        return False
    try:
        return any({e.a, e.b} == {a, b} for e in city.edges())
    except Exception:                               # noqa: BLE001 — graph shape guard
        return False


def _ctx(chosen_deeds: dict, gt: int) -> dict:
    people = _S.get("people") or {}
    crof, loc, city = _S.get("crof") or {}, _S.get("loc"), _S.get("city")
    aff = {}
    for pid, p in people.items():
        for other, rel in (p.state.relationships or {}).items():
            aff[(pid, other)] = rel.get("affinity", 0.0)
    prox = {pid: salience.proximity(crof.get(pid), loc, _adjacent(city, crof.get(pid), loc))
            for pid in people}
    recent = {}
    for pat in ("kin_debt", "broken_promise", "blocked_rival", "unanswered_blood", "courtship_wall",
                "plain_need"):
        recent[pat] = int(_store().flag_get(_wid(), f"qrecent|{pat}") or 0)
    return {"recent": recent, "aff_edges": aff, "deeds": chosen_deeds, "prox": prox, "now_gt": gt}


def _allowed(seed: dict) -> set:
    """Sim-authored truth only, never invention (spec: no mechanical gates). The judge's `why` is
    ONE editorial flourish per spec §5 Step 3 — it never widened `allowed` (nothing to whitelist from
    it). A plain_need seed's real content is the giver's own life-goal (Agenda.summary from
    plan_agenda), his role, his home/work venue, and the milestone's target — all honest sim state
    the framer needs in order to write ABOUT the goal instead of just naming the giver."""
    names = _names()
    out = {seed["giver_name"]}
    for r in ("villain", "prize"):
        nm = names.get(seed["cast"].get(r))
        if nm:
            out.add(nm)
    done = seed["goal"]["done"]
    if done.get("type") == "have" and done.get("item"):
        out.add(str(done["item"]))
    out.add("гильдия")
    summary = seed.get("summary")
    if summary:
        out.add(summary)                              # tokenizes via _stem4 — whitelists its words
    people = _S.get("people") or {}
    giver = people.get(seed["giver"])
    if giver is not None:
        if getattr(giver, "role", None):
            out.add(giver.role)
        if getattr(giver, "work", None):
            out.add(_binfo(giver.work)["name"])
        from aidnd.server.play.engine import geo
        for e in geo.known_places(seed["giver"]):     # the giver can honestly name places he knows
            out.add(e["name"])
    target = seed.get("goal", {}).get("target")
    if isinstance(target, str) and target:
        out.add(target)
    return out


def _reward(seed: dict, cast: dict) -> tuple | None:
    """Reward shape (spec §5 Step 4 + carried review): coins from casting when the giver can pay;
    a poor PRIVATE giver (purse < contract_poor_purse) pays with a real item from his own inventory,
    mirroring _make_contract (contracts.py:180-188). Private giver with neither coins nor item →
    None (seed skipped). Public patterns are community bounties — no personal-funding gate."""
    giver = seed["giver"]
    purse = _store().purse_get(_wid(), giver)
    if seed["pattern"] in PUBLIC_PATTERNS or purse >= PB["contract_poor_purse"]:
        return cast["reward"], None, None
    rows = [(r["item_id"], _store().get_item(r["item_id"]))
            for r in _store().inventory(_wid(), giver)]
    rows = [(i, it) for i, it in rows if it and it.get("kind") != "key"]
    if not rows:
        return None
    item_id, it = max(rows, key=lambda x: x[1].get("worth", 0))
    return 0, item_id, it.get("name")


def _has_hook(persona: dict) -> bool:
    """Persona material a life-goal can hang on: something the NPC wants/covets (real fields written
    by worldgen persona_llm.py — wants/valuables), not a placeholder empty persona."""
    return bool((persona or {}).get("wants")) or bool((persona or {}).get("valuables"))


def _has_grudge(state) -> bool:
    return any(rel.get("affinity", 0.0) < -0.2 for rel in (state.relationships or {}).values())


def _plan_candidates(people: dict, gt: int) -> list[str]:
    """Up to quest_plan_n agenda-less NPCs with persona material (wants/valuables) or a grudge
    (affinity edge < -0.2) — deterministic order seeded by the day, no live agenda already."""
    day = gt // 1440
    pool = [pid for pid, p in sorted(people.items())
            if not any(getattr(ag, "status", "active") == "active" for ag in (p.state.agendas or []))
            and (_has_hook(p.persona) or _has_grudge(p.state))]
    random.Random(f"plan|{day}").shuffle(pool)
    return pool[:PB["quest_plan_n"]]


def _seed_agendas(people: dict, gt: int) -> None:
    """Morning agenda seeding: give up to quest_plan_n agenda-less NPCs a life-goal so the sifter has
    material to work with (patterns need an OPEN milestone — seeds.py:_open_milestone). Mirrors
    _make_contract's lazy plan_agenda call (contracts.py:172-175) exactly: same MWorld() stub, same
    ctx shape. Populates state.agendas in memory only — same lifecycle as deals.py:155 (no new
    persistence; save_npc_state deliberately never writes agendas)."""
    cands = _plan_candidates(people, gt)
    if not cands:
        return
    mgr = core._model()
    for pid in cands:
        p = people[pid]
        try:
            ag = plan_agenda(p.state, MWorld(), {"roles": {pid: p.role}}, mgr)
        except LLMUnavailable:
            log.info("quests: LLM недоступен — посев агенд прерван на %s", pid)
            return
        if ag:
            if p.state.agendas is None:
                p.state.agendas = []
            p.state.agendas.append(ag)
            _npc_save(pid)


def quest_morning() -> list[str]:
    from aidnd.server.play.engine.quests import director

    people = _S.get("people") or {}
    if not people:
        return []
    news = director.tick_morning()                    # expire-compost + overtaken-recheck — EVERY
                                                        # morning, even ones that surface no new quest
    gt = _gt()
    occupied = director.window_occupied()             # beat-aware — a bumped waiter never blocks it
    if not occupied:
        _seed_agendas(people, gt)                      # NPCs without a live agenda get one (quest_plan_n)
    raw = _store().deeds(_wid(), since_gt=gt - salience.FRESH_DAYS * 1440, limit=60)
    deeds_by_id = {d["id"]: d for d in raw}
    pool = seeds.sift(people, raw, gt, flag_get=lambda k: _store().flag_get(_wid(), k))
    if not pool:
        return news
    ctx = _ctx(deeds_by_id, gt)
    for s in pool:
        salience.score(s, ctx)
    pool.sort(key=lambda s: -s["score"])
    if occupied and not director.would_interrupt(pool[0]["score"]):
        return news                                   # quiet morning — no judge/framer LLM calls at all
    topk = pool[:PB["quest_topk"]]
    try:
        kept = framing.judge(topk, deeds_by_id, _names(), core._model())
    except LLMUnavailable:
        log.info("quests: LLM недоступен — судья пропущен, утро без нового дела")
        return news
    if not kept:
        return news
    admitted = director.admit(kept)                  # window/interrupt decision (replaces [:1])
    if admitted is None:
        return news
    seed = admitted
    cid = f"ct:sift:{seed['giver']}:{gt}"
    _gate_twist(seed, cid)                            # PB['quest_twist_p'] — before framer (needs seed['twist'])
    giver = people[seed["giver"]]
    villain = people.get(seed["cast"].get("villain"))
    # cast/reward computed BEFORE framer (moved up from below) so a real coin reward — not just the
    # seed's own true target value — can be fed into the pitch prompt and its number-validator
    c = casting.cast(seed, giver.state, villain.state if villain else None, _store(), _wid())
    rw = _reward(seed, c)
    if rw is None:                                   # poor private giver, no item — honest skip
        log.info("quests: seed %s пропущен — заказчику нечем платить", seed.get("sid"))
        return news
    reward, reward_item, reward_name = rw
    try:
        art = framing.framer(seed, _allowed(seed), core._model(), reward=reward if not reward_item else None)
    except LLMUnavailable:
        log.info("quests: LLM недоступен — фреймер пропущен, утро без нового дела")
        return news
    if not art:
        return news
    _ensure_milestone(seed)                          # grievance patterns: materialize a real milestone
    from aidnd.mind.agenda import Milestone
    m = Milestone(desc="", kind=seed["goal"]["kind"], target=seed["goal"]["target"],
                  done=dict(seed["goal"]["done"]))
    roles = {"giver": seed["giver"], "villain": seed["cast"].get("villain"),
             "prize": seed["cast"].get("prize")}
    data = {"giver": seed["giver"], "giver_name": seed["giver_name"],
            "step": 0, "steps": [c["step"]], **c["step"],
            "reward": reward, "reward_item": reward_item, "reward_name": reward_name,
            "pitch": art["pitch"], "why": seed["giver_name"],
            "src": "sift", "seed": seed,
            "arc": {"beat": "foreshadow", "fore_left": PB["quest_foreshadow_ticks"]}, "roles": roles,
            "done_any": bridge.make_done_any(m),
            "framer": art, "dc": c["dc"]}
    if occupied:
        director.bump_weakest()                       # everything that could fail has succeeded —
                                                        # only now demote the incumbent to waiting
    _store().save_contract(_wid(), cid, "queued", data)
    _store().flag_set(_wid(), f"qrecent|{seed['pattern']}",
                      str(int(_store().flag_get(_wid(), f"qrecent|{seed['pattern']}") or 0) + 1))
    news.append(f"в городе зреет дело: {seed['giver_name']} ищет, кому довериться")
    return news                                        # tick_morning already ran at top-of-function


def _surface(cid: str, ct: dict) -> None:
    """Promote a queued emergent contract to the player (Inc 2: immediately; Inc 3: director-timed).
    Private → status 'offered' (dialogue's contract_accept picks it up); public grievance/bounty →
    status 'board' (merges onto the shared board)."""
    data = {k: v for k, v in ct.items() if k not in ("id", "status")}
    data["arc"] = {"beat": "offered"}
    if ct["seed"]["pattern"] in PUBLIC_PATTERNS:
        _store().save_contract(_wid(), cid, "board", data)
    else:
        _store().save_contract(_wid(), cid, "offered", data)


def _expire_stale() -> list[str]:
    """Compost: an emergent offer unaccepted for quest_offer_days closes; the giver keeps his agenda
    (he acts on it himself → new deeds → next sift). Private grief never leaks to a public board.

    Also composts bumped rows ('queued', arc.beat='foreshadow-pending'): bump_weakest() only demotes
    them out of the director's window — nothing else ever re-surfaces or closes them, so without this
    they'd sit forever as orphaned rows. Same age/compost semantics as a live offer; the giver keeps
    his agenda either way."""
    gt, news = _gt(), []
    for status in ("offered", "board", "queued"):
        for ct in _store().contracts(_wid(), status):
            if ct.get("src") != "sift":
                continue
            if status == "queued" and (ct.get("arc") or {}).get("beat") != "foreshadow-pending":
                continue                              # freshly queued (not yet surfaced) — leave alone
            try:
                born = int(str(ct["id"]).rsplit(":", 1)[-1])
            except (ValueError, IndexError):
                continue
            if gt - born < PB["quest_offer_days"] * 1440:
                continue
            data = {k: v for k, v in ct.items() if k not in ("id", "status")}
            data["arc"] = {"beat": "expired"}
            _store().save_contract(_wid(), ct["id"], "closed", data)
            news.append(f"{ct.get('giver_name', 'кто-то')} махнул рукой — займётся делом сам")
    return news


def _j_beat_overtaken(cid: str, line: str, giver_name: str) -> None:
    """Guarded journal call (house pattern, twist.py:10): active/accepted overtaken quests get a
    closing beat; queued/offered/board never reached the player's journal yet."""
    try:
        from aidnd.server.play.engine.journal import j_beat
    except ImportError:
        return
    try:
        j_beat(cid, "overtaken", {"giver_line": line, "giver_name": giver_name})
    except Exception:  # noqa: BLE001
        pass


def _milestone_still_open(giver_state, anchor: dict, people: dict | None = None) -> bool:
    """True if some ACTIVE agenda's CURRENT milestone still carries the anchoring done predicate
    (spec §6 'still open')."""
    for ag in giver_state.agendas or []:
        if getattr(ag, "status", "active") != "active":
            continue
        m = ag.current() if hasattr(ag, "current") else None
        if m is None:
            continue
        if dict(m.done) == dict(anchor):
            return True
        if people:
            resolved = seeds._resolve_done(m.done, people)
            if resolved is not None and dict(resolved) == dict(anchor):
                return True
    return False


def _recheck_overtaken() -> list[str]:
    """Morning evidence re-check (spec §6 / §3a EVID node): for every LIVE emergent (src:'sift')
    contract — queued/offered/board (not yet accepted) AND active (accepted) — verify the anchored
    milestone (done_any[0]) still anchors an open agenda for the giver. If the giver already advanced
    past it himself, or he's simply gone (dead/departed — absent from the live pool), the offer/quest
    is MOOT: close 'overtaken' with an honest in-fiction giver line; the giver keeps whatever agenda
    he already has (private grief never leaks to a board).

    A currently-true predicate the giver's OWN agenda hasn't consumed yet is not moot — that's a
    genuine completion and fires honestly through _sift_maybe_close on the player's next
    give/move/talk action (contracts.py:400); this recheck never preempts that route.

    Ordering note: tick_morning() runs _expire_stale() before this (director.py:85), so a bumped
    queued row already composted by age is already 'closed' by the time this queries the store fresh
    — it is never seen here, so it can't be double-closed."""
    people = _S.get("people") or {}
    news = []
    for status in ("queued", "offered", "board", "active"):
        for ct in _store().contracts(_wid(), status):
            if ct.get("src") != "sift":
                continue
            giver = people.get(ct.get("giver"))
            anchor = (ct.get("done_any") or [{}])[0]
            if giver is not None and _milestone_still_open(giver.state, anchor, people):
                continue                              # milestone still open — offer/quest stands
            data = {k: v for k, v in ct.items() if k not in ("id", "status")}
            data["arc"] = {"beat": "overtaken"}
            _store().save_contract(_wid(), ct["id"], "closed", data)
            line = f"{ct.get('giver_name', 'кто-то')}: спасибо, но дело уж улажено — поздно"
            news.append(line)
            if status == "active":
                _j_beat_overtaken(ct["id"], line, ct.get("giver_name", "кто-то"))
    return news
