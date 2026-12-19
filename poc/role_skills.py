"""界面和战斗共用职业映射。文件名是步骤标识，显示名可单独翻译。"""
from pathlib import Path

CLASS_BY_NAME = {
    "塞特": "BEAST", "缇娜": "ARMS", "蕾比雅": "WITCH", "尤莉": "RANGER",
    "李瑟钰": "CASTER", "莫娅": "GATEKEEPER", "未来": "REAPER", "露娜": "AEGIS",
    "艾莉": "DEVILISH", "索玛": "ASTRA", "白": "MYSTIC", "歌姬": "IDOL",
    "VR": "LIBRARIAN", "露西": "ALTEREGO", "银河": "KNIVES", "薇尔莉": "VALKYRIE",
    "J": "FIGHTER", "哈比": "ROGUE", "李世赫": "STRIKER", "特莉丝": "VAGABOND",
    "米斯丁": "LANCER", "纳塔": "HUNTER", "哲秀": "NONAME",
}
ASSETS = Path(__file__).resolve().parent / "assets"


# 所有职业共用同一份原图，药水以资源编号区分，避免猜测具体效果。
CURRENT_PET = "宠物·当前宠物"
PETS = {
    "宠物·迷你红心女王": ASSETS / "pet_skills/HQ_ICON_SKILL_PET_MINI_REDQUEEN_ACTIVE.PNG",
    "宠物·格莫瑞": ASSETS / "pet_skills/HQ_ICON_SKILL_PET_ADULT_GREMORY_ACTIVE.PNG",
    "宠物·ZeroTwo": ASSETS / "pet_skills/HQ_ICON_SKILL_PET_ZEROTWO_ACTIVE.PNG",
}
# 保留旧预设的三个标识。新增的主动技模板只需放入专用目录。
for path in sorted((ASSETS / "pet_skills").glob("HQ_ICON_SKILL_PET_*_ACTIVE.PNG")):
    if path not in PETS.values():
        PETS["宠物·" + path.stem.removeprefix("HQ_ICON_SKILL_PET_").removesuffix("_ACTIVE")] = path
POTIONS = {
    f"药水·{label} {number}": ASSETS / f"potions/HQ_{number}_CONSUMABLE.PNG"
    for number, label in ((140041, "金色"), (140102, "绿色"), (140122, "金色星光"),
                          (140123, "绿色星光"), (140129, "紫色"))
}
# 500011 与 501060 的原图逐字节相同，技能栏无法区分。
CAPSULE = "药水·紫色胶囊"
POTIONS[CAPSULE] = ASSETS / "potions/HQ_500011_CASH_ITEM.PNG"
COMMON = {**PETS, **POTIONS, CURRENT_PET: PETS["宠物·ZeroTwo"]}

# 旧版增量更新会保留磁盘上的旧图。按技能标识筛选，让选择器和识别器使用同一份列表。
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
}
_ALLOWED = {code: _SHARED | {f"{code}_{suffix}" for suffix in names.split()}
            for code, names in _ACTIVE.items()}


def excluded_icons(code: str):
    """同职业的旧图仍可用来排除误识别，不提供给技能编辑器。"""
    if code not in _ALLOWED:
        return []
    folder = ASSETS / "skillbar_classes" / code
    return [p for p in folder.glob(f"{code}_*.PNG") if p.stem not in _ALLOWED[code]]


def icons(code: str) -> dict[str, Path]:
    if code not in CLASS_BY_NAME.values():
        return {}
    # 塞特保留原有中文标识，兼容已保存的循环。
    folder = ASSETS / ("skillbar_named" if code == "BEAST" else f"skillbar_classes/{code}")
    if not folder.is_dir():
        return {}
    allowed = _ALLOWED.get(code)
    return {p.stem: p for p in sorted(folder.iterdir())
            if p.suffix.lower() == ".png" and p.is_file()
            and (allowed is None or p.stem in allowed)}


def usable_icons(code: str) -> dict[str, Path]:
    if code not in CLASS_BY_NAME.values():
        return {}
    return {**icons(code), **{name: path for name, path in COMMON.items() if path.is_file()}}
