"""Integration tests for tactical combat API: in-combat potions and parley wrapups."""

from __future__ import annotations

import asyncio
import os
import tempfile

import pytest

from aidnd.combat.engine import Encounter
from aidnd.combat.model import bestiary, from_monster
from aidnd.server.play.engine import core
from aidnd.server.play.engine.session import persist
from aidnd.server.play.mechanics import combat as cb_mod
from aidnd.server.play.mechanics.items import _put_graph_item


@pytest.fixture
def isolated_world(monkeypatch):
    from aidnd.server.play.engine.world import _play
    from aidnd.worldgen import WorldStore

    monkeypatch.setattr(persist, "_STORE", WorldStore(os.path.join(tempfile.mkdtemp(), "live.db")))
    core._S["city"] = None
    _play()
    core._S["gt"] = 8 * 60
    return None


class _FakeReq:
    def __init__(self, body: dict):
        self._body = body

    async def json(self):
        return self._body


def test_combat_use_item_heals_and_logs(isolated_world):
    from aidnd.server.play.engine.core import _S, _pc_hp, _store, _wid

    iid = _put_graph_item("целебный отвар", "plain", seed="cb-heal-1")
    pc_u = cb_mod._pc_combatant()
    pc_u.hp = max(1, pc_u.max_hp - 6)
    _pc_hp(set_to=pc_u.hp)
    foe = from_monster(next(r for r in bestiary() if r["id"] == "srd:goblin"), "f0")
    enc = Encounter([pc_u], [foe], seed="api-heal", obstacles=set())
    enc.order = ["pc", "f0"]
    enc.ti = 0
    pc_u.x, pc_u.y = 0, 0
    foe.x, foe.y = 11, 8
    _S["combat"] = {"enc": enc, "head": {"name": "Бой"}}

    st0 = cb_mod.combat_state()
    assert st0["active"] is True
    assert any(c["id"] == iid for c in st0["consumables"])

    hp_before = pc_u.hp
    res = asyncio.run(cb_mod.combat_act(_FakeReq({"type": "use_item", "item": iid})))
    assert "error" not in res
    assert res["hp"] > hp_before
    assert any("использует" in line for line in res["combat"]["log"])
    assert not any(r["item_id"] == iid for r in _store().inventory(_wid(), "pc"))
    _S["combat"] = None


def test_duel_parley_ends_peacefully_without_murder_crime(isolated_world):
    from aidnd.server.play.engine.core import _S, _store, _wid

    people = _S["people"]
    pid, npc = next(iter(people.items()))
    pc_u = cb_mod._pc_combatant()
    pc_u.cha_mod = 15
    npc_u = cb_mod._combatant_from_npc(pid, npc)
    npc_u.side = "foes"
    npc_u.hp = 1
    enc = Encounter([pc_u], [npc_u], seed="duel-parley", obstacles=set())
    enc.order = ["pc", pid]
    enc.ti = 0
    _S["combat"] = {"enc": enc, "npc": pid, "loc": _S["loc"], "head": {"name": npc.name}}
    cb_mod._pc_coins()
    _store().purse_add(_wid(), "pc", 20)
    coins_before = cb_mod._pc_coins()

    res = asyncio.run(cb_mod.combat_act(_FakeReq({"type": "parley", "gold": 5})))
    assert res.get("over") is not None
    assert res["over"]["status"] == "parley"
    assert not _store().flag_get(_wid(), f"dead|{pid}")
    assert pid in _S["people"]
    assert cb_mod._pc_coins() == coins_before - 5
    assert any("миром" in line for line in res["over"]["narr"])
    assert _S["combat"] is None


def test_lair_parley_clears_lair_and_closes_guild_contract(isolated_world):
    from aidnd.server.play.engine.core import _S, _store, _wid

    lair = cb_mod._lairs()[0]
    _store().purse_add(_wid(), "guild", 100)
    _store().save_contract(
        _wid(),
        f"ct:guild:{lair['id']}",
        "active",
        {"kind": "clear", "target": lair["id"], "reward": 20, "giver": "guild"},
    )
    pc_u = cb_mod._pc_combatant()
    pc_u.cha_mod = 16
    goblin = from_monster(next(r for r in bestiary() if r["id"] == "srd:goblin"), "f0")
    goblin.hp = 1
    enc = Encounter([pc_u], [goblin], seed="lair-parley", obstacles=set())
    enc.order = ["pc", "f0"]
    enc.ti = 0
    _S["combat"] = {"enc": enc, "lair": lair, "head": {"name": lair["name"]}}

    coins0 = cb_mod._pc_coins()
    res = asyncio.run(cb_mod.combat_act(_FakeReq({"type": "parley"})))
    assert res.get("over") is not None
    assert res["over"]["status"] == "parley"
    assert _store().flag_get(_wid(), f"cleared|{lair['id']}")
    assert cb_mod._pc_coins() == coins0 + 20
    assert any("Переговоры удались" in line for line in res["over"]["narr"])
    assert _S["combat"] is None
