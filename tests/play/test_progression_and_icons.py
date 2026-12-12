"""Tests for 1,800+ RPG icon atlas, 6 class skill trees, infinite skill mastery,
situational skill forge, combat execution, and creative achievements."""

from __future__ import annotations

import os
import tempfile

import pytest

from aidnd.combat.engine import Encounter
from aidnd.combat.model import bestiary, from_monster
from aidnd.progression.achievements import ALL_ACHIEVEMENTS
from aidnd.progression.combat_exec import apply_combat_start_rules, execute_combat_skill
from aidnd.progression.icons import atlas_count, get_icon, render_svg, search_icons
from aidnd.progression.scaling import level_from_xp, rank_mult, rank_pct, skill_xp_needed
from aidnd.progression.skill_forge import ForgedSkillSpec, forge_creative_skill_from_spec
from aidnd.progression.state import (
    add_situational_skill,
    grant_skill_insight,
    grant_xp,
    learn_skill,
    load_prog,
    prog_view,
    record_skill_use,
    spend_stat,
    unlock_achievement,
)
from aidnd.progression.trees import ALL_SKILLS, CLASSES
from aidnd.server.play.engine import core
from aidnd.server.play.engine.pc.hero import _pc_cap_eff, _pc_max_hp
from aidnd.server.play.engine.session import persist
from aidnd.server.play.mechanics import combat as cb_mod


class _FakeReq:
    def __init__(self, body: dict):
        self._body = body

    async def json(self):
        return self._body


@pytest.fixture
def isolated_world(monkeypatch):
    from aidnd.server.play.engine.world import _play
    from aidnd.worldgen import WorldStore

    monkeypatch.setattr(persist, "_STORE", WorldStore(os.path.join(tempfile.mkdtemp(), "live.db")))
    core._S["city"] = None
    core._S["dungeon"] = None
    core._S["combat"] = None
    _play()
    core._S["gt"] = 8 * 60
    return None


def test_icon_atlas_has_1200_plus_valid_svg_icons():
    cnt = atlas_count()
    assert cnt >= 1200
    res = search_icons(q="sword", limit=20)
    assert res["total"] >= 10
    first_id = res["items"][0]["id"]
    svg = render_svg(first_id)
    assert svg is not None and svg.startswith("<svg") and "<path" in svg


def test_six_class_trees_have_204_unique_skills_with_unique_valid_icons():
    assert len(CLASSES) == 6
    assert len(ALL_SKILLS) == 204
    icons = [s.icon for s in ALL_SKILLS]
    assert len(set(icons)) == len(icons), "every class skill must have its own unique icon"
    for s in ALL_SKILLS:
        assert get_icon(s.icon) is not None, f"missing icon {s.icon} for {s.id}"
        assert s.kind in ("active", "trigger", "rule")
        assert s.effect.get("op"), f"skill {s.id} has no real mechanical op"
    for c in CLASSES:
        nodes = [s for s in ALL_SKILLS if s.cls == c.id]
        assert len(nodes) == 34
        assert sum(1 for n in nodes if n.node_shape == "origin") == 1
        assert sum(1 for n in nodes if n.node_shape == "hybrid") == 3
        assert sum(1 for n in nodes if n.node_shape == "fork") == 6
        assert sum(1 for n in nodes if n.node_shape == "keystone") == 6
    for a in ALL_ACHIEVEMENTS:
        assert get_icon(a.icon) is not None, f"missing icon {a.icon} for {a.id}"


def test_infinite_skill_rank_scaling_and_insights(isolated_world):
    # Level 1 hero starts with 3 D&D-paced skill picks (origin + arm + first fork)
    p0 = load_prog()
    assert p0["skill_points"] == 3
    assert "error" not in learn_skill("war_origin")
    res = learn_skill("war_wall_slam")
    assert "error" not in res
    assert res["rank"] == 1
    assert rank_pct(1) == 0

    # Higher tier requires its prerequisite
    bad = learn_skill("war_execution")
    assert "error" in bad
    ok2 = learn_skill("war_cleave")
    assert "error" not in ok2

    # Usage XP + Insights grow rank infinitely without cap
    for _ in range(15):
        record_skill_use("war_cleave", xp_gain=30)
    grant_skill_insight("war_cleave", "Раскрыл инерцию кругового замаха.", full_rank=True)
    p1 = load_prog()
    r = p1["skills"]["war_cleave"]["rank"]
    assert r >= 4
    assert rank_pct(r) > 0
    assert rank_mult(25) > rank_mult(12) > rank_mult(5) > rank_mult(1)
    assert skill_xp_needed(50) > skill_xp_needed(10)
    assert len(p1["skills"]["war_cleave"]["insights"]) == 1
    assert "ach_insight_first" in p1["achievements"]
    assert "ach_skill_rank_3" in p1["achievements"]


