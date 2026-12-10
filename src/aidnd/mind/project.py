"""Two-channel Event projection (МОЗГ Inc2). Data-driven tag→axis tables (NOT code branches): the
same signature row lands as horror or grim satisfaction depending only on the witness's worldview
morals sign. Un-enriched rows → morals 0 → the moral lens is a no-op; the visceral channel still
fires. Emits appraise-shaped `dims` (PRE-gain — tick.appraise multiplies by emotion_gain downstream)
plus bystander relationship deltas. Zero new LLM. See
docs/superpowers/specs/2026-07-15-brain-design.md §3b/§4.2/§5-ExampleA.
"""

from __future__ import annotations

from .event import Event
from .model import NpcState
from .tunables import BRAIN  # the single brain-affect knob registry (U4) — one source for ev_*

TAG_AXIS = {                       # which worldview.morals axis a tag is scored against
    "убийство": "death", "смерть": "death", "осквернение-мёртвых": "death", "людоедство": "death",
    "насилие": "violence", "избиение": "violence",
    "воровство": "theft", "грабёж": "theft", "кража": "theft",
    "колдовство": "magic", "кощунство": "magic",
    "клятвопреступление": "authority", "вероломство": "authority",
    "чужак-насилие": "outsiders",
}
TABOO_KEYS = {"убийство", "воровство", "кощунство", "людоедство",
              "клятвопреступление", "осквернение-мёртвых", "кровосмешение"}



def _zero() -> dict:
    """A no-delta projection — every dim numerically 0.0 (intent False so `all(v==0.0)` holds)."""
    return {"dims": {"goal_impact": 0.0, "desert": 0.0, "harm": 0.0, "fear": 0.0,
                     "revulsion": 0.0, "intent": False},
            "rel": {"actor_fear": 0.0, "target_warmth": 0.0, "anchored": False}}


def _dominant(tags: list[str]) -> tuple[str, str] | None:
    """First tag present in TAG_AXIS (list is severity-ordered, §10) → (tag, axis)."""
    for t in tags:
        axis = TAG_AXIS.get(t)
        if axis is not None:
            return t, axis
    return None


