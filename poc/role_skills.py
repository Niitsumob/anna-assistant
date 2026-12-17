"""界面和战斗共用职业映射。文件名是步骤标识，显示名可单独翻译。"""
from pathlib import Path

CLASS_BY_NAME = {
    "塞特": "BEAST", "缇娜": "ARMS", "蕾比雅": "WITCH", "尤莉": "RANGER",
    "李瑟钰": "CASTER", "莫娅": "GATEKEEPER", "未来": "REAPER", "露娜": "AEGIS",
    "艾莉": "DEVILISH", "索玛": "ASTRA", "白": "MYSTIC", "歌姬": "IDOL",
    "VR": "LIBRARIAN", "露西": "ALTEREGO", "银河": "KNIVES", "薇尔莉": "VALKYRIE",
    "J": "FIGHTER", "哈比": "ROGUE", "李世赫": "STRIKER", "特莉丝": "VAGABOND",
    "米斯丁": "LANCER", "纳塔": "HUNTER",
}
ASSETS = Path(__file__).resolve().parent / "assets"


# 所有职业共用同一份原图，药水以资源编号区分，避免猜测具体效果。
PETS = {
    "宠物·迷你红心女王": ASSETS / "pet_skills/HQ_ICON_SKILL_PET_MINI_REDQUEEN_ACTIVE.PNG",
    "宠物·格莫瑞": ASSETS / "pet_skills/HQ_ICON_SKILL_PET_ADULT_GREMORY_ACTIVE.PNG",
    "宠物·ZeroTwo": ASSETS / "pet_skills/HQ_ICON_SKILL_PET_ZEROTWO_ACTIVE.PNG",
}
POTIONS = {
    f"药水·{label} {number}": ASSETS / f"potions/HQ_{number}_CONSUMABLE.PNG"
    for number, label in ((140041, "金色"), (140102, "绿色"), (140122, "金色星光"),
                          (140123, "绿色星光"), (140129, "紫色"))
}
COMMON = {**PETS, **POTIONS}


def icons(code: str) -> dict[str, Path]:
    if code not in CLASS_BY_NAME.values():
        return {}
    # 塞特保留原有中文标识，兼容已保存的循环。
    folder = ASSETS / ("skillbar_named" if code == "BEAST" else f"skillbar_classes/{code}")
    if not folder.is_dir():
        return {}
    return {p.stem: p for p in sorted(folder.iterdir())
            if p.suffix.lower() == ".png" and p.is_file()}


def usable_icons(code: str) -> dict[str, Path]:
    if code not in CLASS_BY_NAME.values():
        return {}
    return {**icons(code), **{name: path for name, path in COMMON.items() if path.is_file()}}