def test_exclusive_choice_fork_blocks_alternative_path(isolated_world):
    grant_xp(5000, "развилка")
    for sid in ("war_origin", "war_riposte", "war_feint_cut", "war_blood_tempo", "war_duel_edge"):
        assert "error" not in learn_skill(sid)
    # Rival choice in the same exclusive fork group must now be strictly blocked
    blocked = learn_skill("war_iron_parry")
    assert "error" in blocked
    assert "развилки" in blocked["error"]
    v = prog_view()
    war = next(c for c in v["classes"] if c["id"] == "warrior")
    rival = next(n for n in war["nodes"] if n["id"] == "war_iron_parry")
    assert rival["locked_by"] == "war_duel_edge"
    assert len(war["exclusives"]) == 3


def test_character_level_up_stats_and_max_hp(isolated_world):
    hp0 = _pc_max_hp()
    str0 = _pc_cap_eff().abilities["str"]
    grant_xp(450, "испытание")  # reaches level 3 -> +2 skill points, +1 stat point (at lvl 2)
    p = load_prog()
    lvl, _, _ = level_from_xp(p["xp"])
    assert lvl >= 3
    assert p["stat_points"] >= 1
    assert _pc_max_hp() > hp0
    res = spend_stat("str")
    assert "error" not in res
    assert _pc_cap_eff().abilities["str"] == str0 + 1


def test_active_class_skill_executes_in_combat_and_gains_mastery(isolated_world):
    assert "error" not in learn_skill("war_origin")
    assert "error" not in learn_skill("war_wall_slam")
    assert "error" not in learn_skill("war_cleave")
    pc_u = cb_mod._pc_combatant()
    f1 = from_monster(next(r for r in bestiary() if r["id"] == "srd:goblin"), "f0")
    f2 = from_monster(next(r for r in bestiary() if r["id"] == "srd:goblin"), "f1")
    enc = Encounter([pc_u], [f1, f2], seed="skill-cleave", obstacles=set())
    apply_combat_start_rules(enc)
    enc.order = ["pc", "f0", "f1"]
    enc.ti = 0
    pc_u.x, pc_u.y = 4, 4
    f1.x, f1.y = 5, 4
    f2.x, f2.y = 4, 5
    core._S["combat"] = {"enc": enc, "head": {"name": "Бой"}}

    st = cb_mod.combat_state()
    assert any(s["id"] == "war_cleave" for s in st["skills"])

    err, _notes = execute_combat_skill(enc, "war_cleave")
    assert err is None
    assert f1.hp < f1.max_hp and f2.hp < f2.max_hp
    assert load_prog()["skills"]["war_cleave"]["uses"] == 1
    core._S["combat"] = None


def test_creative_skill_forge_and_achievement_rewards(isolated_world):
    spec = ForgedSkillSpec(
        name="Огненный опрокид",
        desc="Швыряет жаровню и поджигает пол — ошеломляет врагов рядом.",
        origin="Опрокинул жаровню с углями на разбойников в таверне.",
        primitive="smoke_bomb",
        icon_tags=["fire", "flame", "coal"],
        category="combat",
        ach_title="Пироман-импровизатор",
        ach_desc="Превратил мебель таверны в оружие.",
    )
    c_skill, c_ach = forge_creative_skill_from_spec(spec, "tavern-brazier")
    assert get_icon(c_skill["icon"]) is not None
    assert get_icon(c_ach["icon"]) is not None
    add_situational_skill(c_skill)
    unlock_achievement(c_ach["id"], custom=c_ach)

    # Also test achievement that awards a real item + situational skill
    unlock_achievement("ach_on_a_thread")
    unlock_achievement("ach_solo_pack")

    v = prog_view()
    assert any(s["id"] == c_skill["id"] for s in v["custom_skills"])
    assert any(s["id"] == "sit_last_stand" for s in v["custom_skills"])
    assert any(a["id"] == c_ach["id"] and a["creative"] for a in v["achievements"])
    bag_names = [
        (core._store().get_item(r["item_id"]) or {}).get("name", "")
        for r in core._store().inventory(core._wid(), "pc")
    ]
    assert "Кольцо упорства" in bag_names


