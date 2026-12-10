"""Session-agnostic unit tests for mechanics/ parameterized with MechanicsContext."""

from __future__ import annotations

from aidnd.server.play.engine.session.config import PB
from aidnd.server.play.engine.session.state import Session
from aidnd.server.play.mechanics import MechanicsContext
from aidnd.server.play.mechanics.combat import (
    _guild_gate,
    _guild_promote,
    _guild_status,
    _lairs,
    _mint_badge,
    _pc_badge,
    _pc_combatant,
)
from aidnd.server.play.mechanics.contracts import _board_ads
from aidnd.server.play.mechanics.deals import _scene_witnesses
from aidnd.server.play.mechanics.items import _craft_band, _pc_coins, _pool_draw, _put_item
from aidnd.worldgen.store import WorldStore


def test_items_and_coins_run_session_agnostically(tmp_path):
    st = WorldStore(tmp_path / "iso.db")
    sess = Session(wid=77, seed=77)
    custom_pb = {**PB, "start_coins": 33, "craft_waste": 10}
    ctx = MechanicsContext(sess, st, custom_pb)

    assert _pc_coins(ctx=ctx) == 33
    assert _craft_band(9, pb=custom_pb) == "waste"

    iid = _put_item("iso_blade", "Кинжал", "weapon", tier="fine", holder="pc", ctx=ctx)
    assert st.get_item(iid)["name"] == "Кинжал"

    drawn = _pool_draw("iso_seed", holder="pc", ctx=ctx)
    assert drawn is not None
    assert st.item_pool_count(77) > 0


def test_combat_guild_and_lairs_run_session_agnostically(tmp_path):
    st = WorldStore(tmp_path / "iso_guild.db")
    sess = Session(wid=88, seed=88, pc_hp=15, pc_name="ТестГерой")
    custom_pb = {**PB, "lairs": 3, "pc_max_hp": 25}
    ctx = MechanicsContext(sess, st, custom_pb)

    lairs = _lairs(ctx=ctx)
    assert len(lairs) == 3
    assert sess.lairs is not None

    assert _guild_gate(0.5, ctx=ctx)["error"]
    _mint_badge(0, "pc", ctx=ctx)
    assert _pc_badge(ctx=ctx)[1] == 0
    assert _guild_gate(0.5, ctx=ctx) is None
    assert _guild_gate(5.0, ctx=ctx)["error"]

    st.flag_set(88, "guild_closed|pc", "2")
    msg = _guild_promote(ctx=ctx)
    assert msg and "Бронза" in msg
    assert _guild_status(ctx=ctx)["rank"] == "Бронза"

    pc = _pc_combatant(ctx=ctx)
    assert pc.name == "ТестГерой" and pc.hp == 15 and pc.max_hp == 25


def test_contracts_and_deals_read_explicit_session_and_store(tmp_path):
    st = WorldStore(tmp_path / "iso_ct.db")
    sess = Session(wid=99, seed=99, live={"zonemap": {"pc": "z1", "npc:a": "z1", "npc:b": "z1", "npc:c": "z2"}})
    ctx = MechanicsContext(sess, st, PB)

    st.save_contract(
        99,
        "ct:b1",
        "board",
        {"giver": "npc:a", "giver_name": "А", "kind": "bring", "want": "трава", "reward": 10},
    )
    ads = _board_ads(ctx=ctx)
    assert len(ads) == 1 and ads[0]["want"] == "трава"
    assert _scene_witnesses("npc:a", "openly", session=sess) == ["npc:b"]
    assert _scene_witnesses("npc:a", "stealthily", session=sess) == []
