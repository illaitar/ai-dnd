"""Six deep class skill trees (108 unique, mechanically distinct skills).

Design contract:
- NO flat '+5% damage' filler nodes: every node grants a distinct active maneuver,
  reactive combat trigger, or rule-bending gameplay mechanic.
- Percentage / numeric scaling is derived solely from each learned skill's infinite rank
  (grown by using the skill in play + narrative/tactical insights).
- Every skill receives a unique, verified RPG SVG icon from the 1,800+ icon atlas.
"""

from __future__ import annotations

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
    branch: int  # 0 | 1 | 2
    tier: int  # 1..6
    name: str
    kind: str  # active | trigger | rule
    desc: str
    icon: str
    requires: tuple[str, ...] = ()
    cost_mana: int = 0
    per_combat: int = 0  # 0 = unlimited (or passive), >0 = uses per combat
    target: str = "none"  # none | foe | self | aoe
    effect: dict = field(default_factory=dict)


CLASSES: tuple[ClassDef, ...] = (
    ClassDef(
        "warrior", "Воин", "Сталь", "#c9624c", "crossed-swords",
        ("Дуэлянт", "Сокрушитель", "Командир"),
        "Мастер клинка, тарана и строя: контратаки, пробой защиты и усиление отряда.",
    ),
    ClassDef(
        "rogue", "Плут", "Тень", "#8c6bc4", "hooded-assassin",
        ("Убийца", "Ловкач", "Взломщик"),
        "Удар из тени, дымовые завесы, точные уколы, капканы и ловкие пальцы.",
    ),
    ClassDef(
        "ranger", "Следопыт", "Тропа", "#4f9d69", "bow-arrow",
        ("Снайпер", "Охотник", "Выживальщик"),
        "Пригвождающие стрелы, метка добычи, полевые перевязки и нюх на тайники.",
    ),
    ClassDef(
        "mage", "Маг", "Круг", "#4a89c7", "spell-book",
        ("Архимаг", "Стихийник", "Рунолог"),
        "Боевые руны, щиты из искр, зачарование клинка, перелив маны и кровь вместо воска.",
    ),
    ClassDef(
        "diplomat", "Дипломат", "Слово", "#d4a23f", "crown-coin",
        ("Переговорщик", "Купец", "Вдохновитель"),
        "Перемирие посреди боя, насмешки, выгодный торг, двойная игра и стальная мораль отряда.",
    ),
    ClassDef(
        "adventurer", "Авантюрист", "Воля", "#c47d43", "compass",
        ("Стойкость", "Удача", "Первопроходец"),
        "Второе дыхание на грани гибели, бросок судьбы, грязные приёмы и ускоренный рост мастерства.",
    ),
)

CLASS_BY_ID: dict[str, ClassDef] = {c.id: c for c in CLASSES}

