"""画面「像什么」：城镇、背包、整合入场系统、邮件、快捷菜单、有别的面板开着，还是不在城镇。

这里只回答像什么。选图界面、结算页这些盖在城镇上的浮层要另外判断，否则会把站在选图
界面的角色当成已经回到城镇（旧项目 2026-12-13 踩过）。

模板和门槛都是旧项目实测定下的：

- 城镇认右下角的「拍照」图标：不透明、饱和度高、位置固定，跨 12 天、不同角色的匹配分是
  0.92~1.00，被面板盖住时掉到 0.28。右上角的图标条是半透明的，分数随场景光照在
  0.73~0.99 之间飘，不能用。
- 拍照图标有明暗动画，有些帧只有 0.71，副本里是 0.05~0.15，所以门槛是 0.62。
- 拍照图标的搜索范围是整块右下角。别的电脑上图标在 (1216, 658) 附近，有的场景右下角多一列
  按钮、整排会上下移动；范围太小时城镇永远认不出，表现是一直按 ESC（2026-12-13）。
- 快捷菜单认底排的「设置」图标：菜单能被拖到任何位置，标题跟着跑，这个图标在第 1 页和
  第 2 页都有。打开时 0.999~1.000，其他界面 0.52~0.58。
- 深蓝色面板占整幅画面的比例是另一个信号：干净城镇 0.144，背包 0.134，技能窗 0.217，
  快捷菜单 0.278~0.508，整合入场系统 0.349。副本里也很低（0.096），所以面板少不等于在城镇，
  必须同时看到拍照图标。
"""

from __future__ import annotations

import cv2
import numpy as np

from anna.vision.templates import template

#: 状态名 → (模板图, 搜索范围 x/y/宽/高（1280×720）, 门槛)。排在前面的优先。
RULES: dict[str, tuple[str, tuple[int, int, int, int], float]] = {
    "bag": ("ui/bag_tabbar.png", (860, 110, 320, 80), 0.90),
    "entry": ("ui/entry_system_title.png", (40, 40, 260, 90), 0.90),
    "mail": ("ui/mail_title.png", (0, 0, 200, 90), 0.90),
    "quickmenu": ("ui/quickmenu_settings.png", (100, 380, 1080, 340), 0.90),
    "town": ("ui/town_hud_photo.png", (1140, 540, 140, 180), 0.62),
}
#: 面板占比不低于它，就当有面板开着
PANEL_MASS_MIN = 0.20
#: 面板占比高于它，就不是干净的城镇
TOWN_MASS_MAX = 0.18


def to_bgr(frame: np.ndarray) -> np.ndarray:
    """把各种形式的画面变成 8 位三通道。"""
    if frame.dtype != np.uint8:
        frame = np.clip(frame, 0, 255).astype(np.uint8)
    if frame.ndim == 2:
        frame = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
    return np.ascontiguousarray(frame[..., :3])


def panel_mass(frame: np.ndarray) -> float:
    """深蓝色面板占整幅画面的比例。"""
    hsv = cv2.cvtColor(to_bgr(frame), cv2.COLOR_BGR2HSV)
    return float((cv2.inRange(hsv, (95, 90, 25), (135, 255, 145)) > 0).mean())


def scores(frame: np.ndarray) -> dict[str, float]:
    """每个状态的模板在它的搜索范围里的最高匹配分。"""
    frame = to_bgr(frame)
    height, width = frame.shape[:2]
    scale_x, scale_y = width / 1280.0, height / 720.0
    result: dict[str, float] = {}
    for state, (name, (x, y, w, h), _threshold) in RULES.items():
        image = template(name)
        result[state] = 0.0
        if image is None:
            continue
        roi = frame[max(0, int(y * scale_y)):min(height, int((y + h) * scale_y)),
                    max(0, int(x * scale_x)):min(width, int((x + w) * scale_x))]
        if roi.shape[0] >= image.shape[0] and roi.shape[1] >= image.shape[1]:
            result[state] = float(cv2.matchTemplate(roi, image, cv2.TM_CCOEFF_NORMED).max())
    return result


def detect(frame: np.ndarray) -> tuple[str, dict[str, float]]:
    """返回 (状态, 各项分数)。分数里的 `_mass` 是面板占比。

    - `town`：城镇，没有任何面板。必须看到拍照图标。
    - `bag`、`entry`、`mail`、`quickmenu`：对应的面板开着。
    - `panel`：有面板开着，但认不出是哪个。
    - `world`：面板少，又看不到拍照图标，是副本、野外或者加载中。
    """
    found = scores(frame)
    mass = found["_mass"] = panel_mass(frame)
    for state, (_name, _roi, threshold) in RULES.items():
        if found[state] < threshold:
            continue
        if state == "town" and mass > TOWN_MASS_MAX:
            continue                    # 拍照图标在，但有东西盖着，不是干净的城镇
        return state, found
    return ("panel" if mass >= PANEL_MASS_MIN else "world"), found
