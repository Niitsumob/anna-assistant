"""界面和任务共享的地图与技能名称。"""
from dataclasses import dataclass
from anna.vision.skills import CURRENT_PET


@dataclass(frozen=True)
class Map:
    name: str
    short: str          # 日志和界面上用的


MAPS = (Map("玛格娜的悲剧", "玛格娜"), Map("杜格娜的喜剧", "杜格娜"), Map("训练项目：一族最后的火焰狐狸", "火焰狐狸"))
NAMES = tuple(one.name for one in MAPS)


BANQUET = (Map("饥饿之王的宴会厅", "巴力"),)
CHAMBER = (Map("懒惰博士的密室", "密室"),)
STORAGE = (Map("懒惰之储物舱", "储物舱"),)
BALL = (Map("深夜摩天大厦的舞会", "舞会"),)
FIRST = ("强制打断", "超能爆发", CURRENT_PET)
