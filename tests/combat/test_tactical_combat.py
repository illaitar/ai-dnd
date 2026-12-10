"""Unit tests for tactical combat maneuvers, consumables, flanking, and parley."""

from __future__ import annotations

from aidnd.combat.engine import Encounter
from aidnd.combat.model import Combatant, bestiary, from_monster, from_npc, from_pc


def _make_pc(**kw) -> Combatant:
    base = dict(abilities={"str": 16, "dex": 14, "con": 14, "int": 10, "wis": 12, "cha": 16}, hp=20, max_hp=20)
    base.update(kw)
    return from_pc(**base)


def test_monster_sentience_derived_from_srd_data():
    rows = {r["id"]: r for r in bestiary()}
    wolf = from_monster(rows["srd:wolf"], "f0")
    goblin = from_monster(rows["srd:goblin"], "f1")
    bandit = from_monster(rows["srd:bandit"], "f2")
    assert wolf.sentient is False
    assert goblin.sentient is True
    assert bandit.sentient is True


def test_shove_pushes_and_staggers_foe():
    pc = _make_pc()
    foe = Combatant(id="f0", name="Разбойник", side="foes", hp=15, max_hp=15, ac=11, str_mod=-4, dex_mod=-4, sentient=True)
    enc = Encounter([pc], [foe], seed="shove-1", obstacles=set())
    pc.x, pc.y = 4, 4
    foe.x, foe.y = 5, 4
    # Try multiple seeds until shove succeeds deterministically
    ok = False
    for s in range(20):
        enc2 = Encounter([_make_pc()], [Combatant(id="f0", name="Разбойник", side="foes", hp=15, max_hp=15, ac=11, str_mod=-5, dex_mod=-5, sentient=True)], seed=f"shove-{s}", obstacles=set())
        p2, f2 = enc2.units["pc"], enc2.units["f0"]
        p2.x, p2.y = 4, 4
        f2.x, f2.y = 5, 4
        err = enc2.act_shove(p2, "f0")
        assert err is None
        if f2.status.get("staggered"):
            assert (f2.x, f2.y) == (6, 4)
            ok = True
            break
    assert ok
    # Out-of-reach shove rejected
    pc.x, pc.y = 1, 1
    foe.x, foe.y = 6, 6
    assert enc.act_shove(pc, "f0") is not None


def test_feint_grants_advantage_and_heavy_adds_damage():
    feinted = False
    for s in range(25):
        pc = _make_pc(weapon={"name": "меч", "quality": "fine"})
        foe = Combatant(id="f0", name="Гоблин", side="foes", hp=30, max_hp=30, ac=8, wis_mod=-5, sentient=True)
        enc = Encounter([pc], [foe], seed=f"feint-{s}", obstacles=set())
        pc.x, pc.y = 3, 3
        foe.x, foe.y = 4, 3
        assert enc.act_feint(pc, "f0") is None
        if pc.status.get("advantage"):
            feinted = True
            enc.acted = False
            hp_before = foe.hp
            assert enc.act_heavy(pc, "f0") is None
            if foe.hp < hp_before:
                assert any("рубит сплеча" in line for line in enc.log)
            break
    assert feinted


def test_aim_requires_ranged_and_unmoved_and_boosts_shot():
    melee_pc = _make_pc(weapon={"name": "меч", "quality": "plain"})
    foe = Combatant(id="f0", name="Волк", side="foes", hp=20, max_hp=20, ac=10)
    enc_m = Encounter([melee_pc], [foe], seed="aim-m", obstacles=set())
    assert enc_m.act_aim(melee_pc) is not None

    bow_pc = _make_pc(weapon={"name": "лук", "quality": "plain"})
    foe2 = Combatant(id="f0", name="Волк", side="foes", hp=20, max_hp=20, ac=10)
    enc = Encounter([bow_pc], [foe2], seed="aim-r", obstacles=set())
    bow_pc.x, bow_pc.y = 1, 4
    foe2.x, foe2.y = 6, 4
    assert enc.act_aim(bow_pc) is None
    assert bow_pc.status.get("aimed") == 1
    assert enc.moved == bow_pc.speed
    assert enc.acted is False
    assert enc.act_attack(bow_pc, "f0") is None
    assert "aimed" not in bow_pc.status
    assert any("прицел" in line for line in enc.log)


def test_flanking_grants_hit_bonus():
    pc = _make_pc(weapon={"name": "меч", "quality": "plain"})
    ally = from_npc("ally1", "Боец", {"abilities": {"str": 14, "dex": 12, "con": 12}, "traits": {"bravery": 0.7}})
    foe = Combatant(id="f0", name="Гоблин", side="foes", hp=25, max_hp=25, ac=10, sentient=True)
    enc = Encounter([pc, ally], [foe], seed="flank-1", obstacles=set())
    pc.x, pc.y = 4, 4
    foe.x, foe.y = 5, 4
    ally.x, ally.y = 6, 4
    assert enc._flanked(pc, foe) is True
    assert enc.act_attack(pc, "f0") is None
    assert any("фланг +2" in line for line in enc.log)


def test_parley_rejects_beasts_and_succeeds_with_sentient_foes():
    rows = {r["id"]: r for r in bestiary()}
    pc = _make_pc()
    wolf = from_monster(rows["srd:wolf"], "f0")
    enc_beast = Encounter([pc], [wolf], seed="parley-beast", obstacles=set())
    assert enc_beast.view()["sentient_foes"] is False
    err = enc_beast.act_parley(pc)
    assert err is not None
    assert enc_beast.status() == "active"

    succeeded = False
    for s in range(30):
        p2 = _make_pc()
        bandit = from_monster(rows["srd:bandit"], "f0")
        bandit.hp = max(1, bandit.max_hp // 4)
        enc_h = Encounter([p2], [bandit], seed=f"parley-h-{s}", obstacles=set())
        assert enc_h.view()["sentient_foes"] is True
        assert enc_h.act_parley(p2, offer_gold=10) is None
        if enc_h.status() == "parley":
            assert enc_h.parley_outcome["gold"] == 10
            succeeded = True
            break
    assert succeeded
