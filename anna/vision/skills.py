"""技能图标的目录：每个职业有哪些技能图标，以及所有职业通用的宠物、药水、装备技能。

技能的标识就是图标的文件名。塞特的图标用中文技能名（旧项目里用户人工核对过，已保存的技能
编排用的也是这些名字），其他职业用客户端的资源代号。界面和识别用同一份清单。
"""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

from anna.vision.roles import CLASS_BY_NAME
from anna.vision.templates import DATA

FOLDER = DATA / "skills"

#: 「当前带的是哪只宠物就放哪只」的技能步骤
CURRENT_PET = "宠物·当前宠物"
#: 旧编排里已经在用的三个宠物标识
PETS: dict[str, Path] = {
    "宠物·迷你红心女王": FOLDER / "pets/HQ_ICON_SKILL_PET_MINI_REDQUEEN_ACTIVE.PNG",
    "宠物·格莫瑞": FOLDER / "pets/HQ_ICON_SKILL_PET_ADULT_GREMORY_ACTIVE.PNG",
    "宠物·ZeroTwo": FOLDER / "pets/HQ_ICON_SKILL_PET_ZEROTWO_ACTIVE.PNG",
}
# 其余宠物：主动技的图标放进 pets 目录就会出现在这里
for _path in sorted((FOLDER / "pets").glob("HQ_ICON_SKILL_PET_*_ACTIVE.PNG")):
    if _path not in PETS.values():
        PETS["宠物·" + _path.stem.removeprefix("HQ_ICON_SKILL_PET_").removesuffix("_ACTIVE")] = _path

#: 药水按资源编号区分，不去猜具体效果
POTIONS: dict[str, Path] = {
    f"药水·{label} {number}": FOLDER / f"potions/HQ_{number}_CONSUMABLE.PNG"
    for number, label in ((140041, "金色"), (140102, "绿色"), (140122, "金色星光"),
                          (140123, "绿色星光"), (140129, "紫色"))
}
#: 编号 500011 和 501060 的图标逐字节相同，技能栏上分不出来
CAPSULE = "药水·紫色胶囊"
POTIONS[CAPSULE] = FOLDER / "potions/HQ_500011_CASH_ITEM.PNG"



class PotionKind(NamedTuple):
    """设置里的一个喝药开关。"""

    name: str
    note: str                   # 有什么用、怎么喝
    icons: tuple[str, ...]      # 哪几瓶算这一种。技能栏上摆了几瓶就喝几瓶


#: 喝药的开关 → 是哪几种药。颜色对应的用途是用户确认过的，见 `ui.skill_names`
POTION_KINDS: dict[str, PotionKind] = {
    "pna": PotionKind("PNA 药", "白色。一场吃一次，倒下复活也不再吃", ("药水·紫色 140129",)),
    "exp": PotionKind("经验药", "黄色，普通的和星光的都认，两瓶都摆着就都吃。一场各吃一次，倒下复活也不再吃", ("药水·金色 140041", "药水·金色星光 140122")),
    "drop": PotionKind("掉落药", "绿色，普通的和星光的都认，两瓶都摆着就都吃。一场各吃一次，倒下复活也不再吃", ("药水·绿色 140102", "药水·绿色星光 140123")),
    "heal": PotionKind("回血胶囊", "紫色。血量不到一半就吃，冷却好了可以一直吃", (CAPSULE,)),
}

EQUIPMENT: dict[str, Path] = {"装备技能": FOLDER / "equipment_skill.png"}
COMMON: dict[str, Path] = {**EQUIPMENT, **PETS, **POTIONS, CURRENT_PET: PETS["宠物·ZeroTwo"]}

