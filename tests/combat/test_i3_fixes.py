"""Regression tests for I3: flee != permadeath, Dodge persistence, multi-wave auto, negative dmg, fatigue."""

from __future__ import annotations

from aidnd.combat.auto import resolve
from aidnd.combat.engine import Encounter
from aidnd.combat.model import Combatant


def _unit(uid: str, name: str, *, hp: int = 20, ac: int = 12, dmg_bonus: int = 0) -> Combatant:
    return Combatant(id=uid, name=name, side="party", hp=hp, max_hp=hp, ac=ac, to_hit=5,
                     dmg_dice="1d4", dmg_bonus=dmg_bonus, speed=6, range=1, init_mod=0)


def test_flee_returns_fled_not_lost() -> None:
    pc = _unit("pc", "Герой")
    foe = _unit("f1", "Гоблин")
    enc = Encounter([pc], [foe], seed="flee_test", obstacles=set())
    pc.x, pc.y = 0, 0
    err = enc.act_flee(pc)
    assert err is None
    assert enc.status() == "fled"


def test_dodge_persists_across_end_turn_until_next_action() -> None:
    pc = _unit("pc", "Герой")
    foe = _unit("f1", "Гоблин")
    enc = Encounter([pc], [foe], seed="dodge_test", obstacles=set())
    enc.order = ["pc", "f1"]
    enc.ti = 0
    assert enc.act_dodge(pc) is None
    enc.end_turn()
    assert pc.dodging is True  # STILL dodging when foe attacks!
    enc.end_turn()  # foe's turn ends
    # Next PC turn: PC moves/ends without dodging -> dodging clears
    enc.acted = True
    enc.end_turn()
    assert pc.dodging is False


def test_negative_dmg_bonus_never_heals_target() -> None:
    atk = _unit("a", "Слабак", dmg_bonus=-10)
    atk.to_hit = 50
    tgt = _unit("t", "Цель", hp=10, ac=5)
    enc = Encounter([atk], [tgt], seed="neg_dmg", obstacles=set())
    atk.x, atk.y = 1, 1
    tgt.x, tgt.y = 2, 1
    enc.act_attack(atk, "t")
    assert tgt.hp <= 10


def test_auto_resolve_fights_all_pending_waves() -> None:
    hero = _unit("p1", "Воин", hp=80, ac=18, dmg_bonus=6)
    w1 = [_unit("g1", "Волна1", hp=3, ac=5)]
    w2 = [_unit("g2", "Волна2", hp=3, ac=5)]
    w3 = [_unit("g3", "Волна3", hp=3, ac=5)]
    res = resolve([hero], w1, seed="waves_test", obstacles=set(), waves=[w2, w3])
    assert res["status"] == "won"
    assert any("подмога" in line for line in res["log"])


def test_round_increments_even_when_order_zero_is_down() -> None:
    u0 = _unit("u0", "Павший", hp=1)
    u1 = _unit("u1", "Живой", hp=20)
    f1 = _unit("f1", "Враг", hp=20)
    enc = Encounter([u0, u1], [f1], seed="round_test", obstacles=set())
    enc.order = ["u0", "u1", "f1"]
    enc.ti = 0
    u0.hp, u0.alive = 0, False
    assert enc.current().id == "u1"
    enc.end_turn()  # u1 ends -> ti=2 (f1)
    enc.end_turn()  # f1 ends -> ti=3 -> wraps to 0 (round=2), then skips u0
    assert enc.round >= 2
    enc.current()
    enc.end_turn()
    enc.end_turn()
    assert enc.round >= 3