def project_event(event: Event, witness_state: NpcState, perc: float,
                  affinity_target: float = 0.0) -> dict:
    """Land one Event on one witness through both channels.

    ``perc`` = audibility/sight tier weight in [0..1] (0 → the witness didn't perceive → no delta).
    Returns ``{"dims": {…}, "rel": {…}}``:
      * ``dims`` — appraise-shaped, PRE-gain (goal_impact/desert/harm/fear/revulsion/intent). Feed
        straight into ``tick.appraise`` (Task 2.2); it applies each channel's emotion_gain.
      * ``rel`` — bystander relationship deltas: fear-of-actor, warmth-to-target, and the ``anchored``
        flag (True only when the witness IS the target — self-harm anchors; a bystander stays loose).

    VISCERAL: physical_threat × (base + familiar·fear_prior) × perc, damped by the witness's own
    approval of violence; care-for-target = affinity_target + empathy → distress/grief.
    MORAL LENS: dominant tag → worldview.morals[axis]. Negative stance → outrage (× taboo mult if the
    tag is a personal taboo); positive stance → grim-satisfaction joy. Un-enriched → both zero.
    """
    if perc <= 0.0:
        return _zero()

    wv = witness_state.config.worldview or {}
    morals = wv.get("morals") or {}
    taboos = set(wv.get("taboos") or [])
    traits = witness_state.config.traits or {}

    # ── VISCERAL ──────────────────────────────────────────────────────────────────────────────
    fear_prior = 0.0
    if event.actor:
        fear_prior = float((witness_state.relationships.get(event.actor) or {}).get("fear", 0.0))
    viol_approval = max(0.0, float(morals.get("violence", 0.0)))
    harm = (event.physical_threat
            * (BRAIN["ev_harm_base"] + BRAIN["ev_harm_familiar"] * fear_prior)
            * perc
            * (1.0 - BRAIN["ev_viol_damp"] * viol_approval))
    care = affinity_target + BRAIN["ev_empathy_care"] * float(traits.get("empathy", 0.5))

    # ── MORAL LENS ────────────────────────────────────────────────────────────────────────────
    desert = outrage = approval = 0.0
    dom = _dominant(event.tags)
    if dom is not None:
        tag, axis = dom
        stance = float(morals.get(axis, 0.0))
        desert = stance
        if tag in taboos:
            # A personal taboo must trigger real moral outrage/anger even if the broad axis
            # (e.g. morals.death for a stoic guard) happens to be neutral or slightly positive.
            base_viol = max(0.35, -stance)
            desert = min(stance, -base_viol)
            outrage = base_viol * event.intensity * perc * BRAIN["ev_taboo_mult"]
            approval = 0.0
        else:
            outrage = max(0.0, -stance) * event.intensity * perc
            approval = max(0.0, stance) * event.intensity * perc * BRAIN["ev_approval_k"]

    goal_impact = -event.target_harm * care + approval
    control = BRAIN["ev_control_brave"] * float(traits.get("bravery", 0.5))

    # is_victim requires an actual violation signal (mapped tag, physical threat, or real harm done),
    # not merely target==witness — a bare structural match also covers gift recipients ("дар",
    # untagged in TAG_AXIS) and self-directed co-presence reads ("видит"), which must stay
    # unharmed/no-op. target_harm>0 is definitionally a victim even under a future unmapped tag
    # (poisoning/trap); gifts/co-presence carry harm 0 and never overlap beneficiary (harm<=0).
    is_victim = bool(event.target and event.target == witness_state.config.id
                     and (dom is not None or event.physical_threat > 0.0
                          or event.target_harm > 0.0))

    if is_victim:                                    # VICTIM branch (U1, §3b) — the one struck
        harm = harm * BRAIN["ev_victim_harm_mult"]   # 0 stays 0 → no fear on a threatless crime
        goal_impact = min(goal_impact, -BRAIN["ev_victim_gi"])    # floor → distress + couples anger
        desert = min(desert, -BRAIN["ev_victim_desert"])          # floor → deserved-anger fires
        control = 0.0                                # no bravery agency-dampening under the blow

    dims = {
        "goal_impact": goal_impact,     # >0 grim satisfaction → joy; <0 distress/grief
        "desert": desert,               # stance sign gates anger in appraise (deserved → no anger)
        "harm": harm,                   # visceral danger → fear (appraise: harm×(1−control))
        "fear": harm,                   # NB: appraise derives fear from `harm`; this key is NOT read
        "revulsion": outrage,           # → disgust in appraise
        "intent": True,                 # a witnessed act is deliberate
        "control": control,             # agency dampens fear/distress in appraise (0 for the victim)
    }
    close_loss = bool(not is_victim and event.target and event.target_harm >= 0.5 and affinity_target >= 0.4)
    bystander_aff = 0.0
    if not is_victim and event.actor and (outrage > 0.0 or (event.target_harm > 0.0 and care > 0.0)):
        sev = min(1.0, outrage + max(0.0, event.target_harm * care))
        bystander_aff = -BRAIN["ev_rel_aff"] * sev
    rel = {
        "actor_fear": ((BRAIN["ev_victim_rel_fear"] if is_victim and event.physical_threat > 0.0
                        else harm * BRAIN["ev_rel_fear"]) if event.actor else 0.0),
        "actor_aff": bystander_aff,
        "target_warmth": (BRAIN["ev_warmth"] * care
                          if event.target and event.target_harm <= 0.0 else 0.0),
        "anchored": is_victim or close_loss,
        # NEW (U1): the grudge affinity ceiling the raw block wrote by hand; applied in the apply loop
        "victim_affinity": (-BRAIN["ev_victim_aff"] if is_victim else None),
        # NEW: gates gift-warmth to the beneficiary only (was the apply-loop `w == event.target` check)
        # `not is_victim` keeps a victim's grudge from being watered down by warmth on a threatless
        # crime (theft: target_harm==0 too) — a real victim event never also counts as a gift.
        "beneficiary": bool(event.target and event.target == witness_state.config.id
                            and event.target_harm <= 0.0 and not is_victim),
    }
    return {"dims": dims, "rel": rel}


def _nudge(cur: float, want: float) -> float:
    """A feel/need tool NUDGES a channel by at most ±feel_nudge_cap, never overwrites it (spec §5-U3)
    — a model reply cannot erase a justified grudge or hunger in one call."""
    cap = BRAIN["feel_nudge_cap"]
    return round(max(0.0, min(1.0, cur + max(-cap, min(cap, want - cur)))), 6)


