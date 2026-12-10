"""Unit and integration tests for Pillar 2: Attention Economy (docs/sound-attention.md)."""

from __future__ import annotations

from aidnd.mind import Body, NpcConfig, NpcState, World, perceive
from aidnd.mind.act import score
from aidnd.server.play.engine.attention import (
    EventLedger,
    SceneEvent,
    collect_tick_events,
    duty_goal,
    novelty,
    rank_events,
    reaction_goals,
    record_npc_overheard,
    salience,
)
from aidnd.server.play.engine.session.config import PB

Z_NEAR = {"id": "z1", "name": "у стойки", "cx": 0.0, "cy": 0.0}
Z_MID = {"id": "z2", "name": "у очага", "cx": 7.0, "cy": 0.0}
Z_FAR = {"id": "z3", "name": "у входа", "cx": 14.0, "cy": 0.0}
Z_OUT = {"id": "z4", "name": "дальний угол", "cx": 40.0, "cy": 0.0}


def _make_npc(pid: str, name: str, *, role: str = "горожанин", traits: dict | None = None,
              on_shift: float = 0.0, faction: str = "town") -> NpcState:
    cfg = NpcConfig(
        id=pid,
        name=name,
        role=role,
        worldview={"faction": faction} if faction else {},
        traits={
            "bravery": 0.5, "greed": 0.4, "honesty": 0.6, "curiosity": 0.5,
            "pride": 0.4, "loyalty": 0.5, "sociability": 0.5, "ambition": 0.5,
            "lawful": 0.6, "irritability": 0.3, "malice": 0.2, "empathy": 0.5,
            "vengefulness": 0.3,
            **(traits or {}),
        },
    )
    st = NpcState(config=cfg)
    st.on_shift = on_shift
    return st


def test_salience_type_ordering_and_spatial_audibility():
    obs = _make_npc("npc:obs", "Томас")
    s_steel, t1 = salience(SceneEvent("e1", "steel", "pc", Z_NEAR, 1.0, "обнажил клинок"), obs, Z_NEAR)
    s_shout, _ = salience(SceneEvent("e2", "shout", "pc", Z_NEAR, 1.0, "крик!"), obs, Z_NEAR)
    s_speech, _ = salience(SceneEvent("e3", "speech", "pc", Z_NEAR, 0.8, "привет"), obs, Z_NEAR)
    s_arrival, _ = salience(SceneEvent("e4", "arrival", "pc", Z_NEAR, 0.8, ""), obs, Z_NEAR)
    s_ambient, _ = salience(SceneEvent("e5", "ambient", None, Z_NEAR, 0.8, "треск"), obs, Z_NEAR)

    assert t1 == "L1"
    assert s_steel > s_shout > s_speech > s_arrival > s_ambient > 0.0

    # Spatial tier decay: L1 > L2 > L3 > inaudible (0.0)
    ev = SceneEvent("e_sp", "speech", "pc", Z_NEAR, PB["sound_voice"], "добрый вечер")
    sc_l1, tier_l1 = salience(ev, obs, Z_NEAR)
    sc_l2, tier_l2 = salience(ev, obs, Z_MID)
    sc_l3, tier_l3 = salience(ev, obs, Z_FAR)
    sc_out, tier_out = salience(ev, obs, Z_OUT)
    assert (tier_l1, tier_l2, tier_l3, tier_out) == ("L1", "L2", "L3", None)
    assert sc_l1 > sc_l2 > sc_l3 > sc_out == 0.0


def test_relevance_self_reference_impression_and_beggar_parity():
    obs = _make_npc("npc:obs", "Хальд Медовар", faction="гильдия")
    ev_plain = SceneEvent("e1", "speech", "pc", Z_NEAR, 0.8, "погода сегодня сырая")
    ev_name = SceneEvent("e2", "speech", "pc", Z_NEAR, 0.8, "слыхал, Хальд Медовар ищет кузнеца")
    ev_fact = SceneEvent("e3", "speech", "pc", Z_NEAR, 0.8, "в гильдии снова шумно")

    s_plain, _ = salience(ev_plain, obs, Z_NEAR)
    s_name, _ = salience(ev_name, obs, Z_NEAR)
    s_fact, _ = salience(ev_fact, obs, Z_NEAR)
    assert s_name > s_fact > s_plain

    # Impression valence & beggar parity: known ally > neutral stranger >= squalid unknown
    ally = Body(id="npc:ally", place="у стойки", charisma=0.6, appearance=0.5, squalor=0.0)
    beggar = Body(id="pc", place="у стойки", charisma=0.3, appearance=0.1, squalor=0.9)
    obs.relationships["npc:ally"] = {"affinity": 0.8, "trust": 0.6, "fear": 0.0}

    s_ally, _ = salience(SceneEvent("ea", "arrival", "npc:ally", Z_NEAR, 0.8), obs, Z_NEAR, actor_body=ally)
    s_beg, _ = salience(SceneEvent("eb", "arrival", "pc", Z_NEAR, 0.8), obs, Z_NEAR, actor_body=beggar)
    assert s_ally > s_beg