# 下面几个职业的目录里留着改版前的旧图标。只有列出来的才给技能编辑器用；
# 其余的仍然参加识别，用来把长得像的格子认成「不是要找的技能」。
_SHARED = {"强制打断", "紧急闪避", "超能爆发"}
_ACTIVE = {
    "CASTER": """CLASS_0_POLTERGEIST CLASS_3_BLACK_HOLE CLASS_3_FORCE_FIELD
        CLASS_3_METEOR_STRIKE CLASS_3_RAIL_GUN CLASS_4_GRAVITY_EX CLASS_4_HYPER_TRAIN
        CLASS_4_ORDER_EX CLASS_4_REGULATION_EX CLASS_5_TASKFORCE_SKILL_2
        CLASS_6_SKILL_1 CLASS_6_SKILL_2 CLASS_6_ULTIMATE HYPER_MINE_CHAOS
        HYPER_MINE_JUSTICE KNIFE_SHIELD LIGHTNING_FIELD PATIENCE STACK_CHANGE""",
    "RANGER": """CLASS_0_SLASH CLASS_3_BRILLIANT_CUT CLASS_3_GUN_AND_SWORD
        CLASS_3_RAPID_SHOOTING CLASS_4_AUTO_FIRE_EX CLASS_4_FULL_TRIGGER_EX
        CLASS_4_HYPER_SLASH CLASS_4_LOW_CUT_EX CLASS_5_TASKFORCE_SKILL_2
        CLASS_6_SKILL_1 CLASS_6_SKILL_2 CLASS_6_ULTIMATE HEEL_KICK HISIGHT_FIRE
        POWER_SLASH SHIFT SONIC_KILL YURI_SPECIAL YURI_STAR""",
    "NONAME": """ANGRY_MODE CLASS_0_CAR CLASS_1_FINISHER CLASS_1_HYPER_STUCKWANTED
        CLASS_1_SPIRITBURN CLASS_1_TRACKBULLET CLASS_2_CALIBERBOMB CLASS_2_FRICTION
        CLASS_2_HYPER_BECOMESONE CLASS_2_SPIRITEXPLOSION CLASS_3_AIRLIKE
        CLASS_3_DEATHTRIGGER CLASS_3_HYPER_LASTSTANDING CLASS_3_WESTSLINGER
        CLASS_4_BLACKHAND_SKILL CLASS_6_SKILL_1 CLASS_6_SKILL_2 CLASS_6_ULTIMATE""",
    "FIGHTER": """CLASS_0_PF_COMBO CLASS_2_GROUND_SMASH CLASS_3_CLOTHES_LINE
        CLASS_3_RAPID_COMBO CLASS_3_SPACE_DROP CLASS_3_STUN_PUNCH CLASS_4_CHARGE_EX
        CLASS_4_HYPER_HEYDAY CLASS_4_MAGNETIC_EX CLASS_4_RUSH_EX CLASS_5_TASKFORCE_SKILL_2
        CLASS_6_SKILL_1 CLASS_6_SKILL_2 CLASS_6_ULTIMATE
        HYPER_HEALTH_COMES_FROM_MORNING_FITNESS HYPER_I_FEEL_POWER MYSTIC_ANION_PUNCH
        MYSTIC_GERMANIUM_POWER MYSTIC_RED_CLAY_CATCH""",
}
_ALLOWED = {code: _SHARED | {f"{code}_{suffix}" for suffix in names.split()}
            for code, names in _ACTIVE.items()}


def _class_folder(code: str) -> Path:
    return FOLDER / ("named" if code == "BEAST" else f"classes/{code}")


def icons(code: str) -> dict[str, Path]:
    """一个职业现在能用的技能图标：技能标识 → 图标文件。不认识的职业给空的。"""
    if code not in CLASS_BY_NAME.values():
        return {}
    folder = _class_folder(code)
    if not folder.is_dir():
        return {}
    allowed = _ALLOWED.get(code)
    return {path.stem: path for path in sorted(folder.iterdir())
            if path.suffix.lower() == ".png" and path.is_file()
            and (allowed is None or path.stem in allowed)}


def ultimate(code: str) -> str:
    """这个职业的终结技（游戏里也叫终极技）的标识。玩家叫它「五大」：第五次转职的终结技，
    资源代号里编在 6。每个职业正好一个，一场只能放一次。"""
    return "终结技：拉的光辉" if code == "BEAST" else f"{code}_CLASS_6_ULTIMATE"


def excluded_icons(code: str) -> list[Path]:
    """一个职业留着的旧图标：不给编辑器，只在识别时用来排除认错。"""
    if code not in _ALLOWED:
        return []
    return [path for path in _class_folder(code).glob(f"{code}_*.PNG") if path.stem not in _ALLOWED[code]]


def usable_icons(code: str) -> dict[str, Path]:
    """技能编辑器里一个职业能选的全部：本职业的技能，加上通用的宠物、装备技能。药水不在里面，喝不喝由设置里的开关定。"""
    if code not in CLASS_BY_NAME.values():
        return {}
    return {**icons(code), **{name: path for name, path in COMMON.items() if name not in POTIONS and path.is_file()}}
