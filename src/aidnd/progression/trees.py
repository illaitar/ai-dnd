"""Six huge branching class constellations (6 × 34 = 204 unique, non-percent skills).

Topology per class (radial constellation on 1200×1060 canvas, center 600, 530):
- 1 Origin keystone in the center (tier 1)
- 3 major specialization arms at -90°, +30°, +150° (9 nodes each):
  - trunk (tier 2)
  - 1st fork: Left sub-branch & Right sub-branch (tier 3)
  - 2nd fork + converging center: Left-outer, Center-convergence, Right-outer (tier 4)
  - Exclusive choice fork ("A OR B", mutually exclusive `exclusive_group`, tier 5)
  - Branch Legendary Keystone (tier 6)
- 3 Hybrid cross-branch junctions at -30°, +90°, -150° (tier 4, reachable from either neighbor branch)
- 3 Hybrid Apex Keystones radiating outward from each hybrid junction (tier 6)

Total: 34 nodes/class × 6 classes = 204 unique skills, 18 exclusive choice forks,
18 cross-branch hybrid paths, zero flat "+5%" filler nodes.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .icons import pick_icon


@dataclass(frozen=True)
class ClassDef:
    id: str
    name: str
    epithet: str
    color: str
    icon: str
    branches: tuple[str, str, str]
    desc: str


@dataclass(frozen=True)
class SkillDef:
    id: str
    cls: str
    branch: int  # 0 | 1 | 2 | -1 (origin/hybrid)
    tier: int  # 1..6
    name: str
    kind: str  # active | trigger | rule
    desc: str
    icon: str
    x: float
    y: float
    node_shape: str = "circle"  # origin | circle | hybrid | fork | keystone
    requires: tuple[str, ...] = ()
    exclusive_group: str | None = None
    cost_mana: int = 0
    per_combat: int = 0
    target: str = "none"  # none | foe | self | aoe
    effect: dict = field(default_factory=dict)


CLASSES: tuple[ClassDef, ...] = (
    ClassDef(
        "warrior", "Воин", "Сталь", "#c9624c", "crossed-swords",
        ("Дуэлянт", "Сокрушитель", "Командир"),
        "Школа клинка, тарана и строя: развилки от лёгкого фехтования до несокрушимого колосса и ауры отряда.",
    ),
    ClassDef(
        "rogue", "Плут", "Тень", "#8c6bc4", "hooded-assassin",
        ("Убийца", "Ловкач", "Взломщик"),
        "Тень, яды, акробатика, капканы и карманный промысел — от призрака-убийцы до короля теней.",
    ),
    ClassDef(
        "ranger", "Следопыт", "Тропа", "#4f9d69", "bow-arrow",
        ("Снайпер", "Охотник", "Выживальщик"),
        "Дальний выстрел, силки, травы и чутье на засады — от орлиного стрелка до дикого следопыта.",
    ),
    ClassDef(
        "mage", "Маг", "Круг", "#4a89c7", "spell-book",
        ("Архимаг", "Стихийник", "Рунолог"),
        "Боевые руны, огонь и лёд, кровь вместо воска и живые зачарования.",
    ),
    ClassDef(
        "diplomat", "Дипломат", "Слово", "#d4a23f", "crown-coin",
        ("Переговорщик", "Купец", "Вдохновитель"),
        "Перемирие посреди схватки, интриги, острый торг и железная мораль дружины.",
    ),
    ClassDef(
        "adventurer", "Авантюрист", "Воля", "#c47d43", "compass",
        ("Стойкость", "Удача", "Первопроходец"),
        "Второе дыхание, шулерские перебросы, мультикласс и живучесть на краю гибели.",
    ),
)

CLASS_BY_ID: dict[str, ClassDef] = {c.id: c for c in CLASSES}

# Elliptical radial layout coordinates (landscape canvas 1260x960, center 630, 500)
_CX, _CY = 630.0, 500.0
_RX, _RY = 1.24, 0.90
_ARM_DEG = (-90.0, 30.0, 150.0)
_HYB_DEG = (-30.0, 90.0, -150.0)


def _pt(radius: float, deg: float) -> tuple[float, float]:
    rad = math.radians(deg)
    return round(_CX + radius * _RX * math.cos(rad), 1), round(_CY + radius * _RY * math.sin(rad), 1)


def _slot_layout() -> dict[str, tuple[float, float, int, int, str, tuple[str, ...], str | None]]:
    """Map logical slot names inside a class constellation to geometry, tier, shape, prereqs, and fork group."""
    m: dict[str, tuple[float, float, int, int, str, tuple[str, ...], str | None]] = {}
    m["origin"] = (_CX, _CY, -1, 1, "origin", (), None)

    for b, deg in enumerate(_ARM_DEG):
        m[f"b{b}_trunk"] = (*_pt(116, deg), b, 2, "circle", ("origin",), None)
        m[f"b{b}_subL1"] = (*_pt(212, deg - 22), b, 3, "circle", (f"b{b}_trunk",), None)
        m[f"b{b}_subR1"] = (*_pt(212, deg + 22), b, 3, "circle", (f"b{b}_trunk",), None)
        m[f"b{b}_subL2"] = (*_pt(314, deg - 33), b, 4, "circle", (f"b{b}_subL1",), None)
        m[f"b{b}_core4"] = (*_pt(296, deg), b, 4, "circle", (f"b{b}_subL1", f"b{b}_subR1"), None)
        m[f"b{b}_subR2"] = (*_pt(314, deg + 33), b, 4, "circle", (f"b{b}_subR1",), None)
        m[f"b{b}_forkL"] = (*_pt(390, deg - 18), b, 5, "fork", (f"b{b}_subL2", f"b{b}_core4"), f"b{b}_fork")
        m[f"b{b}_forkR"] = (*_pt(390, deg + 18), b, 5, "fork", (f"b{b}_subR2", f"b{b}_core4"), f"b{b}_fork")
        m[f"b{b}_apex"] = (*_pt(454, deg), b, 6, "keystone", (f"b{b}_forkL", f"b{b}_forkR"), None)

    # 3 cross-branch hybrid junctions + 3 hybrid outer keystones
    hyb_links = ((0, 1), (1, 2), (2, 0))
    for i, (ba, bb) in enumerate(hyb_links):
        hdeg = _HYB_DEG[i]
        m[f"hyb_{i}"] = (*_pt(286, hdeg), -1, 4, "hybrid", (f"b{ba}_subR1", f"b{bb}_subL1"), None)
        m[f"hyb_{i}_apex"] = (*_pt(418, hdeg), -1, 6, "keystone", (f"hyb_{i}",), None)

    return m


SLOT_LAYOUT = _slot_layout()

# Per-class slot table:
# cls_id -> {slot: (skill_id, name, kind, target, per_cb, mana, icon_kws, cat, desc, effect)}
_CLASS_SLOTS: dict[str, dict[str, tuple]] = {
    # ═════════════════════════════════ WARRIOR (34) ═════════════════════════════════
    "warrior": {
        "origin": ("war_origin", "Стойка стали", "active", "self", 1, 0, ("crossed-swords", "helmet"), "combat",
                   "Исток Воина: переводишь дыхание и встаёшь в боевую стойку — +2 AC до след. хода и преимущество на следующий удар.",
                   {"op": "fate_adv"}),
        # Arm 0: Дуэлянт
        "b0_trunk": ("war_riposte", "Рипост", "trigger", "none", 0, 0, ("parry", "rapier"), "combat",
                     "Когда враг вплотную промахивается по тебе, ты мгновенно отвечаешь встречным уколом (растёт с рангом).",
                     {"op": "riposte", "dice": "1d4"}),
        "b0_subL1": ("war_feint_cut", "Обманный росчерк", "rule", "none", 0, 0, ("sword-clash", "sabre"), "combat",
                     "Удачный «Финт» сразу наносит режущий урон и продлевает ошеломление цели на 2 хода (скейл от ранга).",
                     {"op": "feint_damage", "dice": "1d4"}),
        "b0_subR1": ("war_disarm_strike", "Выбивающий удар", "active", "foe", 1, 0, ("drop-weapon", "broken-sword"), "combat",
                     "Точный удар по рукам врага: урон и ошеломление на 2 хода (сила растёт с рангом).",
                     {"op": "stagger_strike", "dice": "1d6", "stagger": 2}),
        "b0_subL2": ("war_blood_tempo", "Ритм схватки", "active", "foe", 1, 0, ("bloody-sword", "fencing"), "combat",
                     "Быстрый колющий выпад, открывающий брешь: высокий урон по ошеломлённому или фланкированному врагу.",
                     {"op": "sneak_attack", "dice": "2d6"}),
        "b0_core4": ("war_blade_dance", "Танец клинков", "active", "foe", 1, 0, ("crossed-sabres", "spinning-sword"), "combat",
                     "Молниеносная серия из двух ударов по одной цели с последующим уходом в защиту (dodge).",
                     {"op": "double_strike", "dodge_after": True}),
        "b0_subR2": ("war_footwork", "Шаг фехтовальщика", "active", "self", 1, 0, ("boots", "leap"), "combat",
                     "Сбрасывает путы и ошеломление, восстанавливает половину шага и даёт защиту (dodge).",
                     {"op": "tumble_free", "ac_bonus": 2}),
        "b0_forkL": ("war_duel_edge", "Путь молнии", "active", "foe", 1, 0, ("stiletto", "lightning"), "combat",
                     "РАЗВИЛКА ИЛИ: мгновенный бросок за спину цели в пределах 6 клеток с преимуществом на удар.",
                     {"op": "shadowstep", "range": 6}),
        "b0_forkR": ("war_iron_parry", "Путь железного щита", "active", "self", 1, 0, ("buckler", "shield-reflect"), "defense",
                     "РАЗВИЛКА ИЛИ: накрываешься стальной защитой (+3 AC и уклонение), провоцируя промахи для рипоста.",
                     {"op": "spark_ward", "ac_bonus": 3}),
        "b0_apex": ("war_duel_master", "Мастер поединка", "rule", "none", 0, 0, ("crowned-skull", "champion"), "combat",
                    "В бою один на один ты критически бьёшь на 19–20, а «Рипост» наносит полный урон твоим оружием.",
                    {"op": "duel_mastery", "crit_min": 19}),
        # Arm 1: Сокрушитель
        "b1_trunk": ("war_wall_slam", "Таран об стену", "rule", "none", 0, 0, ("battering-ram", "ram"), "combat",
                     "«Толчок» отбрасывает врага на 2 клетки; удар о стену или преграду наносит сокрушительный урон и ошеломляет на 2 хода.",
                     {"op": "shove_slam", "push": 2, "dice": "1d6"}),
        "b1_subL1": ("war_cleave", "Вихрь стали", "active", "aoe", 1, 0, ("whirlwind", "spinning-blades"), "combat",
                     "Круговой размах, поражающий всех врагов в ближнем бою вокруг тебя (скейл от ранга).",
                     {"op": "cleave_aoe", "dmg_mult": 0.9}),
        "b1_subR1": ("war_sunder", "Раскол брони", "active", "foe", 1, 0, ("cracked-shield", "broken-shield"), "combat",
                     "Удар, ломающий доспех: наносит урон и навсегда снижает AC цели в этом бою.",
                     {"op": "sunder_ac", "ac_drop": 2}),
        "b1_subL2": ("war_quake_step", "Топот титана", "active", "aoe", 1, 0, ("stomp", "earthquake"), "combat",
                     "Удар в землю: враги в радиусе 2 клеток отлетают на шаг и получают ошеломление.",
                     {"op": "quake_stagger", "radius": 2}),
        "b1_core4": ("war_execution", "Казнь", "active", "foe", 1, 0, ("guillotine", "cleaver"), "combat",
                     "Добивающий удар по раненому (<45% HP) или ошеломлённому врагу; убийство возвращает действие!",
                     {"op": "execute", "hp_thresh": 0.45, "refund_on_kill": True}),
        "b1_subR2": ("war_crush_helm", "Сокрушение шлема", "active", "foe", 1, 0, ("war-hammer", "mace-head"), "combat",
                     "Тяжёлый удар в голову: пробивает защиту, снижает AC и ошеломляет на 2 хода.",
                     {"op": "stagger_strike", "dice": "1d8", "stagger": 2}),
        "b1_forkL": ("war_berserk_fury", "Путь ярости", "rule", "none", 0, 0, ("rage", "axe"), "combat",
                     "РАЗВИЛКА ИЛИ: пока твой HP ниже 50%, все удары получают мощный бонус урона от ярости (растёт с рангом).",
                     {"op": "bloodied_fury", "dmg_bonus": 4}),
        "b1_forkR": ("war_colossus_skin", "Путь колосса", "rule", "none", 0, 0, ("breastplate", "plate"), "defense",
                     "РАЗВИЛКА ИЛИ: резко растит максимальный запас здоровья (+6 HP + рост от ранга).",
                     {"op": "max_hp_bonus", "hp": 6}),
        "b1_apex": ("war_juggernaut", "Несокрушимый", "rule", "none", 0, 0, ("juggernaut", "spiked-armor"), "defense",
                    "«Мощный» удар полностью теряет штраф −2 к попаданию и пробивает физические сопротивления.",
                    {"op": "heavy_no_penalty", "ignore_phys_resist": True}),
        # Arm 2: Командир
        "b2_trunk": ("war_shield_wall", "Стена щитов", "active", "self", 1, 0, ("shield-wall", "tower-shield"), "defense",
                     "Уходишь в глухую защиту и даёшь себе и соседним спутникам бонус AC до след. хода.",
                     {"op": "shield_wall", "ac_bonus": 2}),
        "b2_subL1": ("war_battle_cry", "Боевой клич", "active", "self", 1, 0, ("war-cry", "horn"), "combat",
                     "Снимает страх со всех спутников и даёт всему отряду преимущество на следующий удар.",
                     {"op": "party_rally", "grant_adv": True}),
        "b2_subR1": ("war_flank_order", "Охват с фланга", "rule", "none", 0, 0, ("tactics", "pincer"), "combat",
                     "Фланговые атаки тебя и спутников дополнительно наносят +1d4 тактического урона (растёт с рангом).",
                     {"op": "flank_damage", "dice": "1d4"}),
        "b2_subL2": ("war_hold_line", "Держать строй", "active", "self", 1, 0, ("phalanx", "bastion"), "defense",
                     "Укрепляешь боевой дух и строй: +2 AC отряду и снятие ошеломления.",
                     {"op": "mythic_aura", "ac_bonus": 2}),
        "b2_core4": ("war_brotherhood", "Плечом к плечу", "rule", "none", 0, 0, ("allies", "banner"), "social",
                     "Все боевые спутники получают бонус к максимальному HP и точности (растёт с рангом).",
                     {"op": "companion_aura", "hp_bonus": 4, "hit_bonus": 1}),
        "b2_subR2": ("war_field_order", "Приказ на добивание", "active", "foe", 1, 0, ("pointing", "target"), "combat",
                     "Указываешь уязвимую цель для отряда: враг теряет AC и ошеломляется на 2 хода.",
                     {"op": "mark_prey", "dmg_bonus": 2}),
        "b2_forkL": ("war_oath_blood", "Путь клятвы крови", "active", "aoe", 1, 0, ("war-axe", "blood"), "combat",
                     "РАЗВИЛКА ИЛИ: яростный натиск, раскидывающий всех врагов вокруг и ошеломляющий строй.",
                     {"op": "quake_stagger", "radius": 2}),
        "b2_forkR": ("war_oath_shield", "Путь клятвы щита", "active", "self", 1, 0, ("aegis", "shield"), "defense",
                     "РАЗВИЛКА ИЛИ: исцеляющая команда строя — восстанавливает HP всему отряду и снимает страх.",
                     {"op": "party_heal", "heal": 5}),
        "b2_apex": ("war_banner_lord", "Знамя победы", "active", "self", 1, 0, ("standard", "war-banner"), "combat",
                    "Великий клич: мощное лечение всего отряда, преимущество на удары и снятие дебаффов.",
                    {"op": "party_heal", "heal": 7}),
        # 3 Hybrid Cross-Branch Junctions & Hybrid Keystones
        "hyb_0": ("war_hyb_breach", "Пробивной выпад", "active", "foe", 1, 0, ("spear", "halberd"), "combat",
                  "ГИБРИД (Дуэлянт + Сокрушитель): резкий выпад, раскалывающий броню и ошеломляющий цель.",
                  {"op": "sunder_ac", "ac_drop": 3}),
        "hyb_0_apex": ("war_hyb_reaper", "Вихрь казни", "active", "aoe", 1, 0, ("glaive", "scythe"), "combat",
                       "ЛЕГЕНДА СТЫКА: круговой сокрушительный удар повышенной мощи по всем врагам вокруг.",
                       {"op": "cleave_aoe", "dmg_mult": 1.35}),
        "hyb_1": ("war_hyb_vanguard", "Таранный строй", "active", "foe", 1, 0, ("knight", "lance"), "combat",
                  "ГИБРИД (Сокрушитель + Командир): врываешься во врага, сбивая его с ног под удар спутников.",
                  {"op": "stagger_strike", "dice": "1d8", "stagger": 2}),
        "hyb_1_apex": ("war_hyb_warlord", "Полководец штурма", "active", "self", 1, 0, ("crown", "flag"), "combat",
                       "ЛЕГЕНДА СТЫКА: даёт всему отряду преимущество, +2 AC и мгновенное лечение.",
                       {"op": "party_rally", "grant_adv": True, "heal": 4, "ac_bonus": 2}),
        "hyb_2": ("war_hyb_challenge", "Поединок чести", "active", "foe", 1, 0, ("duel", "gauntlet"), "combat",
                  "ГИБРИД (Командир + Дуэлянт): вызываешь разумного врага насмешкой, ломая его самообладание.",
                  {"op": "vicious_mockery", "dice": "1d8"}),
        "hyb_2_apex": ("war_hyb_champion", "Непобедимый чемпион", "active", "self", 1, 0, ("laurel", "trophy"), "combat",
                       "ЛЕГЕНДА СТЫКА: всплеск боевого духа — восстанавливает 9 HP, сбрасывает дебаффы и даёт защиту.",
                       {"op": "will_surge", "heal": 9}),
    },

    # ═════════════════════════════════ ROGUE (34) ═════════════════════════════════
    "rogue": {
        "origin": ("rog_origin", "Чутьё тени", "active", "self", 1, 0, ("hooded-assassin", "cloak"), "stealth",
                   "Исток Плута: ныряешь в слепую зону врага — мгновенное преимущество на следующий удар.",
                   {"op": "fate_adv"}),
        # Arm 0: Убийца
        "b0_trunk": ("rog_cheap_shot", "Подлый выпад", "active", "foe", 1, 0, ("backstab", "stiletto"), "stealth",
                     "Коварный удар по ошеломлённому или фланкированному врагу: +2d6 скрытого урона (скейл от ранга).",
                     {"op": "sneak_attack", "dice": "2d6"}),
        "b0_subL1": ("rog_hamstring", "Подрез сухожилий", "active", "foe", 1, 0, ("bleeding-wound", "curved-knife"), "stealth",
                     "Режущий удар по ногам: ошеломление на 2 хода и обрезание скорости врага вдвое.",
                     {"op": "cripple_strike", "stagger": 2}),
        "b0_subR1": ("rog_venom_edge", "Ядовитое лезвие", "active", "self", 1, 0, ("poison-bottle", "venom"), "stealth",
                     "Смазываешь клинок ядом на весь бой: каждая атака добавляет ядовитый урон (растёт с рангом).",
                     {"op": "coat_weapon", "elem": "poison", "ru": "яд", "amount": 3}),
        "b0_subL2": ("rog_throat_cut", "Удар в горло", "active", "foe", 1, 0, ("dagger-rose", "knife"), "stealth",
                     "Точный удар по раненому (<45% HP) или ошеломлённому врагу; убийство возвращает действие!",
                     {"op": "execute", "hp_thresh": 0.45, "refund_on_kill": True}),
        "b0_core4": ("rog_coup_de_grace", "Удар милосердия", "rule", "none", 0, 0, ("skull-dagger", "reaper"), "stealth",
                     "Твои атаки по ошеломлённому врагу всегда критически попадают на 18–20.",
                     {"op": "stagger_crit", "crit_min": 18}),
        "b0_subR2": ("rog_toxic_mist", "Ядовитый дым", "active", "self", 1, 0, ("toxic", "vial"), "stealth",
                     "Разбиваешь склянку с едким дымом: защита + ошеломление всех врагов вплотную.",
                     {"op": "smoke_bomb", "radius": 2}),
        "b0_forkL": ("rog_shadowstep", "Путь призрака", "active", "foe", 1, 0, ("shadow-follower", "cloak-dagger"), "stealth",
                     "РАЗВИЛКА ИЛИ: мгновенно переносишься за спину цели в пределах 6 клеток и берёшь преимущество.",
                     {"op": "shadowstep", "range": 6}),
        "b0_forkR": ("rog_black_venom", "Путь чёрного яда", "active", "self", 1, 0, ("snake", "dripping-blade"), "stealth",
                     "РАЗВИЛКА ИЛИ: смертельная смазка оружия — +5 урона ядом на каждый удар в бою.",
                     {"op": "coat_weapon", "elem": "poison", "ru": "чёрный яд", "amount": 5}),
        "b0_apex": ("rog_silent_reaper", "Тихий жнец", "trigger", "none", 0, 0, ("grim-reaper", "hooded-figure"), "stealth",
                    "Убив врага, ты мгновенно растворяешься в тени (защита + преимущество на следующий удар).",
                    {"op": "kill_vanish"}),
        # Arm 1: Ловкач
        "b1_trunk": ("rog_smoke_veil", "Дымовая завеса", "active", "self", 1, 0, ("smoke-bomb", "fog"), "stealth",
                     "Бросаешь дым под ноги: получаешь защиту (dodge) и ошеломляешь всех врагов рядом.",
                     {"op": "smoke_bomb", "radius": 1}),
        "b1_subL1": ("rog_slip_away", "Ускользающий шаг", "rule", "none", 0, 0, ("sprint", "footsteps"), "stealth",
                     "Бегство из боя работает в пределах 2 клеток от края арены, +1 к скорости.",
                     {"op": "easy_flee", "speed_bonus": 1}),
        "b1_subR1": ("rog_acrobat_roll", "Акробатический перекат", "active", "self", 1, 0, ("acrobatic", "dodge"), "stealth",
                     "Резкий кувырок: сбрасывает ошеломление/путы, возвращает полшага и даёт защиту.",
                     {"op": "tumble_free", "ac_bonus": 2}),
        "b1_subL2": ("rog_wind_step", "Лёгкость ветра", "rule", "none", 0, 0, ("winged-foot", "dash"), "stealth",
                     "Добавляет +2 клетки шага в каждом бою (растёт с рангом).",
                     {"op": "speed_bonus", "speed": 2}),
        "b1_core4": ("rog_counter_dodge", "Укол в пустоту", "trigger", "none", 0, 0, ("evasion", "wind-slap"), "stealth",
                     "Пока ты в защите (dodge), любой промах врага даёт тебе преимущество на ответный ход.",
                     {"op": "dodge_counter"}),
        "b1_subR2": ("rog_blade_spin", "Росчерк на бегу", "active", "aoe", 1, 0, ("shuriken", "kunai"), "stealth",
                     "Мгновенно режешь всех соседних врагов на выходе из окружения.",
                     {"op": "cleave_aoe", "dmg_mult": 0.85}),
        "b1_forkL": ("rog_phantom_stride", "Путь миража", "rule", "none", 0, 0, ("ghost", "mirage"), "stealth",
                     "РАЗВИЛКА ИЛИ: +4 к инициативе и +2 к скорости, ты всегда бьёшь первым.",
                     {"op": "ambush_init", "init_bonus": 4, "first_speed": 2}),
        "b1_forkR": ("rog_duel_evasion", "Путь контрудара", "trigger", "none", 0, 0, ("parry", "dagger"), "stealth",
                     "РАЗВИЛКА ИЛИ: каждый промах врага вплотную даёт мгновенный ответный укол.",
                     {"op": "riposte", "dice": "1d4"}),
        "b1_apex": ("rog_untouchable", "Неуловимый", "rule", "none", 0, 0, ("feathered-wing", "shadow"), "stealth",
                    "Первый вражеский удар по тебе в каждом бою гарантированно пролетает мимо!",
                    {"op": "first_hit_miss"}),
        # Arm 2: Взломщик
        "b2_trunk": ("rog_trap_sense", "Чутьё капканов", "rule", "none", 0, 0, ("bear-trap", "spiked-pit"), "stealth",
                     "Спасброски против ловушек в данжах идут с преимуществом + бонус, а успех даёт XP.",
                     {"op": "trap_mastery", "save_bonus": 3}),
        "b2_subL1": ("rog_quick_fingers", "Ловкие пальцы", "rule", "none", 0, 0, ("pickpocket", "grab"), "stealth",
                     "Снижает сложность карманных краж и скрытного проникновения (растёт с рангом).",
                     {"op": "stealth_bonus", "dc_cut": 3}),
        "b2_subR1": ("rog_skeleton_key", "Отмычка мастера", "rule", "none", 0, 0, ("skeleton-key", "lockpicks"), "stealth",
                     "Открывает запертые двери подземелий броском ловкости даже без ключа.",
                     {"op": "lockpick_bypass", "dc": 13}),
        "b2_subL2": ("rog_combat_pilfer", "Срезать кошель в бою", "active", "foe", 1, 0, ("coinflip", "pouch"), "stealth",
                     "Ловкий выпад по разумному врагу: ошеломляет и вытягивает монеты прямо в схватке.",
                     {"op": "combat_steal", "gold_base": 4}),
        "b2_core4": ("rog_black_market", "Свой человек в тени", "rule", "none", 0, 0, ("hood", "black-flag"), "social",
                     "Торговцы скупают твои трофеи заметно дороже пропорционально рангу умения.",
                     {"op": "fence_bonus", "sell_mult": 1.18}),
        "b2_subR2": ("rog_caltrops", "Чеснок под ноги", "active", "foe", 1, 0, ("caltrop", "snare"), "stealth",
                     "Кидаешь шипы под ноги врагу в пределах 4 клеток: связывает цель (bound) на 1 ход.",
                     {"op": "snare_foe", "range": 4, "bound": 1}),
        "b2_forkL": ("rog_gentleman_thief", "Путь джентльмена", "active", "self", 1, 0, ("mask", "coins"), "social",
                     "РАЗВИЛКА ИЛИ: блеф и подкуп — разбрасываешь 5 зм, ошеломляя всех разумных врагов.",
                     {"op": "gold_distract", "gold": 5}),
        "b2_forkR": ("rog_gutter_rat", "Путь крысиного короля", "active", "foe", 1, 0, ("rat", "sand"), "stealth",
                     "РАЗВИЛКА ИЛИ: песок и грязь в глаза — гарантированное ошеломление на 2 хода + урон.",
                     {"op": "dirty_trick", "dice": "1d6", "stagger": 2}),
        "b2_apex": ("rog_master_thief", "Король теней", "rule", "none", 0, 0, ("crowned-heart", "night-sky"), "stealth",
                    "В каждой обысканной комнате подземелья ты находишь дополнительную заначку монет (растёт с рангом).",
                    {"op": "bonus_loot_gold", "gold": 5}),
        # 3 Hybrid Cross-Branch Junctions & Keystones
        "hyb_0": ("rog_hyb_flash_cut", "Вспышка кинжала", "active", "foe", 1, 0, ("dagger", "spark"), "stealth",
                  "ГИБРИД (Убийца + Ловкач): двойной молниеносный удар клинком с отскоком в защиту.",
                  {"op": "double_strike", "dodge_after": True}),
        "hyb_0_apex": ("rog_hyb_nightblade", "Клинок полуночи", "active", "foe", 1, 0, ("moon", "assassin"), "stealth",
                       "ЛЕГЕНДА СТЫКА: сокрушительный скрытый удар (+3d6) по ошеломлённой или фланкированной цели.",
                       {"op": "sneak_attack", "dice": "3d6"}),
        "hyb_1": ("rog_hyb_escape", "Крюк-кошка", "active", "foe", 1, 0, ("rope-coil", "chain"), "stealth",
                  "ГИБРИД (Ловкач + Взломщик): перелёт к выбранной цели за 6 клеток и преимущество на удар.",
                  {"op": "shadowstep", "range": 6}),
        "hyb_1_apex": ("rog_hyb_phantom_lord", "Неуловимый призрак", "active", "self", 1, 0, ("spectre", "cloak"), "stealth",
                       "ЛЕГЕНДА СТЫКА: дымовая завеса большого радиуса + сброс пут и полная защита.",
                       {"op": "smoke_bomb", "radius": 3}),
        "hyb_2": ("rog_hyb_poison_trap", "Отравленный капкан", "active", "foe", 1, 0, ("trap", "poison"), "stealth",
                  "ГИБРИД (Взломщик + Убийца): точный бросок капкана — урон и связывание цели на ход.",
                  {"op": "pin_shot", "bound": 1}),
        "hyb_2_apex": ("rog_hyb_syndicate", "Тень гильдии", "active", "foe", 1, 0, ("two-shadows", "skull"), "stealth",
                       "ЛЕГЕНДА СТЫКА: шёпот угрозы обращает разумного врага в паническое бегство (`afraid` на 2 хода).",
                       {"op": "sow_fear", "afraid": 2}),
    },

    # ═════════════════════════════════ RANGER (34) ═════════════════════════════════
    "ranger": {
        "origin": ("rng_origin", "Глаз следопыта", "active", "foe", 1, 0, ("bow-arrow", "eye"), "ranged",
                   "Исток Следопыта: высматриваешь слабое место цели — враг теряет AC и ошеломляется.",
                   {"op": "mark_prey", "dmg_bonus": 2}),
        # Arm 0: Снайпер
        "b0_trunk": ("rng_pinning_shot", "Пригвождающий выстрел", "active", "foe", 1, 0, ("arrow-cluster", "pierced-body"), "ranged",
                     "Точный выстрел пригвождает цель на месте: урон и связывание (`bound`) на 1 ход.",
                     {"op": "pin_shot", "bound": 1}),
        "b0_subL1": ("rng_running_aim", "Прицел на бегу", "rule", "none", 0, 0, ("bullseye", "archery-target"), "ranged",
                     "«Прицел» больше не требует стоять на месте — можно сместиться и всё равно взять цель на мушку.",
                     {"op": "mobile_aim"}),
        "b0_subR1": ("rng_pierce_arrow", "Бронебойная стрела", "active", "foe", 1, 0, ("broadhead-arrow", "crossbow"), "ranged",
                     "Выстрел с +3 к попаданию и пробитием брони (урон растёт с рангом).",
                     {"op": "piercing_shot", "hit_bonus": 3, "dmg_bonus": 3}),
        "b0_subL2": ("rng_quick_volley", "Двойной спуск", "active", "aoe", 1, 0, ("arrows", "quiver"), "ranged",
                     "Быстрый залп сразу по 2 ближайшим врагам в пределах дальности.",
                     {"op": "ranged_volley", "max_targets": 2}),
        "b0_core4": ("rng_volley", "Град стрел", "active", "aoe", 1, 0, ("arrow-flights", "rain"), "ranged",
                     "Выпускаешь веер стрел сразу по 3 врагам в зоне видимости (урон растёт с рангом).",
                     {"op": "ranged_volley", "max_targets": 3}),
        "b0_subR2": ("rng_sunder_bolt", "Раскалывающий болт", "active", "foe", 1, 0, ("bolt", "broken-shield"), "ranged",
                     "Тяжёлый выстрел, срывающий броню и ошеломляющий цель.",
                     {"op": "stagger_strike", "dice": "1d8", "stagger": 2}),
        "b0_forkL": ("rng_headshot", "Путь снайпера", "rule", "none", 0, 0, ("crosshair", "skull-target"), "ranged",
                     "РАЗВИЛКА ИЛИ: выстрел под «Прицелом» критически бьёт на 18–20 и ошеломляет цель.",
                     {"op": "aim_crit", "crit_min": 18}),
        "b0_forkR": ("rng_storm_arrows", "Путь ливня стрел", "active", "aoe", 1, 0, ("wind", "feather"), "ranged",
                     "РАЗВИЛКА ИЛИ: ураганный залп по 4 целям на арене!",
                     {"op": "ranged_volley", "max_targets": 4}),
        "b0_apex": ("rng_deadeye", "Орлиный глаз", "rule", "none", 0, 0, ("eagle-emblem", "hawk"), "ranged",
                    "Стрельба вплотную больше не даёт помехи, а дальность дальнобойного оружия растёт с рангом.",
                    {"op": "point_blank_master", "range_bonus": 3}),
        # Arm 1: Охотник
        "b1_trunk": ("rng_hunters_mark", "Метка добычи", "active", "foe", 1, 0, ("paw-print", "wolf-head"), "ranged",
                     "Помечаешь врага: он ошеломляется и теряет броню под атаки всего отряда.",
                     {"op": "mark_prey", "dmg_bonus": 2}),
        "b1_subL1": ("rng_beast_lore", "Знаток тварей", "rule", "none", 0, 0, ("wolf-howl", "fangs"), "creatures",
                     "Против зверей и чудищ твои атаки получают +2 к попаданию и +2 к урону (растёт с рангом).",
                     {"op": "monster_slayer", "hit_bonus": 2, "dmg_bonus": 2}),
        "b1_subR1": ("rng_snare_trap", "Охотничий силок", "active", "foe", 1, 0, ("net", "snare"), "ranged",
                     "Швыряешь петлю в пределах 4 клеток: связывает врага (`bound`) на 1 ход.",
                     {"op": "snare_foe", "range": 4, "bound": 1}),
        "b1_subL2": ("rng_trophy_sense", "Охотничьи трофеи", "rule", "none", 0, 0, ("antlers", "stag"), "ranged",
                     "В обысканных комнатах подземелий ты находишь ценные трофеи и доп. золото.",
                     {"op": "trophy_gold", "pct": 30}),
        "b1_core4": ("rng_stalk_ambush", "Засада следопыта", "rule", "none", 0, 0, ("forest", "track"), "ranged",
                     "Твоя первая атака в каждом бою всегда идёт с преимуществом (advantage).",
                     {"op": "first_strike_adv", "dmg_bonus": 3}),
        "b1_subR2": ("rng_hamstring_trap", "Волчий капкан", "active", "foe", 1, 0, ("wolf-trap", "claw"), "ranged",
                     "Ранящий удар/ловушка, режущий скорость врага вдвое и ошеломляющий его.",
                     {"op": "cripple_strike", "stagger": 2}),
        "b1_forkL": ("rng_slayer_vow", "Путь истребителя", "active", "foe", 1, 0, ("dragon", "spear"), "creatures",
                     "РАЗВИЛКА ИЛИ: казнь подраненного зверя/врага с возвратом действия при убийстве.",
                     {"op": "execute", "hp_thresh": 0.45, "refund_on_kill": True}),
        "b1_forkR": ("rng_pack_call", "Путь вожака стаи", "active", "self", 1, 0, ("hound", "bear"), "creatures",
                     "РАЗВИЛКА ИЛИ: охотничий клич даёт всему отряду преимущество и снимает страх.",
                     {"op": "party_rally", "grant_adv": True}),
        "b1_apex": ("rng_apex_predator", "Вершина цепи", "trigger", "none", 0, 0, ("lion", "claw-slashes"), "creatures",
                    "Убив врага, ты восстанавливаешь 3 HP и получаешь преимущество на следующий удар.",
                    {"op": "predator_feast", "heal": 3}),
        # Arm 2: Выживальщик
        "b2_trunk": ("rng_field_bandage", "Полевая перевязка", "active", "self", 1, 0, ("bandages", "first-aid"), "craft",
                     "Перевязываешь раны прямо в бою без траты зелья: +5 HP (растёт с рангом).",
                     {"op": "field_heal", "heal": 5}),
        "b2_subL1": ("rng_herbal_boost", "Сила трав", "rule", "none", 0, 0, ("herbs-bundle", "leaf"), "craft",
                     "Все целебные отвары и зелья лечат дополнительно +3 HP (усиливается с рангом).",
                     {"op": "potion_boost", "bonus_heal": 3}),
        "b2_subR1": ("rng_secret_nose", "Нюх на тайники", "rule", "none", 0, 0, ("magnifying-glass", "secret-door"), "ranged",
                     "+4 к Восприятию на поиск потайных дверей и тайников в подземельях.",
                     {"op": "dungeon_search_bonus", "bonus": 4}),
        "b2_subL2": ("rng_camp_recovery", "Привал на тропе", "active", "self", 1, 0, ("campfire", "tent"), "ranged",
                     "Снимаешь усталость и ошеломление, восстанавливая силы (+6 HP) прямо на ходу.",
                     {"op": "will_surge", "heal": 6}),
        "b2_core4": ("rng_iron_lungs", "Закалка тропы", "rule", "none", 0, 0, ("heart-beats", "mountain"), "ranged",
                     "Растит максимальный HP (+4 HP + рост от ранга) и даёт стойкость в походах.",
                     {"op": "max_hp_bonus", "hp": 4, "resist": "poison"}),
        "b2_subR2": ("rng_pathfinder", "Быстрая тропа", "rule", "none", 0, 0, ("compass", "trail"), "ranged",
                     "+2 клетки скорости в бою — легко держишь дистанцию.",
                     {"op": "speed_bonus", "speed": 2}),
        "b2_forkL": ("rng_druid_balm", "Путь знахаря", "active", "self", 1, 0, ("flower", "mortar"), "craft",
                     "РАЗВИЛКА ИЛИ: травяной сбор лечит сразу ВЕСЬ отряд и снимает ошеломление.",
                     {"op": "party_heal", "heal": 6}),
        "b2_forkR": ("rng_bark_skin", "Путь каменной коры", "active", "self", 1, 0, ("oak", "tree"), "ranged",
                     "РАЗВИЛКА ИЛИ: стойка леса — +3 AC и глухая защита от вражеских атак.",
                     {"op": "spark_ward", "ac_bonus": 3}),
        "b2_apex": ("rng_wild_heart", "Сердце чащи", "active", "self", 1, 0, ("stag-head", "spirit"), "ranged",
                    "Зов дикой силы: мощно лечит весь отряд и снимает все негативные статусы.",
                    {"op": "party_heal", "heal": 8}),
        # 3 Hybrid Junctions & Keystones
        "hyb_0": ("rng_hyb_fire_arrow", "Зажигательные стрелы", "active", "self", 1, 0, ("flame", "arrow"), "ranged",
                  "ГИБРИД (Снайпер + Охотник): покрывает оружие смолой — +3 огня к каждой атаке в бою.",
                  {"op": "coat_weapon", "elem": "fire", "ru": "огонь", "amount": 3}),
        "hyb_0_apex": ("rng_hyb_dragon_shot", "Выстрел драконоборца", "active", "foe", 1, 0, ("wyvern", "harpoon"), "ranged",
                       "ЛЕГЕНДА СТЫКА: мощнейший бронебойный выстрел (+5 урона и попадания, скейл от ранга).",
                       {"op": "piercing_shot", "hit_bonus": 5, "dmg_bonus": 6}),
        "hyb_1": ("rng_hyb_venom_herb", "Дикий яд", "active", "self", 1, 0, ("mushroom", "vial"), "craft",
                  "ГИБРИД (Охотник + Выживальщик): сок болотных трав даёт +3 яда на каждый удар в бою.",
                  {"op": "coat_weapon", "elem": "poison", "ru": "дикий яд", "amount": 3}),
        "hyb_1_apex": ("rng_hyb_warden", "Хранитель рубежа", "trigger", "none", 1, 0, ("bear", "shield"), "ranged",
                       "ЛЕГЕНДА СТЫКА: раз в бой на грани гибели (<35% HP) ты мгновенно восстанавливаешь 8 HP.",
                       {"op": "second_wind", "hp_thresh": 0.35, "heal": 8}),
        "hyb_2": ("rng_hyb_ambush_step", "Скрытный манёвр", "active", "self", 1, 0, ("cloak", "leaf"), "ranged",
                  "ГИБРИД (Выживальщик + Снайпер): уход из окружения с защитой и ошеломлением преследователей.",
                  {"op": "smoke_bomb", "radius": 1}),
        "hyb_2_apex": ("rng_hyb_ghost_archer", "Призрак леса", "active", "foe", 1, 0, ("owl", "bow"), "ranged",
                       "ЛЕГЕНДА СТЫКА: переносишься на выгодную позицию и получаешь преимущество на выстрел.",
                       {"op": "shadowstep", "range": 7}),
    },

    # ═════════════════════════════════ MAGE (34) ═════════════════════════════════
    "mage": {
        "origin": ("mag_origin", "Искра круга", "active", "self", 1, 0, ("spell-book", "orb"), "magic",
                   "Исток Мага: собираешь рассеянный эфир — мгновенно восстанавливаешь 6 маны прямо в бою.",
                   {"op": "restore_mana", "mana": 6}),
        # Arm 0: Архимаг
        "b0_trunk": ("mag_rune_bolt", "Разряд руны", "active", "foe", 0, 4, ("magic-missile", "lightning-bolt"), "magic",
                     "Мгновенный рунный импульс на 8 клеток за 4 маны: игнорирует броню (AC), растёт с рангом и INT.",
                     {"op": "arcane_bolt", "dice": "1d8", "range": 8}),
        "b0_subL1": ("mag_spark_ward", "Щит из искр", "active", "self", 1, 5, ("magic-shield", "force-field"), "magic",
                     "За 5 маны поднимаешь барьер: +3 AC и глухая защита.",
                     {"op": "spark_ward", "ac_bonus": 3, "thorns": 3}),
        "b0_subR1": ("mag_steady_candle", "Ровное пламя свечи", "rule", "none", 0, 0, ("candle-flame", "candle"), "magic",
                     "Свеча при рисовании круга чар тает на 35% медленнее (усиливается с рангом).",
                     {"op": "mana_cap_bonus", "mana": 8, "candle_slow": 0.35}),
        "b0_subL2": ("mag_mana_siphon", "Перелив эфира", "trigger", "none", 0, 0, ("vortex", "swirl"), "magic",
                     "Каждый поверженный умением враг возвращает 5 маны (растёт с рангом).",
                     {"op": "mana_on_kill", "mana": 5}),
        "b0_core4": ("mag_echo_circle", "Эхо закона", "active", "foe", 1, 6, ("rune-stone", "pentagram"), "magic",
                     "Двойной рунный разряд (2d6) за 6 маны, игнорирующий броню.",
                     {"op": "arcane_bolt", "dice": "2d6", "range": 9}),
        "b0_subR2": ("mag_astral_blink", "Астральный шаг", "active", "foe", 1, 4, ("portal", "star"), "magic",
                     "За 4 маны шагаешь сквозь пространство к выбранной точке и берёшь преимущество.",
                     {"op": "shadowstep", "range": 6}),
        "b0_forkL": ("mag_blood_caster", "Путь кровавой магии", "active", "aoe", 1, 4, ("blood-drop", "skull"), "magic",
                     "РАЗВИЛКА ИЛИ: дешёвая (4 маны) разрушительная волна силы в радиусе 4 клеток.",
                     {"op": "arcane_nova", "dice": "2d6", "radius": 4}),
        "b0_forkR": ("mag_grimoire_keeper", "Путь хранителя гримуара", "active", "self", 1, 0, ("grimoire", "tome"), "magic",
                     "РАЗВИЛКА ИЛИ: глубокий вдох эфира — восстанавливает 12 маны раз в бой!",
                     {"op": "restore_mana", "mana": 12}),
        "b0_apex": ("mag_archmage", "Архимаг", "active", "aoe", 1, 8, ("wizard-staff", "star-swirl"), "magic",
                    "Тайная сверхновая за 8 маны: поражает всех врагов в радиусе 5 клеток и ошеломляет их.",
                    {"op": "arcane_nova", "dice": "2d8", "radius": 5}),
        # Arm 1: Стихийник
        "b1_trunk": ("mag_flame_blade", "Клинок огня", "active", "self", 1, 4, ("flaming-sword", "blaze"), "magic",
                     "За 4 маны воспламеняешь оружие на весь бой: +3 огня на каждый удар (растёт с рангом).",
                     {"op": "coat_weapon", "elem": "fire", "ru": "огонь", "amount": 3}),
        "b1_subL1": ("mag_frost_bind", "Ледяные оковы", "active", "foe", 1, 5, ("ice-bolt", "snowflake"), "magic",
                     "За 5 маны сковываешь врага инеем на 6 клеток: урон холодом и примораживание (`bound`).",
                     {"op": "frost_bind", "dice": "1d6", "range": 6, "bound": 1}),
        "b1_subR1": ("mag_chain_arc", "Цепная искра", "active", "aoe", 1, 6, ("lightning-branches", "thunder"), "magic",
                     "За 6 маны молния перескакивает по 3 ближайшим врагам (растёт с рангом).",
                     {"op": "chain_lightning", "dice": "1d8", "targets": 3}),
        "b1_subL2": ("mag_glacier_wall", "Ледяной панцирь", "active", "self", 1, 4, ("glacier", "ice"), "magic",
                     "За 4 маны покрываешься инеем: +4 AC и защита до следующего хода.",
                     {"op": "spark_ward", "ac_bonus": 4}),
        "b1_core4": ("mag_elemental_surge", "Резонанс стихий", "rule", "none", 0, 0, ("elements", "crystal"), "magic",
                     "Весь стихийный урон оружия (`on_hit`) усилен от ранга и игнорирует сопротивления!",
                     {"op": "elem_boost", "bonus": 2}),
        "b1_subR2": ("mag_storm_step", "Шаг грозы", "active", "foe", 1, 5, ("lightning-storm", "tornado"), "magic",
                     "За 5 маны вспышкой переносишься к цели, ошеломляя всех врагов вокруг точки прибытия.",
                     {"op": "storm_blink", "range": 6}),
        "b1_forkL": ("mag_cryo_lord", "Путь вечной зимы", "active", "foe", 1, 6, ("frozen", "snow"), "magic",
                     "РАЗВИЛКА ИЛИ: ледяное копьё (2d6) за 6 маны, намертво сковывающее цель (`bound` на 2 хода).",
                     {"op": "frost_bind", "dice": "2d6", "range": 8, "bound": 2}),
        "b1_forkR": ("mag_inferno_lord", "Путь испепеления", "active", "aoe", 1, 7, ("inferno", "ember"), "magic",
                     "РАЗВИЛКА ИЛИ: огненная дуга по 4 врагам сразу (2d6 урона, растёт с рангом).",
                     {"op": "chain_lightning", "dice": "2d6", "targets": 4}),
        "b1_apex": ("mag_cataclysm", "Катаклизм", "active", "aoe", 1, 10, ("meteor-impact", "volcano"), "magic",
                    "Огненно-грозовой шквал за 10 маны по ВСЕМ врагам на арене (скейл от ранга).",
                    {"op": "cataclysm_aoe", "dice": "2d8"}),
        # Arm 2: Рунолог-алхимик
        "b2_trunk": ("mag_blood_ink", "Кровь вместо воска", "rule", "none", 0, 0, ("quill-ink", "scroll"), "magic",
                     "Смягчает отдачу кругов и даёт +2 к проверкам мудрости/интеллекта при чтении тайн.",
                     {"op": "fatigue_damp", "mana_regen": 1.3}),
        "b2_subL1": ("mag_alchemical_spark", "Искра алхимика", "rule", "none", 0, 0, ("cauldron", "alembic"), "craft",
                     "Усиливает ремесленный крафт и комбинации предметов в сумке.",
                     {"op": "craft_bonus", "bonus": 3}),
        "b2_subR1": ("mag_charge_brew", "Эликсир эфира", "active", "self", 1, 0, ("mana-potion", "flask"), "craft",
                     "Раз в бой выжимаешь резерв эфира: мгновенно +8 маны (растёт с рангом).",
                     {"op": "restore_mana", "mana": 8}),
        "b2_subL2": ("mag_glyph_sight", "Зрение глифов", "rule", "none", 0, 0, ("third-eye", "crystal-ball"), "magic",
                     "Постоянно повышает твои ИНТ и МДР (+2 + рост от ранга).",
                     {"op": "inspect_master", "stat_bonus": 2}),
        "b2_core4": ("mag_living_enchant", "Живая руна", "active", "self", 1, 3, ("enchant", "gem-pendant"), "magic",
                     "За 3 маны вплетаешь в клинок молнию (+4 урона молнией на весь бой).",
                     {"op": "coat_weapon", "elem": "lightning", "ru": "молния", "amount": 4}),
        "b2_subR2": ("mag_healing_sigil", "Печать исцеления", "active", "self", 1, 5, ("halo", "light"), "magic",
                     "За 5 маны чертишь руну света — восстанавливаешь 7 HP прямо в бою.",
                     {"op": "field_heal", "heal": 7}),
        "b2_forkL": ("mag_transmuter", "Путь трансмутации", "rule", "none", 0, 0, ("diamond", "gem"), "magic",
                     "РАЗВИЛКА ИЛИ: зелья в бою и вне боя дополнительно восстанавливают 6 маны (растёт с рангом).",
                     {"op": "omni_potion", "mana_gain": 6}),
        "b2_forkR": ("mag_runesmith", "Путь кузнеца рун", "active", "self", 1, 5, ("anvil", "rune"), "magic",
                     "РАЗВИЛКА ИЛИ: руна бастиона даёт +3 AC тебе и всем спутникам рядом.",
                     {"op": "shield_wall", "ac_bonus": 3}),
        "b2_apex": ("mag_philosopher", "Философский камень", "rule", "none", 0, 0, ("sun", "radiant"), "magic",
                    "Каждое выпитое зелье одновременно восстанавливает ману и снимает ошеломление.",
                    {"op": "omni_potion", "mana_gain": 8}),
        # 3 Hybrid Junctions & Keystones
        "hyb_0": ("mag_hyb_spellblade", "Чародейский клинок", "active", "foe", 1, 4, ("sword", "magic"), "magic",
                  "ГИБРИД (Архимаг + Стихийник): двойной удар клинком, усиленный магией, с уходом в защиту.",
                  {"op": "double_strike", "dodge_after": True}),
        "hyb_0_apex": ("mag_hyb_supernova", "Звёздный разлом", "active", "aoe", 1, 9, ("astral", "cosmic"), "magic",
                       "ЛЕГЕНДА СТЫКА: астральный взрыв по всем врагам на арене (3d6 урона, скейл от ранга).",
                       {"op": "cataclysm_aoe", "dice": "3d6"}),
        "hyb_1": ("mag_hyb_alch_bomb", "Алхимический взрыв", "active", "aoe", 1, 3, ("bottle", "fire"), "craft",
                  "ГИБРИД (Стихийник + Рунолог): метаешь огненную колбу — урон и ошеломление врагов в радиусе 2.",
                  {"op": "quake_stagger", "radius": 2}),
        "hyb_1_apex": ("mag_hyb_phoenix", "Круг феникса", "active", "self", 1, 7, ("phoenix", "flame"), "magic",
                       "ЛЕГЕНДА СТЫКА: огненное возрождение — лечит весь отряд на 7 HP и снимает дебаффы.",
                       {"op": "party_heal", "heal": 7}),
        "hyb_2": ("mag_hyb_mind_ward", "Печать ясности", "active", "self", 1, 3, ("scroll", "eye"), "magic",
                  "ГИБРИД (Рунолог + Архимаг): сбрасывает ошеломление/страх и даёт преимущество на ход.",
                  {"op": "fate_adv"}),
        "hyb_2_apex": ("mag_hyb_omni_sage", "Всеведущий мудрец", "active", "self", 1, 6, ("owl", "crown"), "magic",
                       "ЛЕГЕНДА СТЫКА: даёт всему отряду преимущество, +2 AC и снимает страх.",
                       {"op": "mythic_aura", "ac_bonus": 2}),
    },

    # ═════════════════════════════════ DIPLOMAT (34) ═════════════════════════════════
    "diplomat": {
        "origin": ("dip_origin", "Сила слова", "active", "foe", 1, 0, ("crown-coin", "speech"), "social",
                   "Исток Дипломата: острый укол словом (CHA vs WIS) — сбивает разумного врага с толку и ошеломляет.",
                   {"op": "vicious_mockery", "dice": "1d4"}),
        # Arm 0: Переговорщик
        "b0_trunk": ("dip_silver_truce", "Слово перемирия", "active", "self", 1, 0, ("handshake", "scroll-unfurled"), "social",
                     "Усиленные переговоры (`parley`) в бою: снижают DC на 3 (+ рост от ранга) даже против нераненых врагов.",
                     {"op": "silver_parley", "dc_cut": 3}),
        "b0_subL1": ("dip_mockery", "Едкая насмешка", "active", "foe", 0, 0, ("jester-hat", "mouth"), "social",
                     "Бросок CHA против WIS разумного врага: психический урон и ошеломление (staggered).",
                     {"op": "vicious_mockery", "dice": "1d6"}),
        "b0_subR1": ("dip_calm_room", "Остудить пыл", "active", "aoe", 1, 0, ("scales", "dove"), "social",
                     "Властный окрик гасит ярость: ошеломляет всех разумных врагов на арене.",
                     {"op": "calm_foes"}),
        "b0_subL2": ("dip_turncoat", "Посеять раздор", "active", "foe", 1, 0, ("two-shadows", "whisper"), "social",
                     "Шёпот сомнения (CHA vs WIS): обращает разумного врага в бегство (`afraid` на 2 хода).",
                     {"op": "sow_fear", "afraid": 2}),
        "b0_core4": ("dip_ransom_art", "Искусство откупа", "rule", "none", 0, 0, ("gold-bar", "purse"), "social",
                     "Каждая монета при `parley` снижает DC вдвое сильнее (растёт с рангом).",
                     {"op": "bribe_double", "xp_bonus": 25}),
        "b0_subR2": ("dip_ceasefire", "Передышка", "active", "self", 1, 0, ("hourglass", "peace"), "social",
                     "Требуешь паузы: уходишь в защиту и восстанавливаешь 5 HP на передышке.",
                     {"op": "field_heal", "heal": 5}),
        "b0_forkL": ("dip_grey_cardinal", "Путь серого кардинала", "active", "foe", 1, 0, ("masks", "chess"), "social",
                     "РАЗВИЛКА ИЛИ: жестокий шантаж (CHA vs WIS) — враг в панике бежит (`afraid` на 3 хода).",
                     {"op": "sow_fear", "afraid": 3}),
        "b0_forkR": ("dip_envoy", "Путь посла мира", "active", "self", 1, 0, ("laurels", "angel"), "social",
                     "РАЗВИЛКА ИЛИ: дипломатический ультиматум — `parley` со снижением DC сразу на 6!",
                     {"op": "silver_parley", "dc_cut": 6}),
        "b0_apex": ("dip_voice_of_peace", "Голос перемирия", "rule", "none", 0, 0, ("crown", "halo"), "social",
                    "«Переговоры» всегда идут с преимуществом (2d20) и без штрафа за численный перевес врага.",
                    {"op": "parley_master", "dc_cut": 4}),
        # Arm 1: Купец
        "b1_trunk": ("dip_sharp_bargain", "Острый торг", "rule", "none", 0, 0, ("coins", "merchant"), "social",
                     "Торговцы продают тебе товары дешевле и скупают дороже пропорционально рангу.",
                     {"op": "trade_edge", "pct": 12}),
        "b1_subL1": ("dip_hire_discount", "Честный пай", "rule", "none", 0, 0, ("contract", "seal"), "social",
                     "Снижает аванс при найме спутников и их процент доли с добычи (растёт с рангом).",
                     {"op": "party_discount", "fee_cut": 3, "share_cut": 5}),
        "b1_subR1": ("dip_appraiser_eye", "Глаз оценщика", "rule", "none", 0, 0, ("gem", "jewel"), "social",
                     "Повышает награды за найденные клады и помогает находить заначки в данжах.",
                     {"op": "appraise_master"}),
        "b1_subL2": ("dip_patronage", "Покровитель", "active", "self", 1, 0, ("throne", "chalice"), "social",
                     "Оплаченная верность: даёт отряду преимущество и +3 HP боевого настроя.",
                     {"op": "party_rally", "grant_adv": True, "heal": 3}),
        "b1_core4": ("dip_bribe_master", "Смазать колёса", "active", "foe", 1, 0, ("chest", "bag"), "social",
                     "Ловкий подкуп/размен в бою: вытягиваешь монеты и сбиваешь врага с толку.",
                     {"op": "combat_steal", "gold_base": 5}),
        "b1_subR2": ("dip_fine_cut", "Связи в ратуше", "rule", "none", 0, 0, ("quill", "letter"), "social",
                     "Смягчает штрафы и даёт преимущество на переговоры с городскими властями.",
                     {"op": "fine_halved"}),
        "b1_forkL": ("dip_mercenary_king", "Путь нанимателя", "rule", "none", 0, 0, ("banner", "gold-stack"), "social",
                     "РАЗВИЛКА ИЛИ: твои спутники получают +5 HP и +2 к попаданию благодаря лучшему снаряжению.",
                     {"op": "companion_aura", "hp_bonus": 5, "hit_bonus": 2}),
        "b1_forkR": ("dip_coin_rain", "Путь золотого дождя", "active", "self", 1, 0, ("treasure-map", "sack"), "social",
                     "РАЗВИЛКА ИЛИ: швыряешь горсть звенящего золота (5 зм) — все разумные враги ошеломлены жадностью!",
                     {"op": "gold_distract", "gold": 5}),
        "b1_apex": ("dip_guild_mogul", "Магнат тракта", "active", "self", 1, 0, ("king", "scepter"), "social",
                    "Роскошный жест: ошеломляет всех разумных врагов золотым звоном и даёт отряду преимущество.",
                    {"op": "gold_distract", "gold": 5}),
        # Arm 2: Вдохновитель
        "b2_trunk": ("dip_rally_verse", "Куплет отваги", "active", "self", 1, 0, ("lute", "lyre"), "social",
                     "Бодрый мотив лечит немного HP всему отряду и даёт преимущество на следующий удар.",
                     {"op": "bard_rally", "heal": 3}),
        "b2_subL1": ("dip_leader_aura", "Слово вожака", "rule", "none", 0, 0, ("flag", "heart"), "social",
                     "Пока ты на ногах, даже трусливые спутники не бегут по морали и держат строй.",
                     {"op": "no_companion_flee"}),
        "b2_subR1": ("dip_storyteller", "Сказитель", "active", "foe", 1, 0, ("book-cover", "song"), "social",
                     "Едкая баллада по разумному врагу (CHA vs WIS): урон и ошеломление на 2 хода.",
                     {"op": "vicious_mockery", "dice": "1d8"}),
        "b2_subL2": ("dip_oathkeeper", "Верный слову", "active", "self", 1, 0, ("ring", "oath"), "social",
                     "Клятва соратникам: лечит весь отряд на 5 HP и снимает страх.",
                     {"op": "party_heal", "heal": 5}),
        "b2_core4": ("dip_double_game", "Двойное дно", "rule", "none", 0, 0, ("theater-curtains", "mask"), "social",
                     "Когда предупреждаешь цель заказа (`contract_warn`), получаешь доп. XP и рост мастерства.",
                     {"op": "twist_master", "xp_bonus": 40}),
        "b2_subR2": ("dip_drum_beat", "Барабан натиска", "active", "self", 1, 0, ("drum", "trumpet"), "social",
                     "Ритм похода: весь отряд получает преимущество на атаки и сбрасывает ошеломление.",
                     {"op": "party_rally", "grant_adv": True}),
        "b2_forkL": ("dip_hymn_hope", "Путь гимна надежды", "active", "self", 1, 0, ("harp", "sunbeams"), "social",
                     "РАЗВИЛКА ИЛИ: песнь света — восстанавливает 7 HP всему отряду и снимает все дебаффы.",
                     {"op": "party_heal", "heal": 7}),
        "b2_forkR": ("dip_dirge_doom", "Путь похоронной песни", "active", "aoe", 1, 0, ("flute", "skull"), "social",
                     "РАЗВИЛКА ИЛИ: зловещий напев ломает волю — все разумные враги ошеломлены.",
                     {"op": "calm_foes"}),
        "b2_apex": ("dip_living_myth", "Живой миф", "active", "self", 1, 0, ("phoenix", "hero"), "social",
                    "Вдохновляющая речь даёт всему отряду (включая тебя) преимущество и +2 AC до след. хода.",
                    {"op": "mythic_aura", "ac_bonus": 2}),
        # 3 Hybrid Junctions & Keystones
        "hyb_0": ("dip_hyb_deal", "Выгодное перемирие", "active", "self", 1, 0, ("balance", "coin"), "social",
                  "ГИБРИД (Переговорщик + Купец): `parley` со снижением DC на 4 (растёт с рангом).",
                  {"op": "silver_parley", "dc_cut": 4}),
        "hyb_0_apex": ("dip_hyb_buyout", "Выкуп победы", "active", "self", 1, 0, ("gold", "crown"), "social",
                       "ЛЕГЕНДА СТЫКА: непреодолимое предложение мира — `parley` со снижением DC на 7!",
                       {"op": "silver_parley", "dc_cut": 7}),
        "hyb_1": ("dip_hyb_feast", "Пир за мой счёт", "active", "self", 1, 0, ("goblet", "wine"), "social",
                  "ГИБРИД (Купец + Вдохновитель): бодрящий тост — лечит весь отряд на 4 HP и даёт преимущество.",
                  {"op": "bard_rally", "heal": 4}),
        "hyb_1_apex": ("dip_hyb_guildmaster", "Грандмастер гильдии", "active", "self", 1, 0, ("guild", "emblem"), "social",
                       "ЛЕГЕНДА СТЫКА: аура легенды — +3 AC и преимущество всему отряду.",
                       {"op": "mythic_aura", "ac_bonus": 3}),
        "hyb_2": ("dip_hyb_witty_feint", "Остроумный выпад", "active", "foe", 1, 0, ("rapier", "jester"), "social",
                  "ГИБРИД (Вдохновитель + Переговорщик): изящная провокация — урон и ошеломление на 2 хода.",
                  {"op": "stagger_strike", "dice": "1d6", "stagger": 2}),
        "hyb_2_apex": ("dip_hyb_legend_voice", "Слово, что гасит клинки", "active", "aoe", 1, 0, ("megaphone", "star"), "social",
                       "ЛЕГЕНДА СТЫКА: властный зов ошеломляет всех разумных противников на поле боя.",
                       {"op": "calm_foes"}),
    },

    # ═════════════════════════════════ ADVENTURER (34) ═════════════════════════════════
    "adventurer": {
        "origin": ("adv_origin", "Зов дороги", "active", "self", 1, 0, ("compass", "backpack"), "achievement",
                   "Исток Авантюриста: переламываешь ход удачи — сбрасываешь ошеломление и получаешь преимущество.",
                   {"op": "fate_adv"}),
        # Arm 0: Стойкость
        "b0_trunk": ("adv_second_wind", "Второе дыхание", "trigger", "none", 1, 0, ("heart-plus", "healing"), "achievement",
                     "Раз в бой, когда HP падает ниже 35%, ты сжимаешь зубы и восстанавливаешь 6 HP (растёт с рангом).",
                     {"op": "second_wind", "hp_thresh": 0.35, "heal": 6}),
        "b0_subL1": ("adv_grit_teeth", "Стиснув зубы", "rule", "none", 0, 0, ("iron-mask", "fist"), "defense",
                     "Пока твой HP ниже 50%, каждая твоя атака получает +3 урона от отчаяния (растёт с рангом).",
                     {"op": "bloodied_fury", "dmg_bonus": 3}),
        "b0_subR1": ("adv_tavern_tough", "Закалённый в трактирах", "rule", "none", 0, 0, ("beer-stein", "mug"), "social",
                     "Увеличивает максимальный HP (+5 + рост от ранга).",
                     {"op": "max_hp_bonus", "hp": 5}),
        "b0_subL2": ("adv_shake_off", "Отряхнуться", "active", "self", 1, 0, ("breath", "shield"), "defense",
                     "Сбрасываешь путы и ошеломление, уходя в защиту.",
                     {"op": "tumble_free", "ac_bonus": 2}),
        "b0_core4": ("adv_diehard", "Не сегодня", "trigger", "none", 1, 0, ("skull-shield", "phoenix"), "defense",
                     "Раз в бой смертельный удар оставляет тебя на ногах с 1 HP вместо гибели!",
                     {"op": "cheat_death"}),
        "b0_subR2": ("adv_unbroken", "Несломленный", "rule", "none", 0, 0, ("broken-chain", "anvil"), "defense",
                     "Снимает штраф от ошеломления (`staggered`) на твои атаки.",
                     {"op": "ignore_stagger"}),
        "b0_forkL": ("adv_blood_will", "Путь берсерка дороги", "active", "foe", 1, 0, ("brawl", "punch"), "combat",
                     "РАЗВИЛКА ИЛИ: отчаянный добивающий удар по раненому врагу с возвратом действия при убийстве.",
                     {"op": "execute", "hp_thresh": 0.45, "refund_on_kill": True}),
        "b0_forkR": ("adv_stone_heart", "Путь каменного сердца", "rule", "none", 0, 0, ("fortress", "stone"), "defense",
                     "РАЗВИЛКА ИЛИ: +7 к максимальному HP (усиливается с рангом).",
                     {"op": "max_hp_bonus", "hp": 7}),
        "b0_apex": ("adv_immortal_will", "Железная воля", "active", "self", 1, 0, ("angel-wings", "sun"), "achievement",
                    "Всплеск воли: восстанавливает 10 HP (скейл от ранга), снимает все дебаффы и даёт защиту.",
                    {"op": "will_surge", "heal": 10}),
        # Arm 1: Удача
        "b1_trunk": ("adv_fate_roll", "Бросок судьбы", "active", "self", 1, 0, ("d20", "clover"), "achievement",
                     "Переламываешь удачу: мгновенно получаешь преимущество и снимаешь ошеломление/страх.",
                     {"op": "fate_adv"}),
        "b1_subL1": ("adv_dirty_trick", "Грязный приём", "active", "foe", 1, 0, ("sand", "pocket"), "combat",
                     "Песок в глаза в ближнем бою: гарантированное ошеломление на 2 хода и урон.",
                     {"op": "dirty_trick", "dice": "1d4", "stagger": 2}),
        "b1_subR1": ("adv_gamblers_crit", "Ставка ва-банк", "rule", "none", 0, 0, ("ace", "dice"), "achievement",
                     "Любой твой критический удар в бою дополнительно лечит 3 HP и качает мастерство!",
                     {"op": "crit_boon", "heal": 3}),
        "b1_subL2": ("adv_pocket_sand", "Ловкий трюк", "active", "self", 1, 0, ("smoke", "cloud"), "stealth",
                     "Поднимаешь пыль вокруг себя: защита + ошеломление всех врагов рядом.",
                     {"op": "smoke_bomb", "radius": 1}),
        "b1_core4": ("adv_lucky_dodge", "Везение дурака", "trigger", "none", 1, 0, ("horseshoe", "spark"), "achievement",
                     "Раз в бой вражеский критический удар по тебе превращается в промах!",
                     {"op": "negate_crit"}),
        "b1_subR2": ("adv_karma_shield", "Щит кармы", "rule", "none", 0, 0, ("star", "destiny"), "achievement",
                     "Твои атаки по ошеломлённому врагу критически попадают на 18–20.",
                     {"op": "stagger_crit", "crit_min": 18}),
        "b1_forkL": ("adv_cheater", "Путь шулера", "active", "foe", 1, 0, ("cards", "coin"), "achievement",
                     "РАЗВИЛКА ИЛИ: выпад с кражей монет и ошеломлением разумного врага.",
                     {"op": "combat_steal", "gold_base": 6}),
        "b1_forkR": ("adv_daredevil", "Путь сорвиголовы", "active", "foe", 1, 0, ("flail", "dice"), "combat",
                     "РАЗВИЛКА ИЛИ: рискованная двойная серия ударов с отскоком в защиту.",
                     {"op": "double_strike", "dodge_after": True}),
        "b1_apex": ("adv_chosen_by_fate", "Баловень судьбы", "rule", "none", 0, 0, ("shooting-star", "fate"), "achievement",
                    "Натуральная 1 на твоём броске атаки в бою автоматически перебрасывается!",
                    {"op": "reroll_nat1"}),
        # Arm 2: Первопроходец
        "b2_trunk": ("adv_dungeon_eye", "Глаз бродяги", "rule", "none", 0, 0, ("torch", "lantern"), "craft",
                     "+2 к инициативе в бою и +2 к поиску тайных дверей в подземельях.",
                     {"op": "explorer_edge", "init_bonus": 2, "search_bonus": 2}),
        "b2_subL1": ("adv_loophole", "Найти лазейку", "rule", "none", 0, 0, ("door", "map"), "achievement",
                     "Обыск комнат подземелий приносит дополнительный XP и ускоряет прокачку.",
                     {"op": "loot_finder", "xp_bonus": 15}),
        "b2_subR1": ("adv_fast_march", "Лёгкий шаг", "rule", "none", 0, 0, ("wingfoot", "boots"), "ranged",
                     "+2 клетки скорости в бою (растёт с рангом).",
                     {"op": "speed_bonus", "speed": 2}),
        "b2_subL2": ("adv_improviser", "Импровизатор", "rule", "none", 0, 0, ("light-bulb", "gear"), "achievement",
                     "Ускоряет рост ранга ВСЕХ твоих умений на +35% usage XP!",
                     {"op": "mastery_accel", "pct": 35}),
        "b2_core4": ("adv_polymath", "Универсал", "rule", "none", 0, 0, ("scroll-quill", "books"), "achievement",
                     "Позволяет брать корневые умения других классов сразу со 2-го ранга!",
                     {"op": "multiclass_boost", "start_rank": 2}),
        "b2_subR2": ("adv_field_kit", "Походная аптечка", "active", "self", 1, 0, ("pouch", "herb"), "craft",
                     "Быстрая походная перевязка в бою без зелья (+6 HP, скейл от ранга).",
                     {"op": "field_heal", "heal": 6}),
        "b2_forkL": ("adv_lone_wolf", "Путь одинокого волка", "rule", "none", 0, 0, ("wolf", "moon"), "ranged",
                     "РАЗВИЛКА ИЛИ: в бою 1 на 1 ты критически бьёшь на 19–20 и сильнее держишь удар.",
                     {"op": "duel_mastery", "crit_min": 19}),
        "b2_forkR": ("adv_fellowship", "Путь братства", "active", "self", 1, 0, ("campfire", "party"), "social",
                     "РАЗВИЛКА ИЛИ: привал-клич — лечит весь отряд на 5 HP и даёт преимущество.",
                     {"op": "party_rally", "grant_adv": True, "heal": 5}),
        "b2_apex": ("adv_legend_aura", "Живая легенда", "rule", "none", 0, 0, ("laurel-crown", "legend"), "achievement",
                    "Каждые 4 твоих достижения и ситуативных скилла поднимают ВСЕ твои характеристики и скорость роста рангов!",
                    {"op": "legend_scale"}),
        # 3 Hybrid Junctions & Keystones
        "hyb_0": ("adv_hyb_brawler", "Трактирный хук", "active", "foe", 1, 0, ("gauntlet", "punch"), "combat",
                  "ГИБРИД (Стойкость + Удача): грязный удар с разворота — урон и ошеломление на 2 хода.",
                  {"op": "stagger_strike", "dice": "1d8", "stagger": 2}),
        "hyb_0_apex": ("adv_hyb_miracle", "Чудо на волоске", "trigger", "none", 1, 0, ("clover", "phoenix"), "achievement",
                       "ЛЕГЕНДА СТЫКА: раз в бой при падении ниже 35% HP восстанавливаешь 8 HP и берёшь преимущество!",
                       {"op": "second_wind", "hp_thresh": 0.35, "heal": 8, "grant_adv": True}),
        "hyb_1": ("adv_hyb_shortcut", "Тайный обход", "active", "foe", 1, 0, ("key", "footprints"), "stealth",
                  "ГИБРИД (Удача + Первопроходец): проскальзываешь за спину цели и берёшь преимущество.",
                  {"op": "shadowstep", "range": 6}),
        "hyb_1_apex": ("adv_hyb_jackpot", "Сорвать куш", "active", "self", 1, 0, ("trophy-cup", "treasure"), "achievement",
                       "ЛЕГЕНДА СТЫКА: бросок золотого блеска ошеломляет всех разумных врагов вокруг.",
                       {"op": "gold_distract", "gold": 5}),
        "hyb_2": ("adv_hyb_grit_march", "Марш сквозь боль", "active", "self", 1, 0, ("mountain", "shield"), "defense",
                  "ГИБРИД (Первопроходец + Стойкость): сбрасываешь дебаффы и восстанавливаешь 7 HP.",
                  {"op": "will_surge", "heal": 7}),
        "hyb_2_apex": ("adv_hyb_wanderer", "Бессмертный странник", "active", "self", 1, 0, ("castle", "banner"), "achievement",
                       "ЛЕГЕНДА СТЫКА: легендарный зов — +2 AC, преимущество и +5 HP всему отряду.",
                       {"op": "party_rally", "grant_adv": True, "heal": 5, "ac_bonus": 2}),
    },
}


def _build_skills() -> tuple[dict[str, SkillDef], list[SkillDef]]:
    used: set[str] = {c.icon for c in CLASSES}
    out_list: list[SkillDef] = []
    out_map: dict[str, SkillDef] = {}
    for cls in CLASSES:
        slots = _CLASS_SLOTS[cls.id]
        slot_to_id = {slot: row[0] for slot, row in slots.items()}
        for slot, row in slots.items():
            sid, name, kind, tgt, per_cb, mana, kws, cat, desc, eff = row
            x, y, branch, tier, shape, req_slots, excl_suffix = SLOT_LAYOUT[slot]
            reqs = tuple(slot_to_id[rs] for rs in req_slots)
            excl = f"{cls.id}_{excl_suffix}" if excl_suffix else None
            icon = pick_icon(kws, category=cat, exclude=used)
            used.add(icon)
            sd = SkillDef(
                id=sid,
                cls=cls.id,
                branch=branch,
                tier=tier,
                name=name,
                kind=kind,
                desc=desc,
                icon=icon,
                x=x,
                y=y,
                node_shape=shape,
                requires=reqs,
                exclusive_group=excl,
                cost_mana=mana,
                per_combat=per_cb,
                target=tgt,
                effect=dict(eff),
            )
            out_list.append(sd)
            out_map[sid] = sd
    return out_map, out_list


SKILL_BY_ID, ALL_SKILLS = _build_skills()


def class_skills(cls_id: str) -> list[SkillDef]:
    return [s for s in ALL_SKILLS if s.cls == cls_id]
