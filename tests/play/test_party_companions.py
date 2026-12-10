"""Tests for live D&D party companions: mind-derived recruitment, combat AI, loot cut, and real death."""

from __future__ import annotations

import asyncio
import os
import tempfile

import pytest

from aidnd.combat.engine import Encounter
from aidnd.combat.model import Combatant, bestiary, from_monster, from_npc, from_pc
from aidnd.server.play.engine import core
from aidnd.server.play.engine.session import persist
from aidnd.server.play.mechanics import combat as cb_mod
from aidnd.server.play.mechanics import party as party_mod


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


def _place_npc_here(pid: str):
    core._S["crof"][pid] = core._S["loc"]


def test_recruit_terms_reflect_mind_traits_and_relationship(isolated_world):
    p = next(iter(core._S["people"].values()))
    # Hostile refuses
    p.state.relationships[core.PLAYER] = {"affinity": -0.5, "trust": 0.0, "fear": 0.0}
    t_hostile = party_mod.recruit_terms(p)
    assert t_hostile["willing"] is False

    # Timid neutral refuses
    p.state.relationships[core.PLAYER] = {"affinity": 0.0, "trust": 0.0, "fear": 0.0}
    p.state.config.traits["bravery"] = 0.15
    assert party_mod.recruit_terms(p)["willing"] is False

    # Friend joins free
    p.state.relationships[core.PLAYER] = {"affinity": 0.45, "trust": 0.4, "fear": 0.0}
    t_friend = party_mod.recruit_terms(p)
    assert t_friend["willing"] is True
    assert t_friend["fee"] == 0 and t_friend["cut_pct"] == 0

    # Neutral brave mercenary asks upfront fee + cut
    p.state.relationships[core.PLAYER] = {"affinity": 0.0, "trust": 0.0, "fear": 0.0}
    p.state.config.traits["bravery"] = 0.75
    p.state.config.traits["greed"] = 0.8
    t_merc = party_mod.recruit_terms(p)
    assert t_merc["willing"] is True
    assert t_merc["fee"] > 0 and t_merc["cut_pct"] >= 20


def test_recruit_follow_dismiss_and_loot_share(isolated_world):
    pid, p = next(iter(core._S["people"].items()))
    _place_npc_here(pid)
    p.state.relationships[core.PLAYER] = {"affinity": 0.0, "trust": 0.0, "fear": 0.0}
    p.state.config.traits["bravery"] = 0.75
    p.state.config.traits["greed"] = 0.6
    terms = party_mod.recruit_terms(p)

    cb_mod._pc_coins()
    core._store().purse_add(core._wid(), "pc", 50)
    coins0 = cb_mod._pc_coins()

    res = asyncio.run(party_mod.recruit_companion(_FakeReq({"npc": pid})))
    assert res.get("recruited") is True
    assert cb_mod._pc_coins() == coins0 - terms["fee"]
    assert pid in party_mod.party_ids()

    # Companion follows player across nodes
    other_node = next(n for n in core._S["geom"]["_xy"] if n != core._S["loc"])
    party_mod.party_follow(other_node)
    assert core._S["crof"][pid] == other_node

    # Post-combat wrapup shares loot and strengthens bond
    pc_u = cb_mod._pc_combatant()
    ally_u = party_mod.party_combatants()[0]
    goblin = from_monster(next(r for r in bestiary() if r["id"] == "srd:goblin"), "f0")
    goblin.alive = False
    enc = Encounter([pc_u, ally_u], [goblin], seed="party-share", obstacles=set())
    pc_before = cb_mod._pc_coins()
    npc_before = core._store().purse_get(core._wid(), pid)
    narr = party_mod.party_combat_wrapup(enc, loot_coins=20, place_name="Логово", won=True)
    assert any("Доля спутников" in line for line in narr)
    assert cb_mod._pc_coins() < pc_before
    assert core._store().purse_get(core._wid(), pid) > npc_before
    assert p.state.relationships[core.PLAYER]["trust"] > 0

    # Dismiss works cleanly
    core._S["loc"] = other_node
    dres = asyncio.run(party_mod.dismiss_companion(_FakeReq({"npc": pid})))
    assert dres.get("dismissed") is True
    assert pid not in party_mod.party_ids()


def test_fallen_companion_dies_permanently(isolated_world):
    pid, p = next(iter(core._S["people"].items()))
    _place_npc_here(pid)
    p.state.relationships[core.PLAYER] = {"affinity": 0.5, "trust": 0.5, "fear": 0.0}
    res = asyncio.run(party_mod.recruit_companion(_FakeReq({"npc": pid})))
    assert res.get("recruited") is True

    pc_u = cb_mod._pc_combatant()
    ally_u = party_mod.party_combatants()[0]
    ally_u.hp = 0
    ally_u.alive = False
    goblin = from_monster(next(r for r in bestiary() if r["id"] == "srd:goblin"), "f0")
    goblin.alive = False
    enc = Encounter([pc_u, ally_u], [goblin], seed="party-death", obstacles=set())

    narr = party_mod.party_combat_wrapup(enc, loot_coins=10, place_name="Пещера", won=True)
    assert any("пал в бою" in line for line in narr)
    assert core._store().flag_get(core._wid(), f"dead|{pid}")
    assert pid not in core._S["people"]
    assert pid not in party_mod.party_ids()


def test_brave_companion_protects_bloodied_pc_and_coward_flees():
    # Brave companion targets foe adjacent to bloodied PC over slightly closer foe elsewhere
    pc = from_pc({"str": 12, "dex": 12, "con": 12}, hp=4, max_hp=20)
    brave = from_npc("ally_b", "Страж", {"abilities": {"str": 16, "dex": 12, "con": 14}, "traits": {"bravery": 0.85}})
    f_near_ally = Combatant(id="f0", name="Гоблин А", side="foes", hp=12, max_hp=12, ac=10)
    f_near_pc = Combatant(id="f1", name="Гоблин Б", side="foes", hp=12, max_hp=12, ac=10)
    enc = Encounter([pc, brave], [f_near_ally, f_near_pc], seed="protect-1", obstacles=set())
    pc.x, pc.y = 2, 4
    f_near_pc.x, f_near_pc.y = 3, 4
    brave.x, brave.y = 4, 4
    f_near_ally.x, f_near_ally.y = 5, 4
    enc.ai_turn(brave)
    assert any("Гоблин Б" in line for line in enc.log)

    # Cowardly companion (<0.35 bravery, bloodied) flees to edge
    fled = False
    for s in range(25):
        pc2 = from_pc({"str": 12, "dex": 12, "con": 12}, hp=20, max_hp=20)
        coward = from_npc("ally_c", "Трус", {"abilities": {"str": 10, "dex": 12, "con": 10}, "traits": {"bravery": 0.2}})
        coward.hp = 2
        coward.max_hp = 12
        foe2 = Combatant(id="f0", name="Орк", side="foes", hp=20, max_hp=20, ac=12)
        enc2 = Encounter([pc2, coward], [foe2], seed=f"coward-{s}", obstacles=set())
        coward.x, coward.y = 1, 4
        foe2.x, foe2.y = 8, 4
        enc2.ai_turn(coward)
        if coward.fled:
            fled = True
            break
    assert fled
