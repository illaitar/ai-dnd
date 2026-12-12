"""Execute class & situational skills inside tactical Encounter with infinite rank scaling."""

from __future__ import annotations

from aidnd.combat.engine import Encounter, roll_dice
from aidnd.combat.model import Combatant
from aidnd.server.play.engine.core import _mana, _mana_restore, _mana_spend, _pc_hp, _store, _wid
from aidnd.server.play.mechanics.context import MechanicsContext

from .scaling import rank_bonus, rank_mult, rank_pct
from .state import (
    bump_counter,
    grant_skill_insight,
    grant_xp,
    has_skill,
    learned_effects,
    load_prog,
    record_skill_use,
    skill_def_or_custom,
    skill_rank,
    unlock_achievement,
)


def apply_combat_start_rules(enc: Encounter, *, ctx: MechanicsContext | None = None) -> None:
    """Apply learned rule-bending skills when an Encounter initializes."""
    prog = load_prog(ctx=ctx)
    pc = enc.units.get("pc")
    if not pc:
        return
    enc._used_skills = {}
    enc._skill_triggers = []
    rules: dict = {}
    for sid, r, _eff in learned_effects(prog, "riposte"):
        rules["war_riposte"] = {"mult": rank_mult(r), "sid": sid}
    for sid, r, _eff in learned_effects(prog, "shove_slam"):
        rules["war_wall_slam"] = {"mult": rank_mult(r), "sid": sid}
    for sid, r, _eff in learned_effects(prog, "feint_damage"):
        rules["war_feint_cut"] = {"mult": rank_mult(r), "sid": sid}
    for sid, r, _eff in learned_effects(prog, "flank_damage"):
        rules["war_flank_order"] = {"mult": rank_mult(r), "sid": sid}
    if learned_effects(prog, "heavy_no_penalty"):
        rules["war_juggernaut"] = True
    if learned_effects(prog, "duel_mastery"):
        rules["war_duel_master"] = True
    if learned_effects(prog, "stagger_crit"):
        rules["rog_coup_de_grace"] = True
    if learned_effects(prog, "easy_flee"):
        rules["rog_slip_away"] = True
    if learned_effects(prog, "dodge_counter"):
        rules["rog_counter_dodge"] = True
    if learned_effects(prog, "first_hit_miss"):
        rules["rog_untouchable_ready"] = True
    if learned_effects(prog, "mobile_aim"):
        rules["rng_running_aim"] = True
    if learned_effects(prog, "aim_crit"):
        rules["rng_headshot"] = True
    if learned_effects(prog, "point_blank_master"):
        rules["rng_deadeye"] = True
    for sid, r, _eff in learned_effects(prog, "monster_slayer"):
        rules["rng_beast_lore"] = {"hit": 2 + rank_bonus(r, 3), "dmg": round(2 * rank_mult(r)), "sid": sid}
    for sid, r, eff in learned_effects(prog, "elem_boost"):
        rules["mag_elemental_surge"] = {"bonus": round(int(eff.get("bonus", 2)) * rank_mult(r)), "sid": sid}
    if learned_effects(prog, "parley_master"):
        rules["dip_voice_of_peace"] = True
    if learned_effects(prog, "bribe_double"):
        rules["dip_ransom_art"] = True
    for sid, r, eff in learned_effects(prog, "bloodied_fury"):
        rules["adv_grit_teeth"] = {"dmg": round(int(eff.get("dmg_bonus", 3)) * rank_mult(r)), "sid": sid}
    if learned_effects(prog, "ignore_stagger"):
        rules["adv_unbroken"] = True
    for sid, r, _eff in learned_effects(prog, "crit_boon"):
        rules["adv_gamblers_crit"] = {"mult": rank_mult(r), "sid": sid}
    if learned_effects(prog, "negate_crit"):
        rules["adv_lucky_dodge_ready"] = True
    if learned_effects(prog, "reroll_nat1"):
        rules["adv_chosen_by_fate"] = True
    enc._pc_rules = rules
    enc._pc_flags = {
        "used_potion": False,
        "feint_used": False,
        "tactics_used": 0,
        "flank_hits": 0,
        "crits": 0,
        "second_wind_done": False,
        "cheat_death_done": False,
        "first_hit_miss": has_skill(prog, "rog_untouchable"),
        "solo": not any(u.side == "party" and u.id != "pc" for u in enc.units.values()),
        "foe_count": sum(1 for u in enc.units.values() if u.side == "foes"),
    }
    if has_skill(prog, "adv_fast_march"):
        r = skill_rank(prog, "adv_fast_march")
        pc.speed += 2 + rank_bonus(r, 4)
    if has_skill(prog, "rog_slip_away"):
        pc.speed += 1
    if has_skill(prog, "rng_deadeye") and pc.range > 1:
        pc.range += 3 + rank_bonus(skill_rank(prog, "rng_deadeye"), 3)
    if has_skill(prog, "rng_stalk_ambush"):
        pc.status["advantage"] = max(pc.status.get("advantage", 0), 1)
    if has_skill(prog, "rog_phantom_stride"):
        pc.init_mod += 4
        pc.speed += 2
    if has_skill(prog, "adv_dungeon_eye"):
        pc.init_mod += 2
    if has_skill(prog, "war_brotherhood"):
        r = skill_rank(prog, "war_brotherhood")
        hp_b = round(4 * rank_mult(r))
        hit_b = 1 + rank_bonus(r, 3)
        for u in enc.units.values():
            if u.side == "party" and u.id != "pc":
                u.max_hp += hp_b
                u.hp += hp_b
                u.to_hit += hit_b
    if has_skill(prog, "dip_leader_aura"):
        for u in enc.units.values():
            if u.side == "party" and u.id != "pc":
                u.bravery = max(u.bravery, 0.75)