def _land(state, dims, rel, source=None, seed=None, feel=None, *, passive: bool = False) -> None:
    """THE apply sink (U2/U3). Every writer — the fan-out, co-presence, (U3) self-feeling — lands its
    already-projected `dims`/`rel` on ONE witness through here, so emotion/emotion_target/relationships
    are mutated in exactly one place. `dims` → tick.appraise (×emotion_gain); `rel` → the bystander/
    victim/beneficiary relationship writes (keyed on `source`); `seed` (co-presence only) → the
    once-only relationship prior + memory note. `feel` (U3): a self-feeling self-event
    {"channel","want","need"} — nudge the named channel by ±feel_nudge_cap and self-target it, NOT
    an appraisal of an external act. Zero LLM. Spec §3b/§5-U2/§5-U3."""
    from .tick import appraise  # local import: mind/tick imports model → avoid a load cycle

    if feel is not None:                                 # SELF-FEELING arm (U3) — nudge, not appraise
        channel, want = feel["channel"], feel["want"]
        pool = state.needs if feel.get("need") else state.emotion
        pool[channel] = _nudge(pool.get(channel, 0.0), want)
        if not feel.get("need") and source:
            state.emotion_target[channel] = source       # an emotion self-targets (channel = me)
        return

    appraise(state, dims, source=source, passive=passive)
    if source:
        if rel.get("actor_fear", 0.0) > 0.0:
            r = state.rel(source)
            r["fear"] = max(r.get("fear", 0.0), rel["actor_fear"])
            r["anchored"] = r.get("anchored", False) or rel.get("anchored", False)
        if rel.get("actor_aff", 0.0) < 0.0:
            r = state.rel(source)
            r["affinity"] = max(-1.0, r.get("affinity", 0.0) + rel["actor_aff"])
            r["anchored"] = r.get("anchored", False) or rel.get("anchored", False)
        if rel.get("victim_affinity") is not None:               # the victim's anchored grudge (U1)
            r = state.rel(source)
            r["affinity"] = min(r.get("affinity", 0.0), rel["victim_affinity"])
            r["anchored"] = True
        if rel.get("target_warmth", 0.0) > 0.0 and rel.get("beneficiary"):
            r = state.rel(source)                                # beneficiary warms toward the giver
            r["affinity"] = max(-1.0, min(1.0, r.get("affinity", 0.0) + rel["target_warmth"]))
            r["anchored"] = True
    if seed is not None and source:                              # co-presence once-seed (U2)
        if seed.get("once") and source in state.relationships:
            return                                               # already know them — no re-seed
        prior = seed.get("prior")
        if prior is not None:
            state.relationships[source] = dict(prior)
            remember = seed.get("remember")
            if remember:
                state.memory.add(remember, seed.get("clock", 0), importance=0.4, about=[source])


_EVENT_MEMORY = {
    "убийство": "видел(а) убийство прямо на своих глазах",
    "насилие": "видел(а) жестокую драку и нападение",
    "грабёж": "видел(а) открытый грабёж",
    "воровство": "видел(а) кражу на своих глазах",
    "кража": "видел(а) кражу на своих глазах",
}


def project_and_apply(event: Event, witnesses, perceive, *, clock: int = 0) -> None:
    """Land one Event on every witness who perceived it — the fan-out (МОЗГ Inc2, spec §3b)."""
    dom = _dominant(event.tags)
    ev_line = _EVENT_MEMORY.get(dom[0]) if dom else None
    for w in witnesses:
        if event.actor and w.config.id == event.actor:
            continue
        perc = float(perceive(w) or 0.0)
        if perc <= 0.0:
            continue                                        # didn't hear/see → no delta at all
        aff_t = (
            float((w.relationships.get(event.target) or {}).get("affinity", 0.0))
            if (event.target and event.target != w.config.id)
            else 0.0
        )
        out = project_event(event, w, perc, affinity_target=aff_t)
        _land(w, out["dims"], out["rel"], source=event.actor)
        if ev_line and event.intensity >= 0.4 and w.config.id != event.target:
            about = [x for x in (event.actor, event.target) if x]
            recent = [m.text for m in w.memory.items[-4:]]
            if not any(ev_line in t or (event.actor and event.actor in (m.about or []) and m.kind == "event")
                       for m, t in zip(w.memory.items[-4:], recent)):
                w.memory.add(ev_line, clock, min(0.95, 0.5 + 0.4 * event.intensity),
                             kind="event", about=about)
