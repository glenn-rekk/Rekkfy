"""Names and skill data generated from the game's files, and what a skill name means."""
import functools, json, os, re

from paths import DATA, ICONS


def prefix_hero(prefix):
    """'merlin_staff' -> 'merlin'."""
    return prefix.split("_", 1)[0]


def hero_name(skill):
    """'grade_7_merlin_staff_skill_e' -> 'Merlin'; None for monster skills, items
    and other non-hero skills ('starsbook_skill_rmb_heal', 'epset_ab_attack_lv1')."""
    prefix = split_skill(skill)[0]
    first = prefix_hero(prefix) if prefix else None
    if first is None and (special_key(skill) or "").startswith("charge_"):
        first = special_key(skill)[7:]
    if not first or (HEROES and first not in HEROES):
        return None
    return first.capitalize()


def _load_slots():
    """skill_slots.json: generated from the game files."""
    try:
        with open(os.path.join(DATA, "skill_slots.json"), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    roles = {p.lower(): {s.lower(): r for s, r in sl.items()} for p, sl in d.get("roles", {}).items()}
    gear = {p: {c.lower(): n for c, n in codes.items()} for p, codes in d.get("gear_passives", {}).items()}
    gear["epset"] = {k.lower(): v for k, v in d.get("equip_sets", {}).items()}
    return (roles, {p.lower() for p in d.get("ultimate_is_r", [])}, {h.lower() for h in d.get("heroes", [])},
            gear, {k.lower(): v for k, v in d.get("pets", {}).items()},
            {k.lower(): v for k, v in d.get("changed_skills", {}).items()})


# ROLES: 'tristan_sworddual' -> {'skill_e': 'normal', 'skill_rmb': 'third', 'skill_q': 'special', ...}
# from the game's DefaultSkillWeaponTypeTable. Heroes missing from it fall back to the
# naming scheme: ULT_IS_R sets use skill_q = Q / skill_r = ultimate, others skill_rmb / skill_q.
# CHANGED: skills a buff turns another skill into -> the role of the slot they take over, e.g.
# Lancelot sword1h's charged Q: 'lancelot_sword1h_skill_q_atk1' -> 'attack' (ChangeSkillList)
ROLES, ULT_IS_R, HEROES, GEAR, PETS, CHANGED = _load_slots()
EQUIP_SETS = GEAR["epset"]
# gear passive prefix in damage skill names -> what it is
GEAR_KINDS = {"epwp": "Weapon", "epeq": "Gear", "eplb": "Limit break", "epar": "Armor",
              "epacc": "Accessory", "epset": "Set"}
HERO_ALIASES = {"gilthunder": "gil"}          # charge attacks use the hero name without "_"
DOT_NAMES = {"burn", "bleeding", "bleed", "poison", "poisoning", "thundershock", "electshock", "curse",
             "corrosion", "freeze", "frostbite"}


def _load_monster_names():
    try:
        with open(os.path.join(DATA, "monster_names.json"), encoding="utf-8") as f:
            d = json.load(f)
        return ({int(k): v for k, v in d.get("actors", {}).items()},
                {k.lower(): v for k, v in d.get("names", {}).items()})
    except (OSError, ValueError, KeyError, AttributeError):
        return {}, {}


# ActorID -> name, spawn id -> name
MONSTER_ACTORS, MONSTER_NAMES = _load_monster_names()


FALLBACK_ROLES = {"normalatk": "attack", "jumpatk": "aerial", "skill_e": "normal", "skill_tag": "tag",
                  "skillpassive": "passive", "skill_passive": "passive", "ultimateskill": "special",
                  "combineskill": "combo", "passive": "passive"}
# upgraded skills from hero grade: 'grade_7_merlin_staff_skill_e' is Merlin's E
GRADE_RE = re.compile(r"^grade_\d+_", re.I)
SLOT_RE = re.compile(r"_(normalatk|jumpatk|skillpassive|ultimateskill|combineskill|skill_[a-z0-9]+|passive)(?=_|$)", re.I)
BASE_PARTS = ("normalatk", "jumpatk")   # their numbered variants are the skill itself
ELEMENTS = ("fire", "ice", "wind", "thunder", "earth", "holy", "dark")


def split_skill(skill):
    """'tristan_sworddual_skill_q_bomb' -> ('tristan_sworddual', 'skill_q', '_bomb');
    (None, None, None) when there is no known slot in the name."""
    skill = GRADE_RE.sub("", skill)
    m = SLOT_RE.search(skill)
    if not m:
        return None, None, None
    return skill[:m.start()].lower(), m.group(1).lower(), skill[m.end():]


def special_key(skill):
    """Skills not tied to a hero: gear set bonuses ('epset_ab_attack_lv1' -> 'epset_ab'),
    elemental bursts ('fire_burstactivation_dmg' -> 'fire_burst') and team combos
    ('combine_thunder_ground_dmg' -> 'combine_thunder')."""
    low = GRADE_RE.sub("", skill.lower())
    p = low.split("_")
    if p[0] in GEAR_KINDS:                       # gear passive: 'epwp_hellfire_lv7' -> 'epwp_hellfire'
        rest = low[len(p[0]) + 1:]
        codes = [c for c in GEAR.get(p[0], {}) if rest == c or rest.startswith(c + "_")]
        return f"{p[0]}_" + (max(codes, key=len) if codes else rest.split("_")[0])
    if "tickdam" in p:                           # damage over time: 'common_tickdam_burn', 'tickdam_fire_b_..'
        after = p[p.index("tickdam") + 1:]
        kind = next((x for x in after + p if x in DOT_NAMES or x in ELEMENTS), None)
        return "dot_" + (kind or "other")
    if p[0] == "sadebuff":                       # status ailment damage: 'sadebuff_burn01_1'
        return "status_" + re.sub(r"\d+$", "", p[1]) if len(p) > 1 else "status_other"
    if low.startswith("just_avoidanceskill"):
        return "perfect_dodge"
    if p[0] == "pet" and len(p) > 1:
        rest = low[4:]
        codes = [c for c in PETS if rest == c or rest.startswith(c + "_")]
        return "pet_" + (max(codes, key=len) if codes else p[1])
    if p[0] in ("transform", "skill") and len(p) > 1:   # 'transform_hawk_..', 'skill_usefood_..'
        return f"{p[0]}_{p[1]}"
    charge = next((x for x in p if re.fullmatch(r"charge\d*", x)), None)
    first = prefix_hero(low)
    if charge and HERO_ALIASES.get(first, first) in HEROES and not SLOT_RE.search(low):
        return "charge_" + HERO_ALIASES.get(first, first)
    if len(p) > 1 and p[0] in ELEMENTS and p[1].startswith("burstactivation"):
        return p[0] + "_burst"
    if "combine" in p:                          # elemental combination ('dark_combine_thunder_...')
        return "_".join(["combine"] + [e for e in p if e in ELEMENTS])
    if len(p) > 1 and p[0] in ELEMENTS:          # element field effect: 'wind_twister_ground_dmg'
        return f"element_{p[0]}_{p[1]}"
    return None


@functools.lru_cache(maxsize=4096)
def changed_key(skill):
    """The changed skill a damage skill name belongs to ('lancelot_sword1h_skill_q_atk2_ground_dmg'
    -> 'lancelot_sword1h_skill_q_atk2'), or None."""
    low = GRADE_RE.sub("", skill.lower())
    return max((c for c in CHANGED if low == c or low.startswith(c + "_")), key=len, default=None)


def skill_key(skill):
    """One row per skill: normal attack variants and the parts of a skill
    ('..._skill_q_bomb', '..._skill_q_fire') add up under '..._skill_q'. Enchanted
    versions ('calla_sworddual_skill_q_enchant_hitchange') get their own row,
    '..._skill_q_enchant', since the game shows them with their own icon."""
    special = special_key(skill) or changed_key(skill)
    if special:
        return special
    prefix, slot, part = split_skill(skill)
    if not slot:
        return skill
    return f"{prefix}_{slot}" + ("_enchant" if "_enchant" in part.lower() else "")


def skill_role(key):
    """(hero_weapon prefix, role, enchanted) for a skill key; role None if unknown."""
    prefix, slot, part = split_skill(key)
    if not slot:
        return None, None, False
    enchant = "_enchant" in part.lower()
    if key in CHANGED:                          # evolved skill: the role of the slot it takes over
        return prefix, CHANGED[key], False
    role = ROLES.get(prefix, {}).get(slot) or FALLBACK_ROLES.get(slot)
    if not role:
        if prefix in ULT_IS_R:
            role = {"skill_q": "third", "skill_r": "special", "skill_rmb": "rmb"}.get(slot)
        else:
            role = {"skill_rmb": "third", "skill_q": "special"}.get(slot)
    return prefix, role, enchant


def _load_effect_names():
    """effect_names.json: {language: {effect id: name}, "icons": {effect id: icon}}."""
    try:
        with open(os.path.join(DATA, "effect_names.json"), encoding="utf-8") as f:
            d = json.load(f)
        return {k: {int(t): n for t, n in v.items()} for k, v in d.items() if isinstance(v, dict)}
    except (OSError, ValueError, AttributeError):
        return {}


EFFECTS = _load_effect_names()
EFFECT_ICONS = EFFECTS.pop("icons", {})


def effect_name(tid, lang="en"):
    """An effect's in-game name (English if the language has none), or None: internal to the game."""
    return EFFECTS.get(lang, {}).get(tid) or EFFECTS.get("en", {}).get(tid)


def effect_key(tid):
    """What makes two instances the same effect: English name and icon (its levels share both,
    while different effects can share a name)."""
    return f"{EFFECTS['en'][tid]}|{EFFECT_ICONS.get(tid, '')}"


def all_effects(lang="en"):
    """[(key, name, English name, icon)] of every effect with a name, by name."""
    first = {}
    for tid in EFFECTS.get("en", {}):
        first.setdefault(effect_key(tid), tid)
    return sorted(((k, effect_name(t, lang), EFFECTS["en"][t], EFFECT_ICONS.get(t)) for k, t in first.items()),
                  key=lambda x: x[1].lower())


def icon_path(kind, name, size):
    """icons/<size>/<kind>_<name>.png, or None. Size x: effects only, in 64 pixels, to scale from."""
    p = os.path.join(ICONS, size, f"{kind}_{name}.png")
    return p if os.path.exists(p) else None