def execute_combat_skill(
    enc: Encounter,
    sid: str,
    target_id: str | None = None,
    *,
    ctx: MechanicsContext | None = None,
) -> tuple[str | None, list[str]]:
    """Run an active class or situational skill for `pc`; returns (error, progression_notes)."""
    prog = load_prog(ctx=ctx)
    cur = enc.current()
    if not cur or cur.id != "pc":
        return "сейчас не твой ход", []
    if enc.acted:
        return "действие уже потрачено", []
    meta = skill_def_or_custom(prog, sid)
    if not meta or meta.get("kind") != "active":
        return "это умение нельзя применить в бою", []
    r = skill_rank(prog, sid)
    if r <= 0:
        return "ты не владеешь этим умением", []

    used_map = getattr(enc, "_used_skills", None)
    if used_map is None:
        used_map = enc._used_skills = {}
    per_cb = int(meta.get("per_combat", 0))
    if per_cb > 0 and used_map.get(sid, 0) >= per_cb:
        return f"«{meta['name']}» уже применено в этом бою", []

    cost_mana = int(meta.get("cost_mana", 0))
    if cost_mana > 0 and _mana() < cost_mana:
        return f"не хватает маны (нужно {cost_mana}, есть {round(_mana(), 1)})", []

    eff = meta.get("effect") or {}
    op = eff.get("op", "")
    mult = rank_mult(r)
    rb = rank_bonus(r, 3)
    pct = rank_pct(r)
    scale_tag = f" [р.{r}{f' +{pct}%' if pct else ''}]"
    foes = [u for u in enc.units.values() if u.side == "foes" and not u.down()]
    allies = [u for u in enc.units.values() if u.side == "party" and not u.down()]

    def _need_foe(max_dist: int | None = None) -> tuple[Combatant | None, str | None]:
        t = enc.units.get(target_id or "")
        if not t or t.down() or t.side == cur.side:
            return None, "выбери живого врага для этого умения"
        lim = max_dist if max_dist is not None else cur.range
        if enc.dist(cur, t) > lim:
            return None, f"цель слишком далеко (нужно ≤ {lim} кл.)"
        return t, None

    def _deal_dmg(t: Combatant, dmg: int, label: str, *, elem: str = "") -> bool:
        dmg = max(1, int(dmg))
        if elem and elem in t.immune:
            dmg = 0
        elif elem and elem in t.resist:
            dmg //= 2
        t.hp -= dmg
        if t.hp <= 0:
            t.alive = False
            enc._log(f"{cur.name} применяет «{meta['name']}»{scale_tag}: {t.name} получает {dmg} урона ({label}) и падает!")
            return True
        enc._log(f"{cur.name} применяет «{meta['name']}»{scale_tag}: {t.name} получает {dmg} урона ({label}) [{t.hp}/{t.max_hp}].")
        return False

    refund_action = False
    killed_any = False

    if op in ("stagger_strike", "dirty_trick", "cripple_strike"):
        t, err = _need_foe(cur.reach)
        if err:
            return err, []
        dmg = round((roll_dice(eff.get("dice", "1d6"), enc.rng) + max(cur.str_mod, cur.dex_mod) + rb) * mult)
        t.status["staggered"] = max(t.status.get("staggered", 0), int(eff.get("stagger", 2)))
        if op == "cripple_strike":
            t.speed = max(2, t.speed // 2)
        killed_any = _deal_dmg(t, dmg, "ошеломление")

    elif op == "sneak_attack":
        t, err = _need_foe()
        if err:
            return err, []
        if not (t.status.get("staggered") or enc._flanked(cur, t) or cur.status.get("advantage")):
            return "нужно преимущество, фланг или ошеломлённый враг", []
        base = roll_dice(cur.dmg_dice, enc.rng) + roll_dice(eff.get("dice", "2d6"), enc.rng) + cur.dmg_bonus + rb
        killed_any = _deal_dmg(t, round(base * mult), "скрытый удар")

    elif op == "double_strike":
        t, err = _need_foe(cur.reach)
        if err:
            return err, []
        enc.act_attack(cur, t.id, hit_bonus=rb, dmg_bonus=rb, verb="обрушивает танец клинков")
        if not t.down():
            enc.acted = False
            enc.act_attack(cur, t.id, hit_bonus=rb, dmg_bonus=rb, verb="добавляет второй росчерк")
        if eff.get("dodge_after"):
            cur.dodging = True
            enc._dodged_this_turn = True
        killed_any = not t.alive

    elif op == "cleave_aoe":
        near = [f for f in foes if enc.dist(cur, f) <= cur.reach]
        if not near:
            return "рядом нет врагов для вихря", []
        for f in near:
            base = (roll_dice(cur.dmg_dice, enc.rng) + cur.dmg_bonus + rb) * float(eff.get("dmg_mult", 0.9))
            if _deal_dmg(f, round(base * mult), "вихрь"):
                killed_any = True

    elif op == "sunder_ac":
        t, err = _need_foe(cur.reach)
        if err:
            return err, []
        drop = int(eff.get("ac_drop", 2)) + rank_bonus(r, 3)
        t.ac = max(6, t.ac - drop)
        dmg = round((roll_dice(cur.dmg_dice, enc.rng) + cur.dmg_bonus) * mult)
        killed_any = _deal_dmg(t, dmg, f"броня −{drop} AC")

    elif op == "execute":
        t, err = _need_foe(cur.reach)
        if err:
            return err, []
        if t.hp / max(1, t.max_hp) > float(eff.get("hp_thresh", 0.45)) and not t.status.get("staggered"):
            return "цель ещё слишком крепка для казни (<45% HP или ошеломлена)", []
        base = roll_dice(cur.dmg_dice, enc.rng) * 2 + cur.dmg_bonus + 4 + rb * 2
        killed_any = _deal_dmg(t, round(base * mult), "казнь")
        if killed_any and eff.get("refund_on_kill"):
            refund_action = True
            enc._log(f"Казнь свершилась — {cur.name} сохраняет действие!")

    elif op == "quake_stagger":
        rad = int(eff.get("radius", 2))
        near = [f for f in foes if enc.dist(cur, f) <= rad]
        if not near:
            return f"в радиусе {rad} клеток нет врагов", []
        for f in near:
            f.status["staggered"] = 2
            dx = 0 if f.x == cur.x else (1 if f.x > cur.x else -1)
            dy = 0 if f.y == cur.y else (1 if f.y > cur.y else -1)
            nx, ny = f.x + dx, f.y + dy
            if (dx or dy) and 0 <= nx < enc.w and 0 <= ny < enc.h and (nx, ny) not in enc.obstacles and not enc._occupied(nx, ny, ignore=f.id):
                f.x, f.y = nx, ny
            if _deal_dmg(f, round((roll_dice("1d4", enc.rng) + cur.str_mod + rb) * mult), "топот"):
                killed_any = True

    elif op == "shield_wall":
        ac_b = int(eff.get("ac_bonus", 2)) + rank_bonus(r, 3)
        cur.dodging = True
        enc._dodged_this_turn = True
        cur.ac += ac_b
        for a in allies:
            if a.id != cur.id and enc.dist(cur, a) <= 2:
                a.ac += ac_b
        enc._log(f"{cur.name} встаёт в «{meta['name']}»{scale_tag}: защита и +{ac_b} AC отряду рядом.")

    elif op in ("party_rally", "bard_rally", "mythic_aura"):
        heal = round(int(eff.get("heal", 0)) * mult) if eff.get("heal") else 0
        for a in allies:
            a.status.pop("afraid", None)
            a.status.pop("staggered", None)
            if eff.get("grant_adv") or op in ("bard_rally", "mythic_aura"):
                a.status["advantage"] = max(a.status.get("advantage", 0), 2)
            if heal > 0:
                a.hp = min(a.max_hp, a.hp + heal)
            if eff.get("ac_bonus"):
                a.ac += int(eff["ac_bonus"])
        enc._log(f"{cur.name} поднимает дух («{meta['name']}»{scale_tag}): отряд воодушевлён" + (f" (+{heal} HP)." if heal else "."))

    elif op == "party_heal":
        heal = round(int(eff.get("heal", 5)) * mult)
        for a in allies:
            a.hp = min(a.max_hp, a.hp + heal)
            a.status.pop("staggered", None)
            a.status.pop("afraid", None)
        _pc_hp(set_to=cur.hp)
        enc._log(f"{cur.name} применяет «{meta['name']}»{scale_tag}: весь отряд восстанавливает +{heal} HP.")

    elif op == "coat_weapon":
        amt = round(int(eff.get("amount", 3)) * mult)
        cur.on_hit.append({"type": eff.get("elem", "fire"), "ru": eff.get("ru", "стихия"), "amount": amt})
        enc._log(f"{cur.name} усиливает оружие («{meta['name']}»{scale_tag}): +{amt} {eff.get('ru', 'стихии')} к ударам.")

    elif op in ("shadowstep", "storm_blink"):
        t, err = _need_foe(int(eff.get("range", 6)))
        if err:
            return err, []
        placed = False
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, 1)):
            nx, ny = t.x + dx, t.y + dy
            if 0 <= nx < enc.w and 0 <= ny < enc.h and (nx, ny) not in enc.obstacles and not enc._occupied(nx, ny, ignore=cur.id):
                cur.x, cur.y = nx, ny
                placed = True
                break
        if not placed:
            return "за спиной цели нет свободной клетки", []
        cur.status["advantage"] = 2
        if op == "storm_blink":
            for f in foes:
                if enc.dist(cur, f) <= 1:
                    f.status["staggered"] = 1
        enc._log(f"{cur.name} переносится к {t.name} («{meta['name']}»{scale_tag}) и берёт преимущество!")

    elif op == "smoke_bomb":
        cur.dodging = True
        enc._dodged_this_turn = True
        for f in foes:
            if enc.dist(cur, f) <= int(eff.get("radius", 1)) + rank_bonus(r, 4):
                f.status["staggered"] = 2
        enc._log(f"{cur.name} бросает «{meta['name']}»{scale_tag}: дым скрывает тебя и ошеломляет врагов рядом.")

    elif op == "tumble_free":
        cur.status.pop("staggered", None)
        cur.status.pop("bound", None)
        enc.moved = max(0, enc.moved - cur.speed // 2)
        cur.dodging = True
        enc._dodged_this_turn = True
        enc._log(f"{cur.name} уходит перекатом («{meta['name']}»{scale_tag}), сбрасывая путы и ошеломление.")

    elif op == "combat_steal":
        t, err = _need_foe(cur.reach)
        if err:
            return err, []
        if not t.sentient:
            return "у зверя нет кошеля", []
        gold = round((int(eff.get("gold_base", 4)) + max(0, cur.dex_mod)) * mult)
        _store().purse_add(_wid(), "pc", gold)
        t.status["staggered"] = 1
        enc._log(f"{cur.name} срезает кошель у {t.name} («{meta['name']}»{scale_tag}): +{gold} зм, враг растерян!")

    elif op in ("pin_shot", "piercing_shot"):
        t, err = _need_foe(max(cur.range, 6))
        if err:
            return err, []
        base = roll_dice(cur.dmg_dice, enc.rng) + cur.dmg_bonus + int(eff.get("dmg_bonus", 1)) + rb
        if eff.get("bound"):
            t.status["bound"] = int(eff["bound"])
        killed_any = _deal_dmg(t, round(base * mult), "пригвождён" if eff.get("bound") else "бронебойный")

    elif op == "ranged_volley":
        in_rng = sorted((f for f in foes if enc.dist(cur, f) <= max(cur.range, 6)), key=lambda u: enc.dist(cur, u))
        if not in_rng:
            return "в пределах выстрела нет врагов", []
        for f in in_rng[: int(eff.get("max_targets", 3))]:
            base = roll_dice(cur.dmg_dice, enc.rng) + cur.dmg_bonus + rb
            if _deal_dmg(f, round(base * mult), "град стрел"):
                killed_any = True

    elif op == "mark_prey":
        t, err = _need_foe(12)
        if err:
            return err, []
        t.status["staggered"] = 2
        t.ac = max(6, t.ac - (1 + rank_bonus(r, 3)))
        enc._log(f"{cur.name} ставит «{meta['name']}»{scale_tag} на {t.name} — цель открыта для ударов!")

    elif op == "snare_foe":
        t, err = _need_foe(int(eff.get("range", 4)) + rank_bonus(r, 4))
        if err:
            return err, []
        t.status["bound"] = int(eff.get("bound", 1)) + rank_bonus(r, 5)
        enc._log(f"{cur.name} накидывает «{meta['name']}»{scale_tag}: {t.name} связан!")

    elif op in ("field_heal", "will_surge"):
        heal = round(int(eff.get("heal", 5)) * mult)
        cur.hp = min(cur.max_hp, cur.hp + heal)
        _pc_hp(set_to=cur.hp)
        if op == "will_surge":
            cur.status.clear()
            cur.dodging = True
            enc._dodged_this_turn = True
        enc._log(f"{cur.name} применяет «{meta['name']}»{scale_tag}: +{heal} HP [{cur.hp}/{cur.max_hp}].")

    elif op in ("arcane_bolt", "frost_bind"):
        t, err = _need_foe(int(eff.get("range", 8)))
        if err:
            return err, []
        base = roll_dice(eff.get("dice", "1d8"), enc.rng) + max(0, cur.wis_mod) + rb + 2
        if eff.get("bound"):
            t.status["bound"] = int(eff["bound"])
        killed_any = _deal_dmg(t, round(base * mult), "холод" if op == "frost_bind" else "руна", elem="cold" if op == "frost_bind" else "")

    elif op in ("chain_lightning", "arcane_nova", "cataclysm_aoe"):
        if op == "arcane_nova":
            tgts = [f for f in foes if enc.dist(cur, f) <= int(eff.get("radius", 4))]
        elif op == "chain_lightning":
            tgts = sorted(foes, key=lambda u: enc.dist(cur, u))[: int(eff.get("targets", 3))]
        else:
            tgts = list(foes)
        if not tgts:
            return "нет целей в зоне действия", []
        for f in tgts:
            base = roll_dice(eff.get("dice", "1d8"), enc.rng) + rb + 2
            if op == "arcane_nova":
                f.status["staggered"] = 1
            if _deal_dmg(f, round(base * mult), "стихия", elem="lightning" if op == "chain_lightning" else "fire"):
                killed_any = True

    elif op == "spark_ward":
        ac_b = int(eff.get("ac_bonus", 3)) + rank_bonus(r, 3)
        cur.ac += ac_b
        cur.dodging = True
        enc._dodged_this_turn = True
        enc._log(f"{cur.name} поднимает «{meta['name']}»{scale_tag}: +{ac_b} AC и защита.")

    elif op == "restore_mana":
        gain = round(int(eff.get("mana", 8)) * mult, 1)
        _mana_restore(gain)
        enc._log(f"{cur.name} выжимает «{meta['name']}»{scale_tag}: +{gain} маны.")

    elif op == "silver_parley":
        if not any(f.sentient for f in foes):
            return "с ними не договориться — звери не понимают речей", []
        dc_cut = int(eff.get("dc_cut", 3)) + rank_bonus(r, 2)
        orig_cha = cur.cha_mod
        cur.cha_mod += dc_cut
        err = enc.act_parley(cur, offer_gold=0)
        cur.cha_mod = orig_cha
        if err:
            return err, []

    elif op in ("vicious_mockery", "sow_fear"):
        t, err = _need_foe(8)
        if err:
            return err, []
        if not t.sentient:
            return "слова не берут неразумную тварь", []
        atk = enc.rng.randint(1, 20) + cur.cha_mod + rb
        dfn = enc.rng.randint(1, 20) + t.wis_mod
        if atk < dfn:
            enc._log(f"{cur.name} применяет «{meta['name']}», но {t.name} отмахнулся ({atk} против {dfn}).")
        else:
            if op == "sow_fear":
                t.status["afraid"] = int(eff.get("afraid", 2))
                enc._log(f"{cur.name} шепчет «{meta['name']}»{scale_tag} ({atk} против {dfn}): {t.name} охвачен ужасом!")
            else:
                t.status["staggered"] = 2
                dmg = round((roll_dice(eff.get("dice", "1d6"), enc.rng) + max(0, cur.cha_mod) + rb) * mult)
                killed_any = _deal_dmg(t, dmg, "насмешка")

    elif op in ("calm_foes", "gold_distract"):
        s_foes = [f for f in foes if f.sentient]
        if not s_foes:
            return "нет разумных врагов", []
        if op == "gold_distract":
            g = int(eff.get("gold", 5))
            if _store().purse_get(_wid(), "pc") < g:
                return f"в кошеле нет {g} зм", []
            _store().purse_add(_wid(), "pc", -g)
        for f in s_foes:
            f.status["staggered"] = 2
        enc._log(f"{cur.name} применяет «{meta['name']}»{scale_tag}: разумные враги растеряны и ошеломлены.")

    elif op == "fate_adv":
        cur.status.pop("staggered", None)
        cur.status.pop("afraid", None)
        cur.status["advantage"] = 2
        enc._log(f"{cur.name} тянет «{meta['name']}»{scale_tag}: преимущество на следующий удар!")

    else:
        return f"неизвестный приём «{op}»", []

    if cost_mana > 0:
        _mana_spend(cost_mana)
    used_map[sid] = used_map.get(sid, 0) + 1
    if not refund_action:
        enc.acted = True

    notes = record_skill_use(sid, xp_gain=16 if killed_any else 12, ctx=ctx)
    if killed_any:
        if has_skill(prog, "mag_mana_siphon"):
            _mana_restore(round(5 * rank_mult(skill_rank(prog, "mag_mana_siphon")), 1))
            notes.extend(record_skill_use("mag_mana_siphon", 10, ctx=ctx))
        if has_skill(prog, "rog_silent_reaper"):
            cur.dodging = True
            cur.status["advantage"] = 2
            notes.extend(record_skill_use("rog_silent_reaper", 10, ctx=ctx))
        if has_skill(prog, "rng_apex_predator"):
            cur.hp = min(cur.max_hp, cur.hp + round(3 * rank_mult(skill_rank(prog, "rng_apex_predator"))))
            cur.status["advantage"] = 2
            notes.extend(record_skill_use("rng_apex_predator", 10, ctx=ctx))
    return None, notes


def flush_combat_skill_xp(enc: Encounter, *, ctx: MechanicsContext | None = None) -> list[str]:
    """Drain reactive/rule skill trigger events accumulated during a turn and award infinite mastery XP."""
    trigs = getattr(enc, "_skill_triggers", None)
    if not trigs:
        return []
    pending = list(trigs)
    trigs.clear()
    notes: list[str] = []
    for sid, xp in pending:
        notes.extend(record_skill_use(sid, xp_gain=xp, ctx=ctx))
    return notes


def check_pc_survival_triggers(enc: Encounter, *, ctx: MechanicsContext | None = None) -> list[str]:
    """Run passive PC survival triggers after enemy turns (Second Wind / Cheat Death)."""
    prog = load_prog(ctx=ctx)
    pc = enc.units.get("pc")
    flags = getattr(enc, "_pc_flags", None)
    if not pc or flags is None:
        return []
    notes: list[str] = []
    if not pc.alive and not flags.get("cheat_death_done") and has_skill(prog, "adv_diehard"):
        flags["cheat_death_done"] = True
        pc.alive = True
        pc.hp = 1
        enc._log("«Не сегодня»! Смертельный удар отброшен — ты остаёшься на ногах с 1 HP!")
        notes.extend(record_skill_use("adv_diehard", 20, ctx=ctx))
        notes.extend(grant_skill_insight("adv_diehard", "Пережил смертельный удар и остался стоять.", full_rank=True, ctx=ctx))
    if pc.alive and not flags.get("second_wind_done") and pc.hp / max(1, pc.max_hp) <= 0.35:
        for sid, r, eff in learned_effects(prog, "second_wind"):
            flags["second_wind_done"] = True
            heal = round(int(eff.get("heal", 6)) * rank_mult(r))
            pc.hp = min(pc.max_hp, pc.hp + heal)
            if eff.get("grant_adv"):
                pc.status["advantage"] = 2
            enc._log(f"Второе дыхание! Ты сжимаешь зубы и восстанавливаешь +{heal} HP [{pc.hp}/{pc.max_hp}].")
            notes.extend(record_skill_use(sid, 15, ctx=ctx))
            break
    return notes


def on_combat_end_progression(
    enc: Encounter,
    status: str,
    *,
    is_lair: bool = False,
    is_incident: bool = False,
    had_companion_death: bool = False,
    ctx: MechanicsContext | None = None,
) -> list[str]:
    """Award combat XP, check tactical/survival/peaceful achievements, and trigger insights."""
    narr: list[str] = []
    flags = getattr(enc, "_pc_flags", {}) or {}
    pc = enc.units.get("pc")
    foes_cr = sum(max(0.25, u.cr) for u in enc.units.values() if u.side == "foes")

    if status in ("won", "parley"):
        base_xp = max(25, round(30 * foes_cr))
        if status == "parley":
            base_xp = round(base_xp * 1.15)
        narr.extend(grant_xp(base_xp, "победа в схватке" if status == "won" else "мирные переговоры", ctx=ctx))

    if status == "won":
        kills = sum(1 for u in enc.units.values() if u.side == "foes" and not u.alive)
        tot_kills = bump_counter("kills", max(1, kills), ctx=ctx)
        narr.extend(unlock_achievement("ach_first_blood", ctx=ctx))
        if tot_kills >= 5:
            narr.extend(unlock_achievement("ach_executioner", ctx=ctx))
        if pc and pc.hp <= 3:
            narr.extend(unlock_achievement("ach_on_a_thread", ctx=ctx))
        if flags.get("solo") and flags.get("foe_count", 0) >= 2:
            narr.extend(unlock_achievement("ach_solo_pack", ctx=ctx))
        if flags.get("used_potion"):
            narr.extend(unlock_achievement("ach_potion_clutch", ctx=ctx))
        if is_lair:
            narr.extend(unlock_achievement("ach_lair_breaker", ctx=ctx))
        if not flags.get("solo") and not had_companion_death:
            narr.extend(unlock_achievement("ach_brother_arms", ctx=ctx))

    elif status == "parley":
        bump_counter("parleys", 1, ctx=ctx)
        narr.extend(unlock_achievement("ach_peacemaker", ctx=ctx))
        if (enc.parley_outcome or {}).get("gold", 0) > 0:
            narr.extend(unlock_achievement("ach_bribe_talk", ctx=ctx))
        if is_lair or is_incident:
            narr.extend(unlock_achievement("ach_bloodless_lair", ctx=ctx))

    if had_companion_death:
        narr.extend(unlock_achievement("ach_fallen_vow", ctx=ctx))

    return narr