def test_novelty_exponential_decay_and_ledger_pruning():
    ev = SceneEvent("e1", "shout", "pc", Z_NEAR, 1.0, "стой!", created_tick=10)
    assert novelty(ev, 10) == 1.0
    assert novelty(ev, 11) < novelty(ev, 10)
    assert novelty(ev, 12) < novelty(ev, 11)

    ledger = EventLedger()
    ledger.emit(ev)
    assert len(ledger.active_events(10)) == 1
    assert len(ledger.active_events(11)) == 1
    assert len(ledger.active_events(20)) == 0  # decayed below attn_novelty_floor


def test_duty_beats_stranger_arrival_but_loses_to_drawn_steel():
    w = World()
    w.link("у стойки", "у входа")
    keeper = _make_npc("npc:keep", "Нэлл", role="трактирщик", on_shift=PB["workplace_purpose_lift"])
    keeper.needs["purpose"] = 0.6
    keeper.needs["social"] = 0.1
    regular = _make_npc("npc:reg", "Борн", role="горожанин", on_shift=0.0, traits={"curiosity": 0.8})
    regular.needs["purpose"] = 0.05
    regular.needs["social"] = 0.1

    w.add(Body(id="npc:keep", place="у стойки", power=1.0))
    w.add(Body(id="npc:reg", place="у стойки", power=1.0))
    w.add(Body(id="pc", place="у стойки", charisma=0.3, appearance=0.2, squalor=0.6))

    # 1) Low-salience stranger arrival: keeper stays on duty, bored regular turns to converse
    arr_ev = [SceneEvent("arr:pc", "arrival", "pc", Z_NEAR, 0.75, "", created_tick=5)]
    keep_ranked = rank_events(arr_ev, keeper, Z_NEAR, w, clock=5, is_on_shift=True)
    keeper._attn_goals = reaction_goals(keep_ranked, keeper, w) + [duty_goal(keeper, place="у стойки")]
    top_keep_action, top_keep_goal, _ = score(keeper, w, perceive(keeper, w))[0]
    assert top_keep_goal is not None and top_keep_goal.meta.get("duty") is True
    assert top_keep_action.kind == "wait"  # keeps working at station

    reg_ranked = rank_events(arr_ev, regular, Z_NEAR, w, clock=5, is_on_shift=False)
    regular._attn_goals = reaction_goals(reg_ranked, regular, w)
    top_reg_action, top_reg_goal, _ = score(regular, w, perceive(regular, w))[0]
    assert top_reg_goal is not None and top_reg_goal.kind == "converse"
    assert top_reg_action.kind == "say" and top_reg_action.target == "pc"

    # 2) Drawn steel interrupts even the on-shift keeper (timid keeper flees / reacts to steel!)
    keeper.config.traits["bravery"] = 0.2
    steel_ev = [SceneEvent("steel:pc", "steel", "pc", Z_NEAR, 1.15, "чужак обнажил меч!", created_tick=6)]
    steel_ranked = rank_events(steel_ev, keeper, Z_NEAR, w, clock=6, is_on_shift=True)
    keeper._attn_goals = reaction_goals(steel_ranked, keeper, w) + [duty_goal(keeper, place="у стойки")]
    top_steel_action, top_steel_goal, _ = score(keeper, w, perceive(keeper, w))[0]
    assert top_steel_goal is not None and top_steel_goal.kind == "safe"
    assert top_steel_action.kind == "move"


def test_symmetric_npc_overheard_memory_and_collect_tick_events():
    obs = _make_npc("npc:bystander", "Ветл")
    line = "В подвале старой мельницы спрятан сундук с серебряными слитками и ключом"

    h1 = record_npc_overheard("npc:spk", "npc:bystander", obs, "Хальд", line, "L1", clock=1)
    assert h1 == line
    assert any(abs(m.importance - PB["sound_mem_l1"]) < 1e-6 for m in obs.memory.items)

    h2 = record_npc_overheard("npc:spk", "npc:bystander", obs, "Хальд", line, "L2", clock=2)
    assert h2 and "…" in h2
    assert any(abs(m.importance - PB["sound_mem_l2"]) < 1e-6 for m in obs.memory.items)

    h3 = record_npc_overheard("npc:spk", "npc:bystander", obs, "Хальд", line, "L3", clock=3, place="у очага")
    assert h3 and "у очага" in h3
    assert any(abs(m.importance - PB["sound_mem_l3"]) < 1e-6 for m in obs.memory.items)

    assert record_npc_overheard("npc:spk", "npc:bystander", obs, "Хальд", line, None, clock=4) is None

    # collect_tick_events gathers salient + pc_said into persistent ledger
    w = World()
    w.add(Body(id="pc", place="у стойки"))
    lv = {"place": "таверна", "zonemap": {"pc": "z1"}, "convs": []}
    evs = collect_tick_events(
        lv, w, [Z_NEAR, Z_MID], clock=3,
        salient="чужак выхватил нож!",
        pc_said="Кто тут главный?",
    )
    kinds = {e.kind for e in evs}
    assert "steel" in kinds and "speech" in kinds