def test_progression_http_handlers(isolated_world):
    import asyncio

    from aidnd.server.play.handlers import progression as prog_h

    res = prog_h.get_progression()
    assert res["level"] == 1
    assert res["atlas_count"] >= 1800
    assert len(res["classes"]) == 6

    icons_res = prog_h.api_search_icons(q="dragon", limit=10)
    assert icons_res["total"] >= 1
    svg_resp = prog_h.api_icon_svg(icons_res["items"][0]["id"])
    assert svg_resp.status_code == 200
    assert b"<svg" in svg_resp.body

    learn_res = asyncio.run(prog_h.api_learn_skill(_FakeReq({"skill": "dip_origin"})))
    assert learn_res.get("learned") == "dip_origin"
    assert learn_res["prog"]["skill_points"] == 2


def test_passive_combat_and_world_rules_fire_and_gain_mastery_xp(isolated_world):
    from aidnd.progression.combat_exec import flush_combat_skill_xp
    from aidnd.server.play.handlers import magic as mag_h
    from aidnd.server.play.handlers import trade as tr_h
    from aidnd.server.play.mechanics import items as it_mod
    from aidnd.server.play.mechanics import party as party_mod

    # Give enough points to unlock origins + multiple passive rules across 4 classes
    grant_xp(18000, "мастерство")
    for sid in (
        "war_origin", "war_riposte", "war_wall_slam",
        "rng_origin", "rng_field_bandage", "rng_herbal_boost",
        "dip_origin", "dip_sharp_bargain", "dip_hire_discount",
        "mag_origin", "mag_rune_bolt", "mag_spark_ward", "mag_steady_candle",
    ):
        assert "error" not in learn_skill(sid)

    # 1. war_riposte triggers on melee miss + war_wall_slam slams foe into wall
    pc_u = cb_mod._pc_combatant()
    pc_u.ac = 28  # force foe melee miss so riposte fires deterministically
    pc_u.str_mod = 8
    foe = from_monster(next(r for r in bestiary() if r["id"] == "srd:goblin"), "f0")
    foe.hp = 30
    foe.max_hp = 30
    foe.str_mod = -5
    foe.dex_mod = -5
    enc = Encounter([pc_u], [foe], seed="passive-rules-1", obstacles=set())
    apply_combat_start_rules(enc)
    pc_u.x, pc_u.y = 10, 4
    foe.x, foe.y = 11, 4  # right against right arena wall!
    hp0 = foe.hp
    enc.act_attack(foe, "pc")
    assert foe.hp < hp0
    assert any("Рипост!" in line for line in enc.log)

    enc.acted = False
    hp1 = foe.hp
    enc.act_shove(pc_u, "f0")
    assert foe.hp < hp1
    assert any("таран" in line for line in enc.log)

    flush_combat_skill_xp(enc)
    p = load_prog()
    assert p["skills"]["war_riposte"]["uses"] >= 1
    assert p["skills"]["war_wall_slam"]["uses"] >= 1

    # 2. rng_herbal_boost amplifies healing potions and gains usage XP
    core._pc_hp(set_to=5)
    frag = it_mod._apply_consumable({
        "kind": "consumable", "name": "отвар",
        "attrs": {"святость": {"surface": 45, "true": 45}},
    })
    assert core._pc_hp() >= 13  # base +5 plus +3 herbal boost
    assert frag
    assert load_prog()["skills"]["rng_herbal_boost"]["uses"] >= 1

    # 3. dip_sharp_bargain lowers buy price & raises sell price; mag_steady_candle slows draw rate
    assert tr_h._trade_buy_mult() < 1.0
    assert tr_h._trade_sell_mult() > 1.0
    assert mag_h._draw_rate() < core.PB["draw_drain_per_s"]

    # 4. dip_hire_discount lowers mercenary fee/cut
    npc = next(iter(core._S["people"].values()))
    npc.state.relationships[core.PLAYER] = {"affinity": 0.0, "trust": 0.0, "fear": 0.0}
    npc.state.config.traits["bravery"] = 0.7
    npc.state.config.traits["greed"] = 0.5
    t = party_mod.recruit_terms(npc)
    assert t["willing"] is True and t["cut_pct"] < 23
