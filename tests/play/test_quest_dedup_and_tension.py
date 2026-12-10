"""Tests for quest candidate deduplication, nonlinear contract twists, and sustained room tension."""

from __future__ import annotations

import asyncio
import os
import tempfile

import pytest

from aidnd.combat.engine import Encounter
from aidnd.mind import Body, NpcConfig, NpcState, World
from aidnd.server.play.engine import core
from aidnd.server.play.engine.loop.live.conductor import (
    _TENSION_ACTIVE,
    _score_impulses,
    _update_tension,
)
from aidnd.server.play.engine.session import persist
from aidnd.server.play.handlers import dialogue as dlg_mod
from aidnd.server.play.mechanics import combat as cb_mod
from aidnd.server.play.mechanics import contracts as ct_mod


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


def test_contract_candidates_deduplicate_claimed_containers(isolated_world):
    pids = list(core._S["people"].keys())
    giver1, giver2 = pids[0], pids[1]
    cands0 = ct_mod._contract_candidates(giver1)
    container_cands = [c for c in cands0 if "(" in c["where"] and not c["where"].startswith("при ")]
    assert container_cands, "expected at least one container candidate in generated city"
    first = container_cands[0]

    # Claim that container in an active contract
    core._store().save_contract(
        core._wid(),
        "ct:dedup:1",
        "active",
        {
            "giver": giver1,
            "giver_name": core._S["people"][giver1].name,
            "kind": "bring",
            "want": first["name"],
            "where": first["where"],
            "reward": 10,
        },
    )
    cands_after = ct_mod._contract_candidates(giver2)
    assert all(c["where"].lower() != first["where"].lower() for c in cands_after)


def test_warn_contract_target_flips_relationships_and_logs_twist(isolated_world):
    pids = list(core._S["people"].keys())
    giver_id, target_id = pids[0], pids[1]
    giver, target = core._S["people"][giver_id], core._S["people"][target_id]
    core._S["crof"][target_id] = core._S["loc"]
    core._store().purse_add(core._wid(), target_id, 15)

    cid = "ct:kill:twist1"
    core._store().save_contract(
        core._wid(),
        cid,
        "active",
        {
            "giver": giver_id,
            "giver_name": giver.name,
            "kind": "dead",
            "target": target_id,
            "target_name": target.name,
            "where": f"человек: {target.name}",
            "reward": 20,
        },
    )
    card = asyncio.run(dlg_mod.npc_card(_FakeReq({"npc": target_id})))
    assert any(w["id"] == cid for w in card["warn_contracts"])

    cb_mod._pc_coins()
    coins0 = cb_mod._pc_coins()
    res = asyncio.run(dlg_mod.contract_warn(_FakeReq({"npc": target_id, "contract_id": cid})))
    assert res.get("warned") is True
    assert not any(c["id"] == cid for c in core._store().contracts(core._wid(), "active"))
    assert any(c["id"] == cid for c in core._store().contracts(core._wid(), "closed"))
    assert target.state.relationships[core.PLAYER]["trust"] >= 0.35
    assert giver.state.relationships[core.PLAYER]["affinity"] <= -0.35
    assert cb_mod._pc_coins() > coins0


def test_incident_goal_parley_resolves_nonlethally(isolated_world, monkeypatch):
    resolved = []
    from aidnd.server.play.engine import incidents as inc_mod

    monkeypatch.setattr(inc_mod, "incident_resolve", lambda iid, fallen: (resolved.append((iid, fallen)) or ["Инцидент улажен."]))

    pid, npc = next(iter(core._S["people"].items()))
    core._store().save_contract(
        core._wid(),
        "ct:inc:1",
        "active",
        {"kind": "incident", "target": "inc:test", "giver": "board", "reward": 15},
    )
    core._S["dungeon"] = {
        "lair": {"id": "inc:test", "name": "Склад банды", "cr": 1.0, "env": "Ruin"},
        "d": {"name": "Склад банды", "goal": 3},
        "inc": "inc:test",
        "cleared": set(),
        "fall_pending": {3: [pid]},
    }
    pc_u = cb_mod._pc_combatant()
    pc_u.cha_mod = 16
    chief_u = cb_mod._combatant_from_npc(pid, npc)
    chief_u.side = "foes"
    chief_u.hp = 1
    enc = Encounter([pc_u], [chief_u], seed="inc-parley", obstacles=set())
    enc.order = ["pc", pid]
    enc.ti = 0
    core._S["combat"] = {"enc": enc, "droom": 3, "head": {"name": "Штаб"}}

    res = asyncio.run(cb_mod.combat_act(_FakeReq({"type": "parley"})))
    assert res.get("over") is not None
    assert res["over"]["status"] == "parley"
    assert resolved == [("inc:test", [])]
    assert not core._store().flag_get(core._wid(), f"dead|{pid}")
    assert any(c["id"] == "ct:inc:1" for c in core._store().contracts(core._wid(), "done"))
    core._S["dungeon"] = None


def test_sustained_room_tension_decays_gradually_and_elevates_keeper_impulse():
    lv = {"clock": 1, "place": "Таверна", "roles": {"keeper": "трактирщик", "guest": "портной"}, "greeted": set()}
    t0 = _update_tension(lv, "чужак обнажил оружие, никого не назвав!")
    assert t0 == 1.0
    t1 = _update_tension(lv, None)
    assert t1 == pytest.approx(0.7, abs=1e-3)
    assert t1 >= _TENSION_ACTIVE
    t2 = _update_tension(lv, None)
    assert t2 == pytest.approx(0.49, abs=1e-3)
    assert t2 >= _TENSION_ACTIVE

    # Keeper gets elevated impulse under sustained tension even without fresh salient event
    w = World()
    w.add(Body(id="keeper", place="Таверна"))
    w.add(Body(id="guest", place="Таверна"))
    st_k = NpcState(NpcConfig(id="keeper", name="Хозяин", traits={"bravery": 0.5, "sociability": 0.5}))
    st_k.on_shift = 1.0
    st_g = NpcState(NpcConfig(id="guest", name="Гость", traits={"bravery": 0.2, "sociability": 0.5}))
    w.npc_minds = {"keeper": st_k, "guest": st_g}
    impulses, _, _ = _score_impulses(["keeper", "guest"], w, lv, None, None, {}, set(), set())
    assert impulses["keeper"][1] == "напряжение"
    assert impulses["keeper"][0] > impulses["guest"][0]

    # Decays to zero after enough quiet ticks
    for _ in range(5):
        _update_tension(lv, None)
    assert lv["tension"] == 0.0
    assert "tension_cause" not in lv