# Raw skill specs: (id, cls, branch, tier, name, kind, target, per_combat, cost_mana, requires, icon_kws, cat, desc, effect)
_RAW_SKILLS: list[tuple] = [
    # ───────────────────────────── WARRIOR ─────────────────────────────
    # Branch 0: Дуэлянт
    ("war_riposte", "warrior", 0, 1, "Рипост", "trigger", "none", 0, 0, (),
     ("parry", "duel", "rapier"), "combat",
     "Когда враг вплотную промахивается по тебе, ты мгновенно отвечаешь встречным уколом (сила растёт с рангом).",
     {"op": "riposte", "dice": "1d4"}),
    ("war_feint_cut", "warrior", 0, 2, "Обманный росчерк", "rule", "none", 0, 0, ("war_riposte",),
     ("sword-clash", "sabre", "slash"), "combat",
     "Удачный «Финт» сразу наносит лёгкий режущий урон и продлевает ошеломление цели (урон растёт с рангом).",
     {"op": "feint_damage", "dice": "1d4"}),
    ("war_disarm_strike", "warrior", 0, 3, "Выбивающий удар", "active", "foe", 1, 0, ("war_feint_cut",),
     ("drop-weapon", "broken-sword", "sword"), "combat",
     "Точный удар по рукам: наносит урон и на 2 хода сбивает врагу замах (staggered), урон скейлится от ранга.",
     {"op": "stagger_strike", "dice": "1d6", "stagger": 2}),
    ("war_blood_tempo", "warrior", 0, 4, "Ритм схватки", "trigger", "none", 0, 0, ("war_disarm_strike",),
     ("bloody-sword", "fencing", "tempo"), "combat",
     "Попадание по цели в 2 раундах подряд даёт тебе бесплатное преимущество на следующий удар (урон растёт с рангом).",
     {"op": "combo_adv", "bonus_dmg": 2}),
    ("war_blade_dance", "warrior", 0, 5, "Танец клинков", "active", "foe", 1, 0, ("war_blood_tempo",),
     ("crossed-sabres", "spinning-sword", "duel"), "combat",
     "Молниеносная серия из двух быстрых ударов по одной цели с последующим уклонением.",
     {"op": "double_strike", "dodge_after": True}),
    ("war_duel_master", "warrior", 0, 6, "Мастер поединка", "rule", "none", 0, 0, ("war_blade_dance", "war_execution"),
     ("crowned-skull", "champion", "laurel"), "combat",
     "В бою один на один против цели без соседних врагов ты критически бьёшь на 19–20 и рипост бьёт полным оружием.",
     {"op": "duel_mastery", "crit_min": 19}),

    # Branch 1: Сокрушитель
    ("war_wall_slam", "warrior", 1, 1, "Таран об стену", "rule", "none", 0, 0, (),
     ("ram", "battering-ram", "impact"), "combat",
     "Твой «Толчок» отбрасывает врага на 2 клетки; удар о стену или преграду наносит сокрушительный урон (скейл от ранга).",
     {"op": "shove_slam", "push": 2, "dice": "1d6"}),
    ("war_cleave", "warrior", 1, 2, "Вихрь стали", "active", "aoe", 1, 0, ("war_wall_slam",),
     ("whirlwind", "spinning-blades", "axe"), "combat",
     "Размашистый круговой удар, задевающий всех врагов вокруг тебя в ближнем бою (урон растёт от ранга).",
     {"op": "cleave_aoe", "dmg_mult": 0.9}),
    ("war_sunder", "warrior", 1, 3, "Раскол брони", "active", "foe", 1, 0, ("war_cleave",),
     ("cracked-shield", "broken-shield", "hammer"), "combat",
     "Удар, ломающий строй врага: наносит урон и навсегда снижает AC цели в этом бою (на 2 + рост от ранга).",
     {"op": "sunder_ac", "ac_drop": 2}),
    ("war_execution", "warrior", 1, 4, "Казнь", "active", "foe", 1, 0, ("war_sunder",),
     ("guillotine", "executioner", "cleaver"), "combat",
     "Добивающий удар по раненому (<45% HP) или ошеломлённому врагу с двойным бонусом урона; убийство возвращает действие!",
     {"op": "execute", "hp_thresh": 0.45, "refund_on_kill": True}),
    ("war_quake_step", "warrior", 1, 5, "Топот титана", "active", "aoe", 1, 0, ("war_execution",),
     ("stomp", "earthquake", "hammer-drop"), "combat",
     "Удар в пол: все враги в радиусе 2 клеток отлетают на шаг и получают ошеломление (staggered).",
     {"op": "quake_stagger", "radius": 2}),
    ("war_juggernaut", "warrior", 1, 6, "Несокрушимый", "rule", "none", 0, 0, ("war_quake_step", "war_hold_line"),
     ("juggernaut", "spiked-armor", "titan"), "defense",
     "Тяжёлый удар («Мощный») теряет штраф −2 к попаданию и пробивает сопротивления физическому урону.",
     {"op": "heavy_no_penalty", "ignore_phys_resist": True}),

    # Branch 2: Командир
    ("war_shield_wall", "warrior", 2, 1, "Стена щитов", "active", "self", 1, 0, (),
     ("shield-wall", "bulwark", "tower-shield"), "defense",
     "Встаёшь в стойку бастиона: уходишь в защиту и даёшь себе и соседним спутникам бонус к AC до след. хода.",
     {"op": "shield_wall", "ac_bonus": 2}),
    ("war_battle_cry", "warrior", 2, 2, "Боевой клич", "active", "self", 1, 0, ("war_shield_wall",),
     ("war-cry", "shout", "horn"), "combat",
     "Рёв командира снимает страх со всех спутников и даёт им преимущество (advantage) на следующий удар.",
     {"op": "party_rally", "grant_adv": True}),
    ("war_flank_order", "warrior", 2, 3, "Охват с фланга", "rule", "none", 0, 0, ("war_battle_cry",),
     ("tactics", "pincer", "flank"), "combat",
     "Когда ты или спутник бьёте врага с фланга, атака дополнительно наносит +1d4 тактического урона (растёт с рангом).",
     {"op": "flank_damage", "dice": "1d4"}),
    ("war_hold_line", "warrior", 2, 4, "Держать строй", "trigger", "none", 0, 0, ("war_flank_order",),
     ("phalanx", "shield-echoes", "bastion"), "defense",
     "Если враг бьёт спутника рядом с тобой, ты принимаешь половину удара на себя и ошеломляешь нападавшего.",
     {"op": "guard_ally", "share": 0.5}),
    ("war_brotherhood", "warrior", 2, 5, "Плечом к плечу", "rule", "none", 0, 0, ("war_hold_line",),
     ("allies", "brotherhood", "banner"), "social",
     "Боевые спутники получают твоё вдохновение в бою: их максимальный HP и точность растут с рангом этого умения.",
     {"op": "companion_aura", "hp_bonus": 4, "hit_bonus": 1}),
    ("war_banner_lord", "warrior", 2, 6, "Знамя победы", "active", "self", 1, 0, ("war_brotherhood", "war_blade_dance"),
     ("standard", "war-banner", "flag"), "combat",
     "Воодушевляешь весь отряд: мгновенное лечение всех союзников и снятие ошеломления/страха (хил растёт с рангом).",
     {"op": "party_heal", "heal": 5}),

    # ───────────────────────────── ROGUE ─────────────────────────────
    # Branch 0: Убийца
    ("rog_cheap_shot", "rogue", 0, 1, "Подлый выпад", "active", "foe", 1, 0, (),
     ("backstab", "dagger-rose", "stiletto"), "stealth",
     "Коварный удар по ошеломлённому или фланкированному врагу: +2d6 скрытого урона (растёт с рангом).",
     {"op": "sneak_attack", "dice": "2d6"}),
    ("rog_hamstring", "rogue", 0, 2, "Подрез сухожилий", "active", "foe", 1, 0, ("rog_cheap_shot",),
     ("bleeding-wound", "curved-knife", "knife"), "stealth",
     "Режущий удар по ногам: урон, ошеломление на 2 хода и обрезание скорости врага вдвое.",
     {"op": "cripple_strike", "stagger": 2}),
    ("rog_venom_edge", "rogue", 0, 3, "Ядовитое лезвие", "active", "self", 1, 0, ("rog_hamstring",),
     ("poison-bottle", "dripping-blade", "venom"), "stealth",
     "Смазываешь клинок ядом на весь бой: каждая атака добавляет ядовитый урон (растёт от ранга).",
     {"op": "coat_weapon", "elem": "poison", "ru": "яд", "amount": 3}),
    ("rog_coup_de_grace", "rogue", 0, 4, "Удар милосердия", "rule", "none", 0, 0, ("rog_venom_edge",),
     ("skull-dagger", "assassination", "reaper"), "stealth",
     "Твои удары по ошеломлённому врагу всегда получают критический порог 18–20.",
     {"op": "stagger_crit", "crit_min": 18}),
    ("rog_shadowstep", "rogue", 0, 5, "Шаг из тени", "active", "foe", 1, 0, ("rog_coup_de_grace",),
     ("shadow-follower", "teleport", "cloak-dagger"), "stealth",
     "Мгновенно переносишься за спину цели в пределах 6 клеток и получаешь преимущество на удар.",
     {"op": "shadowstep", "range": 6}),
    ("rog_silent_reaper", "rogue", 0, 6, "Тихий жнец", "trigger", "none", 0, 0, ("rog_shadowstep", "rog_phantom_stride"),
     ("grim-reaper", "hooded-figure", "scythe"), "stealth",
     "Убив врага в бою, ты тут же уходишь в тень (уклонение + преимущество на следующий удар).",
     {"op": "kill_vanish"}),

    # Branch 1: Ловкач
    ("rog_smoke_veil", "rogue", 1, 1, "Дымовая завеса", "active", "self", 1, 0, (),
     ("smoke-bomb", "cloud", "fog"), "stealth",
     "Бросаешь дым под ноги: получаешь защиту (dodge) и ошеломляешь всех врагов вплотную к тебе.",
     {"op": "smoke_bomb", "radius": 1}),
    ("rog_slip_away", "rogue", 1, 2, "Ускользающий шаг", "rule", "none", 0, 0, ("rog_smoke_veil",),
     ("sprint", "footsteps", "boots"), "stealth",
     "Бегство из боя больше не требует стоять у самого края арены (достаточно 2 клеток от края), +1 к скорости.",
     {"op": "easy_flee", "speed_bonus": 1}),
    ("rog_acrobat_roll", "rogue", 1, 3, "Акробатический перекат", "active", "self", 1, 0, ("rog_slip_away",),
     ("acrobatic", "leap", "dodge"), "stealth",
     "Резкий кувырок: сбрасывает ошеломление/путы, восстанавливает половину шага и даёт +2 AC до след. хода.",
     {"op": "tumble_free", "ac_bonus": 2}),
    ("rog_counter_dodge", "rogue", 1, 4, "Укол в пустоту", "trigger", "none", 0, 0, ("rog_acrobat_roll",),
     ("evasion", "wind-slap", "agility"), "stealth",
     "Пока ты в защите (dodge), любой промах врага даёт тебе преимущество (advantage) на следующий ход.",
     {"op": "dodge_counter"}),
    ("rog_phantom_stride", "rogue", 1, 5, "Призрачный бег", "rule", "none", 0, 0, ("rog_counter_dodge",),
     ("ghost", "winged-foot", "dash"), "stealth",
     "В первом раунде любого боя ты ходишь с +4 к инициативе и получаешь +2 клетки шага.",
     {"op": "ambush_init", "init_bonus": 4, "first_speed": 2}),
    ("rog_untouchable", "rogue", 1, 6, "Неуловимый", "rule", "none", 0, 0, ("rog_phantom_stride", "rog_master_thief"),
     ("mirage", "feathered-wing", "shadow"), "stealth",
     "Первый удар по тебе в каждом бою гарантированно скользит мимо, а твой уклон усиливается с рангом.",
     {"op": "first_hit_miss"}),

    # Branch 2: Взломщик
    ("rog_trap_sense", "rogue", 2, 1, "Чутьё капканов", "rule", "none", 0, 0, (),
     ("bear-trap", "spiked-pit", "trap"), "stealth",
     "Спасброски против ловушек в подземельях идут с преимуществом, а обезвреженная ловушка приносит XP.",
     {"op": "trap_mastery", "save_bonus": 3}),
    ("rog_quick_fingers", "rogue", 2, 2, "Ловкие пальцы", "rule", "none", 0, 0, ("rog_trap_sense",),
     ("pickpocket", "grab", "hand"), "stealth",
     "Снижает сложность карманных краж и скрытного проникновения в служебные комнаты (растёт с рангом).",
     {"op": "stealth_bonus", "dc_cut": 3}),
    ("rog_skeleton_key", "rogue", 2, 3, "Отмычка мастера", "rule", "none", 0, 0, ("rog_quick_fingers",),
     ("skeleton-key", "lockpicks", "key"), "stealth",
     "Позволяет открывать запертые сундуки и двери подземелий броском ловкости даже без ключа.",
     {"op": "lockpick_bypass", "dc": 13}),
    ("rog_combat_pilfer", "rogue", 2, 4, "Срезать кошель в бою", "active", "foe", 1, 0, ("rog_skeleton_key",),
     ("coinflip", "pouch", "cut-purse"), "stealth",
     "Ловкий выпад против разумного врага: ошеломляет его и вытягивает монеты прямо во время схватки.",
     {"op": "combat_steal", "gold_base": 4}),
    ("rog_black_market", "rogue", 2, 5, "Свой человек в тени", "rule", "none", 0, 0, ("rog_combat_pilfer",),
     ("hood", "black-flag", "scales"), "social",
     "Скупают твои трофеи дороже, а стража начисляет меньше розыска за мелкие проступки (скейл от ранга).",
     {"op": "fence_bonus", "sell_mult": 1.18}),
    ("rog_master_thief", "rogue", 2, 6, "Король теней", "rule", "none", 0, 0, ("rog_black_market", "rog_shadowstep"),
     ("crowned-heart", "night-sky", "mask"), "stealth",
     "В каждом обысканном сундуке или комнате данжа находишь дополнительную заначку монет (растёт с рангом).",
     {"op": "bonus_loot_gold", "gold": 5}),

    # ───────────────────────────── RANGER ─────────────────────────────
    # Branch 0: Снайпер
    ("rng_pinning_shot", "ranger", 0, 1, "Пригвождающий выстрел", "active", "foe", 1, 0, (),
     ("arrow-cluster", "pierced-body", "arrow"), "ranged",
     "Прицельный выстрел (или бросок) пригвождает цель на месте: наносит урон и связывает (bound) на 1 ход.",
     {"op": "pin_shot", "bound": 1}),
    ("rng_running_aim", "ranger", 0, 2, "Прицел на бегу", "rule", "none", 0, 0, ("rng_pinning_shot",),
     ("bullseye", "archery-target", "aim"), "ranged",
     "«Прицел» (aim) больше не требует стоять на месте — можно сместиться и всё равно взять цель на мушку.",
     {"op": "mobile_aim"}),
    ("rng_pierce_arrow", "ranger", 0, 3, "Бронебойная стрела", "active", "foe", 1, 0, ("rng_running_aim",),
     ("broadhead-arrow", "piercing", "crossbow"), "ranged",
     "Выстрел с +3 к попаданию, игнорирующий сопротивления к колющему урону (бонус растёт с рангом).",
     {"op": "piercing_shot", "hit_bonus": 3, "dmg_bonus": 3}),
    ("rng_volley", "ranger", 0, 4, "Град стрел", "active", "aoe", 1, 0, ("rng_pierce_arrow",),
     ("arrow-flights", "arrows", "rain"), "ranged",
     "Быстрый залп сразу по 3 ближайшим врагам в пределах дальности твоего оружия (урон растёт с рангом).",
     {"op": "ranged_volley", "max_targets": 3}),
    ("rng_headshot", "ranger", 0, 5, "Выстрел меж глаз", "rule", "none", 0, 0, ("rng_volley",),
     ("skull-target", "crosshair", "sniper"), "ranged",
     "Выстрел под «Прицелом» критически попадает на 18–20 и ошеломляет цель.",
     {"op": "aim_crit", "crit_min": 18}),
    ("rng_deadeye", "ranger", 0, 6, "Орлиный глаз", "rule", "none", 0, 0, ("rng_headshot", "rng_apex_predator"),
     ("eagle-emblem", "hawk", "eye"), "ranged",
     "Стрельба вплотную больше не даёт помехи, а дальность дальнобойного оружия растёт с рангом.",
     {"op": "point_blank_master", "range_bonus": 3}),

    # Branch 1: Охотник
    ("rng_hunters_mark", "ranger", 1, 1, "Метка добычи", "active", "foe", 1, 0, (),
     ("paw-print", "tracking", "wolf-head"), "ranged",
     "Помечаешь врага: он получает ошеломление, а ты и спутники бьёте по нему с бонусом урона (растёт с рангом).",
     {"op": "mark_prey", "dmg_bonus": 2}),
    ("rng_beast_lore", "ranger", 1, 2, "Знаток тварей", "rule", "none", 0, 0, ("rng_hunters_mark",),
     ("wolf-howl", "bestiary", "fangs"), "creatures",
     "Против неразумных зверей и чудищ твои атаки получают +2 к попаданию и +2 к урону (растёт с рангом).",
     {"op": "monster_slayer", "hit_bonus": 2, "dmg_bonus": 2}),
    ("rng_snare_trap", "ranger", 1, 3, "Охотничий силок", "active", "foe", 1, 0, ("rng_beast_lore",),
     ("net", "snare", "rope-coil"), "ranged",
     "Швыряешь петлю/сеть в врага в пределах 4 клеток: связывает цель (bound) на 1 ход без траты стрел.",
     {"op": "snare_foe", "range": 4, "bound": 1}),
    ("rng_stalk_ambush", "ranger", 1, 4, "Засада следопыта", "rule", "none", 0, 0, ("rng_snare_trap",),
     ("forest", "camouflage", "stalk"), "ranged",
     "Твоя первая атака в каждом бою всегда идёт с преимуществом (advantage) и дополнительным уроном.",
     {"op": "first_strike_adv", "dmg_bonus": 3}),
    ("rng_trophy_sense", "ranger", 1, 5, "Охотничьи трофеи", "rule", "none", 0, 0, ("rng_stalk_ambush",),
     ("trophy-cup", "antlers", "stag"), "ranged",
     "Зачистка логова или комнаты с монстрами приносит дополнительное золото с трофеев (растёт с рангом).",
     {"op": "trophy_gold", "pct": 30}),
    ("rng_apex_predator", "ranger", 1, 6, "Вершина цепи", "trigger", "none", 0, 0, ("rng_trophy_sense", "rng_wild_heart"),
     ("lion", "claw-slashes", "predator"), "creatures",
     "Убив помеченного или раненого врага, ты восстанавливаешь 3 HP и получаешь преимущество на следующий удар.",
     {"op": "predator_feast", "heal": 3}),

    # Branch 2: Выживальщик
    ("rng_field_bandage", "ranger", 2, 1, "Полевая перевязка", "active", "self", 1, 0, (),
     ("bandages", "first-aid", "medical-pack"), "craft",
     "Быстро перевязываешь раны прямо в бою без траты зелья: восстанавливает 5 HP (растёт с рангом).",
     {"op": "field_heal", "heal": 5}),
    ("rng_herbal_boost", "ranger", 2, 2, "Сила трав", "rule", "none", 0, 0, ("rng_field_bandage",),
     ("herbs-bundle", "leaf", "mortar"), "craft",
     "Все целебные отвары и зелья в бою и вне боя лечат дополнительно +3 HP (усиливается с рангом).",
     {"op": "potion_boost", "bonus_heal": 3}),
    ("rng_camp_recovery", "ranger", 2, 3, "Привал на тропе", "rule", "none", 0, 0, ("rng_herbal_boost",),
     ("campfire", "tent", "moon"), "ranged",
     "Выход из комнаты подземелья без получения урона восстанавливает 2 HP (растёт с рангом).",
     {"op": "clean_room_heal", "heal": 2}),
    ("rng_secret_nose", "ranger", 2, 4, "Нюх на тайники", "rule", "none", 0, 0, ("rng_camp_recovery",),
     ("magnifying-glass", "secret-door", "footprints"), "ranged",
     "При обыске в подземельях получаешь +4 к броску Восприятия на поиск тайных дверей и кладов.",
     {"op": "dungeon_search_bonus", "bonus": 4}),
    ("rng_iron_lungs", "ranger", 2, 5, "Закалка тропы", "rule", "none", 0, 0, ("rng_secret_nose",),
     ("heart-beats", "lungs", "mountain"), "ranged",
     "Увеличивает максимальный запас здоровья (+4 HP + рост от ранга) и даёт сопротивление ядам.",
     {"op": "max_hp_bonus", "hp": 4, "resist": "poison"}),
    ("rng_wild_heart", "ranger", 2, 6, "Сердце чащи", "active", "self", 1, 0, ("rng_iron_lungs", "rng_deadeye"),
     ("stag-head", "oak", "spirit"), "ranged",
     "Зов дикой силы: восстанавливает HP тебе и всем спутникам и снимает с вас усталость/ошеломление.",
     {"op": "party_heal", "heal": 6}),

    # ───────────────────────────── MAGE ─────────────────────────────
    # Branch 0: Архимаг
    ("mag_rune_bolt", "mage", 0, 1, "Разряд руны", "active", "foe", 0, 4, (),
     ("magic-missile", "arcane-bolt", "lightning-bolt"), "magic",
     "Мгновенный рунный импульс на 8 клеток за 4 маны: игнорирует броню (AC) и бьёт чистой силой (скейл от ранга и INT).",
     {"op": "arcane_bolt", "dice": "1d8", "range": 8}),
    ("mag_spark_ward", "mage", 0, 2, "Щит из искр", "active", "self", 1, 5, ("mag_rune_bolt",),
     ("magic-shield", "force-field", "ward"), "magic",
     "Тратит 5 маны: даёт +3 AC и защиту (dodge), а враг в ближнем бою получает ответный ожог искрой.",
     {"op": "spark_ward", "ac_bonus": 3, "thorns": 3}),
    ("mag_steady_candle", "mage", 0, 3, "Ровное пламя свечи", "rule", "none", 0, 0, ("mag_spark_ward",),
     ("candle-flame", "candle", "lantern"), "magic",
     "Свеча при рисовании круга чар тает на 35% медленнее, а запас маны растёт с рангом.",
     {"op": "mana_cap_bonus", "mana": 8, "candle_slow": 0.35}),
    ("mag_mana_siphon", "mage", 0, 4, "Перелив эфира", "trigger", "none", 0, 0, ("mag_steady_candle",),
     ("mana", "vortex", "swirl"), "magic",
     "Каждый поверженный враг или удачный «Разряд» возвращает часть затраченной маны (растёт с рангом).",
     {"op": "mana_on_kill", "mana": 5}),
    ("mag_echo_circle", "mage", 0, 5, "Эхо закона", "rule", "none", 0, 0, ("mag_mana_siphon",),
     ("rune-stone", "pentagram", "circle"), "magic",
     "Мастерские круги из твоего гримуара наносят/лечат больше силы пропорционально рангу этого умения.",
     {"op": "grimoire_amp", "power_bonus": 1}),
    ("mag_archmage", "mage", 0, 6, "Архимаг", "active", "aoe", 1, 8, ("mag_echo_circle", "mag_cataclysm"),
     ("wizard-staff", "crown-magic", "star-swirl"), "magic",
     "Тайная волна за 8 маны: поражает всех врагов в радиусе 4 клеток и ошеломляет их (урон растёт с рангом).",
     {"op": "arcane_nova", "dice": "2d6", "radius": 4}),

    # Branch 1: Стихийник
    ("mag_flame_blade", "mage", 1, 1, "Клинок огня", "active", "self", 1, 4, (),
     ("flaming-sword", "fire-blade", "flame"), "magic",
     "За 4 маны воспламеняет твоё оружие на весь бой: каждая атака добавляет огненный урон (растёт с рангом).",
     {"op": "coat_weapon", "elem": "fire", "ru": "огонь", "amount": 3}),
    ("mag_frost_bind", "mage", 1, 2, "Ледяные оковы", "active", "foe", 1, 5, ("mag_flame_blade",),
     ("ice-bolt", "snowflake", "frozen"), "magic",
     "За 5 маны сковывает врага инеем на 6 клеток: урон холодом и примораживание (bound) на 1 ход.",
     {"op": "frost_bind", "dice": "1d6", "range": 6, "bound": 1}),
    ("mag_chain_arc", "mage", 1, 3, "Цепная искра", "active", "aoe", 1, 6, ("mag_frost_bind",),
     ("lightning-branches", "electric", "thunder"), "magic",
     "За 6 маны молния перескакивает по 2–3 ближайшим врагам, нанося урон молнией (растёт от ранга).",
     {"op": "chain_lightning", "dice": "1d8", "targets": 3}),
    ("mag_elemental_surge", "mage", 1, 4, "Резонанс стихий", "rule", "none", 0, 0, ("mag_chain_arc",),
     ("fire-ice", "elements", "orb"), "magic",
     "Любой стихийный урон твоего оружия (on_hit) усиливается от ранга и пробивает сопротивления.",
     {"op": "elem_boost", "bonus": 2}),
    ("mag_storm_step", "mage", 1, 5, "Шаг грозы", "active", "foe", 1, 5, ("mag_elemental_surge",),
     ("lightning-storm", "tornado", "wind"), "magic",
     "За 5 маны вспышкой переносишься к цели, ошеломляя всех врагов вокруг точки прибытия.",
     {"op": "storm_blink", "range": 6}),
    ("mag_cataclysm", "mage", 1, 6, "Катаклизм", "active", "aoe", 1, 10, ("mag_storm_step", "mag_philosopher"),
     ("meteor-impact", "volcano", "inferno"), "magic",
     "Огненно-грозовой шквал за 10 маны по всем врагам на арене (урон масштабируется бесконечно от ранга).",
     {"op": "cataclysm_aoe", "dice": "2d8"}),

    # Branch 2: Рунолог-алхимик
    ("mag_blood_ink", "mage", 2, 1, "Кровь вместо воска", "rule", "none", 0, 0, (),
     ("blood-drop", "quill-ink", "scroll"), "magic",
     "Когда мана заканчивается при выбросе чар, можешь гасить усталость мягче, а реген маны ускоряется.",
     {"op": "fatigue_damp", "mana_regen": 1.3}),
    ("mag_alchemical_spark", "mage", 2, 2, "Искра алхимика", "rule", "none", 0, 0, ("mag_blood_ink",),
     ("cauldron", "alembic", "potion"), "craft",
     "При крафте и комбинировании предметов в сумке получаешь бонус мастерства (+3 + рост от ранга).",
     {"op": "craft_bonus", "bonus": 3}),
    ("mag_charge_brew", "mage", 2, 3, "Эликсир эфира", "active", "self", 1, 0, ("mag_alchemical_spark",),
     ("mana-potion", "flask", "elixir"), "craft",
     "Раз в бой выжимаешь резерв эфира из амулетов: восстанавливаешь 8 маны (растёт с рангом).",
     {"op": "restore_mana", "mana": 8}),
    ("mag_glyph_sight", "mage", 2, 4, "Зрение глифов", "rule", "none", 0, 0, ("mag_charge_brew",),
     ("third-eye", "crystal-ball", "eye"), "magic",
     "При осмотре предметов и тайн сразу раскрываешь скрытые свойства и получаешь +2 к проверкам INT/WIS.",
     {"op": "inspect_master", "stat_bonus": 2}),
    ("mag_living_enchant", "mage", 2, 5, "Живая руна", "rule", "none", 0, 0, ("mag_glyph_sight",),
     ("enchant", "gem-pendant", "crystal"), "magic",
     "Зачарованные тобой вещи получают дополнительные заряды, а урон зачарований растёт с рангом.",
     {"op": "enchant_amp", "charges": 2}),
    ("mag_philosopher", "mage", 2, 6, "Философский камень", "rule", "none", 0, 0, ("mag_living_enchant", "mag_archmage"),
     ("philosopher", "diamond", "sun"), "magic",
     "Использование зелья в бою одновременно восстанавливает ману и снимает ошеломление.",
     {"op": "omni_potion", "mana_gain": 6}),

    # ───────────────────────────── DIPLOMAT ─────────────────────────────
    # Branch 0: Переговорщик
    ("dip_silver_truce", "diplomat", 0, 1, "Слово перемирия", "active", "self", 1, 0, (),
     ("handshake", "peace", "scroll-unfurled"), "social",
     "Усиленные переговоры (parley) прямо в бою: снижают DC на 3 (+ рост от ранга) даже против свежих врагов.",
     {"op": "silver_parley", "dc_cut": 3}),
    ("dip_mockery", "diplomat", 0, 2, "Едкая насмешка", "active", "foe", 0, 0, ("dip_silver_truce",),
     ("jester-hat", "theater-curtains", "mouth"), "social",
     "Бросок CHA против WIS разумного врага: наносит психический урон и ошеломляет цель (staggered).",
     {"op": "vicious_mockery", "dice": "1d6"}),
    ("dip_calm_room", "diplomat", 0, 3, "Остудить пыл", "active", "aoe", 1, 0, ("dip_mockery",),
     ("scales", "dove", "harp"), "social",
     "Властный окрик гасит ярость: накладывает ошеломление на всех разумных врагов и снимает напряжение в зале.",
     {"op": "calm_foes"}),
    ("dip_ransom_art", "diplomat", 0, 4, "Искусство откупа", "rule", "none", 0, 0, ("dip_calm_room",),
     ("gold-bar", "coins", "purse"), "social",
     "Каждая монета, предложенная в переговорах (`parley`), снижает DC вдвое сильнее, а при победе словом ты получаешь бонус XP.",
     {"op": "bribe_double", "xp_bonus": 25}),
    ("dip_turncoat", "diplomat", 0, 5, "Посеять раздор", "active", "foe", 1, 0, ("dip_ransom_art",),
     ("two-shadows", "masks", "whisper"), "social",
     "Шёпот сомнения (CHA vs WIS): заставляет разумного врага в ужасе отступить (`afraid` на 2 хода).",
     {"op": "sow_fear", "afraid": 2}),
    ("dip_voice_of_peace", "diplomat", 0, 6, "Голос перемирия", "rule", "none", 0, 0, ("dip_turncoat", "dip_living_myth"),
     ("crown", "laurels", "angel"), "social",
     "«Переговоры» (`parley`) всегда идут с преимуществом и могут склонить к миру даже численно превосходящую банду.",
     {"op": "parley_master", "dc_cut": 4}),

    # Branch 1: Купец
    ("dip_sharp_bargain", "diplomat", 1, 1, "Острый торг", "rule", "none", 0, 0, (),
     ("coins", "trade", "merchant"), "social",
     "Торговцы продают тебе товары дешевле и скупают дороже пропорционально рангу этого умения.",
     {"op": "trade_edge", "pct": 12}),
    ("dip_hire_discount", "diplomat", 1, 2, "Честный пай", "rule", "none", 0, 0, ("dip_sharp_bargain",),
     ("contract", "quill", "seal"), "social",
     "Аванс при найме спутников ниже, а их доля с добычи уменьшается пропорционально рангу.",
     {"op": "party_discount", "fee_cut": 3, "share_cut": 5}),
    ("dip_appraiser_eye", "diplomat", 1, 3, "Глаз оценщика", "rule", "none", 0, 0, ("dip_hire_discount",),
     ("gem", "magnifying-glass", "jewel"), "social",
     "Осмотр предметов всегда раскрывает истинную цену и скрытые свойства, даже без профильного мастера.",
     {"op": "appraise_master"}),
    ("dip_patronage", "diplomat", 1, 4, "Покровитель", "rule", "none", 0, 0, ("dip_appraiser_eye",),
     ("throne", "noble", "chalice"), "social",
     "Награды по личным контрактам и заказам гильдии приносят дополнительную премию монетами (растёт с рангом).",
     {"op": "contract_bonus", "pct": 20}),
    ("dip_bribe_master", "diplomat", 1, 5, "Смазать колёса", "rule", "none", 0, 0, ("dip_patronage",),
     ("chest", "gold-stack", "bag"), "social",
     "Штрафы стражи и чёрная метка гильдии обходятся вдвое дешевле.",
     {"op": "fine_halved"}),
    ("dip_guild_mogul", "diplomat", 1, 6, "Магнат тракта", "active", "self", 1, 0, ("dip_bribe_master", "dip_voice_of_peace"),
     ("treasure-map", "crown-coin", "king"), "social",
     "Швыряешь горсть звенящего золота (5 зм) под ноги разумным врагам — все они на ход ошеломлены жадностью.",
     {"op": "gold_distract", "gold": 5}),

    # Branch 2: Вдохновитель
    ("dip_rally_verse", "diplomat", 2, 1, "Куплет отваги", "active", "self", 1, 0, (),
     ("lute", "lyre", "music"), "social",
     "Бодрый мотив лечит немного HP всему отряду и даёт ближайшему спутнику преимущество (advantage).",
     {"op": "bard_rally", "heal": 3}),
    ("dip_leader_aura", "diplomat", 2, 2, "Слово вожака", "rule", "none", 0, 0, ("dip_rally_verse",),
     ("flag", "banner", "heart"), "social",
     "Пока ты на ногах, даже трусливые спутники не бегут по морали и держат строй до конца.",
     {"op": "no_companion_flee"}),
    ("dip_storyteller", "diplomat", 2, 3, "Сказитель", "rule", "none", 0, 0, ("dip_leader_aura",),
     ("book-cover", "tome", "song"), "social",
     "Дружелюбные беседы в таверне и городе быстрее поднимают тепло/доверие, а вдохновение длится вдвое дольше.",
     {"op": "social_warmth", "aff_mult": 1.35}),
    ("dip_oathkeeper", "diplomat", 2, 4, "Верный слову", "rule", "none", 0, 0, ("dip_storyteller",),
     ("oath", "scroll", "ring"), "social",
     "Закрытые обещания и помощь горожанам сильнее поднимают карму и удачу.",
     {"op": "karma_boost", "mult": 1.5}),
    ("dip_double_game", "diplomat", 2, 5, "Двойное дно", "rule", "none", 0, 0, ("dip_oathkeeper",),
     ("chess", "mask", "dagger"), "social",
     "Когда ты предупреждаешь цель заказа (`contract_warn`), получаешь удвоенную благодарность, опыт и инсайт.",
     {"op": "twist_master", "xp_bonus": 40}),
    ("dip_living_myth", "diplomat", 2, 6, "Живой миф", "active", "self", 1, 0, ("dip_double_game", "dip_turncoat"),
     ("sunbeams", "harp", "phoenix"), "social",
     "Вдохновляющая речь даёт всему отряду (включая тебя) преимущество на удары и +2 AC до след. хода.",
     {"op": "mythic_aura", "ac_bonus": 2}),

    # ───────────────────────────── ADVENTURER ─────────────────────────────
    # Branch 0: Стойкость
    ("adv_second_wind", "adventurer", 0, 1, "Второе дыхание", "trigger", "none", 1, 0, (),
     ("heart-plus", "healing", "breath"), "achievement",
     "Раз в бой, когда твой HP падает ниже 35%, ты стискиваешь зубы и мгновенно восстанавливаешь 6 HP (растёт с рангом).",
     {"op": "second_wind", "hp_thresh": 0.35, "heal": 6}),
    ("adv_grit_teeth", "adventurer", 0, 2, "Стиснув зубы", "rule", "none", 0, 0, ("adv_second_wind",),
     ("iron-mask", "shield", "fist"), "defense",
     "Пока твой HP ниже половины, каждый твой удар получает дополнительный урон от отчаяния (растёт с рангом).",
     {"op": "bloodied_fury", "dmg_bonus": 3}),
    ("adv_tavern_tough", "adventurer", 0, 3, "Закалённый в трактирах", "rule", "none", 0, 0, ("adv_grit_teeth",),
     ("beer-stein", "mug", "tavern"), "social",
     "Увеличивает максимальный HP (+5 + рост от ранга), а отдых и трактирная еда лечат полностью.",
     {"op": "max_hp_bonus", "hp": 5}),
    ("adv_diehard", "adventurer", 0, 4, "Не сегодня", "trigger", "none", 1, 0, ("adv_tavern_tough",),
     ("skull-shield", "phoenix", "heart"), "defense",
     "Раз в бой смертельный удар оставляет тебя в живых с 1 HP вместо гибели и ошеломляет врага!",
     {"op": "cheat_death"}),
    ("adv_unbroken", "adventurer", 0, 5, "Несломленный", "rule", "none", 0, 0, ("adv_diehard",),
     ("broken-chain", "anvil", "pillar"), "defense",
     "Снимает штраф от ошеломления (`staggered`) на твои атаки и снижает получаемую усталость.",
     {"op": "ignore_stagger"}),
    ("adv_immortal_will", "adventurer", 0, 6, "Железная воля", "active", "self", 1, 0, ("adv_unbroken", "adv_chosen_by_fate"),
     ("angel-wings", "crown", "sun"), "achievement",
     "Всплеск воли: восстанавливает 10 HP (скейл от ранга), снимает все дебаффы и даёт защиту.",
     {"op": "will_surge", "heal": 10}),

    # Branch 1: Удача
    ("adv_fate_roll", "adventurer", 1, 1, "Бросок судьбы", "active", "self", 1, 0, (),
     ("d20", "dice", "clover"), "achievement",
     "Переламываешь ход удачи: мгновенно получаешь преимущество (advantage) и снимаешь ошеломление/страх.",
     {"op": "fate_adv"}),
    ("adv_dirty_trick", "adventurer", 1, 2, "Грязный приём", "active", "foe", 1, 0, ("adv_fate_roll",),
     ("sand", "pocket", "eye-slash"), "combat",
     "Песок в глаза или удар под колено в ближнем бою: гарантированное ошеломление на 2 хода и урон.",
     {"op": "dirty_trick", "dice": "1d4", "stagger": 2}),
    ("adv_gamblers_crit", "adventurer", 1, 3, "Ставка ва-банк", "rule", "none", 0, 0, ("adv_dirty_trick",),
     ("ace", "cards", "dice"), "achievement",
     "Любой твой критический удар в бою дополнительно восстанавливает 3 HP и даёт +15 XP мастерства скиллу.",
     {"op": "crit_boon", "heal": 3}),
    ("adv_lucky_dodge", "adventurer", 1, 4, "Везение дурака", "trigger", "none", 1, 0, ("adv_gamblers_crit",),
     ("horseshoe", "clover", "spark"), "achievement",
     "Раз в бой, если враг выкидывает критический удар по тебе, крит превращается в обычный промах!",
     {"op": "negate_crit"}),
    ("adv_karma_shield", "adventurer", 1, 5, "Щит кармы", "rule", "none", 0, 0, ("adv_lucky_dodge",),
     ("halo", "karma", "star"), "achievement",
     "Положительная удача (`luck`) напрямую добавляет бонус к броскам переговоров, ловушек и обыска.",
     {"op": "luck_to_rolls"}),
    ("adv_chosen_by_fate", "adventurer", 1, 6, "Баловень судьбы", "rule", "none", 0, 0, ("adv_karma_shield", "adv_legend_aura"),
     ("shooting-star", "destiny", "constellation"), "achievement",
     "Натуральная 1 на твоём броске атаки в бою автоматически перебрасывается один раз за ход.",
     {"op": "reroll_nat1"}),

    # Branch 2: Первопроходец
    ("adv_dungeon_eye", "adventurer", 2, 1, "Глаз бродяги", "rule", "none", 0, 0, (),
     ("torch", "lantern", "compass"), "craft",
     "В подземельях и тёмных комнатах ты видишь намёки чётче и получаешь +2 к инициативе и обыску.",
     {"op": "explorer_edge", "init_bonus": 2, "search_bonus": 2}),
    ("adv_loophole", "adventurer", 2, 2, "Найти лазейку", "rule", "none", 0, 0, ("adv_dungeon_eye",),
     ("door", "keyhole", "map"), "achievement",
     "При обыске комнат данжа и контейнеров повышенный шанс редкой находки и дополнительный XP.",
     {"op": "loot_finder", "xp_bonus": 15}),
    ("adv_fast_march", "adventurer", 2, 3, "Лёгкий шаг", "rule", "none", 0, 0, ("adv_loophole",),
     ("wingfoot", "trail", "boots"), "ranged",
     "+2 клетки скорости в бою и ускоренный переход по дорогам города.",
     {"op": "speed_bonus", "speed": 2}),
    ("adv_improviser", "adventurer", 2, 4, "Импровизатор", "rule", "none", 0, 0, ("adv_fast_march",),
     ("light-bulb", "spark", "gear"), "achievement",
     "Любое нестандартное действие и ситуативные скиллы получают ускоренный рост ранга (+35% usage XP).",
     {"op": "mastery_accel", "pct": 35}),
    ("adv_polymath", "adventurer", 2, 5, "Универсал", "rule", "none", 0, 0, ("adv_improviser",),
     ("scroll-quill", "books", "compass"), "achievement",
     "Позволяет брать корневые умения (тир 1) любого другого класса с +1 стартовым рангом (сразу Ранг 2).",
     {"op": "multiclass_boost", "start_rank": 2}),
    ("adv_legend_aura", "adventurer", 2, 6, "Живая легенда", "rule", "none", 0, 0, ("adv_polymath", "adv_immortal_will"),
     ("laurel-crown", "trophy", "legend"), "achievement",
     "Каждое открытое тобой достижение и ситуативный скилл усиливает все твои характеристики и скорость роста рангов.",
     {"op": "legend_scale"}),
]


def _build_skills() -> tuple[dict[str, SkillDef], list[SkillDef]]:
    used: set[str] = {c.icon for c in CLASSES}
    out_list: list[SkillDef] = []
    out_map: dict[str, SkillDef] = {}
    for row in _RAW_SKILLS:
        sid, cls, br, tier, name, kind, tgt, per_cb, mana, reqs, kws, cat, desc, eff = row
        icon = pick_icon(kws, category=cat, exclude=used)
        used.add(icon)
        sd = SkillDef(
            id=sid,
            cls=cls,
            branch=br,
            tier=tier,
            name=name,
            kind=kind,
            desc=desc,
            icon=icon,
            requires=tuple(reqs),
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
