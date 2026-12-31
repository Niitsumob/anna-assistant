"""和具体是哪个副本无关的部分：读面板、切角色、按角色轮换、断点续跑、回城、训练场实测。

每种副本是 `base.Dungeon` 的一个实现，在 `DUNGEONS` 里登记一行。
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass


@dataclass(frozen=True)
class Entry:
    """登记的一种副本。"""

    name: str
    note: str           # 任务清单里那一句说明
    module: str         # 里面要有 `build(home, log)`，返回一个 `Dungeon`
    trial: bool = False # 实验版：还没在真的游戏里跑熟，界面上要写明
    own_plan: bool = True   # 能有自己的一套释放策略；假的沿用别的副本的，用哪个在任务选项 `plan` 里选
    short: str = ""     # 名字太长时，按钮和摘要上用的

    @property
    def brief(self) -> str:
        return self.short or self.name


#: 任务名 → 副本。任务清单、每个任务的选项、断点文件都按这里来；打包时按这里把模块带进去
DUNGEONS = {"wavegate": Entry("波动门", "认出角色、挑门、战斗、领奖，打完一个换下一个", "anna.wavegate.dungeon"),
            "trio": Entry("剪刀狐狸", "玛格娜的悲剧、杜格娜的喜剧、火焰狐狸，按次数挨个打，打完换下一个", "anna.trio.dungeon"),
            "banquet": Entry("巴力", "饥饿之王的宴会厅，可以单刷也可以组队挂，倒下就复活", "anna.banquet.dungeon", trial=True),
            "chamber": Entry("懒惰博士的密室", "用现在这个角色连着刷，自动补疲劳，统计一把出了几个首领", "anna.chamber.dungeon", trial=True, own_plan=False, short="密室"),
            "storage": Entry("懒惰之储物舱", "产出密室入场券的周本，每个角色每周一次，打完换下一个", "anna.storage.dungeon", trial=True, own_plan=False, short="储物舱"),
            "ball": Entry("深夜摩天大厦的舞会", "没有次数限制，只花疲劳度。可以一个角色连着刷，也可以把每个角色剩下的疲劳度刷完", "anna.ball.dungeon", trial=True, own_plan=False,
                          short="舞会")}


def own_plans() -> tuple[str, ...]:
    """有自己一套释放策略的副本，别的副本从这里面选一个沿用。"""
    return tuple(key for key, entry in DUNGEONS.items() if entry.own_plan)


def build(key: str, home, log):
    """读好这个副本自己的设置，返回能拿去轮换的 `Dungeon`。"""
    return importlib.import_module(DUNGEONS[key].module).build(home, log)
