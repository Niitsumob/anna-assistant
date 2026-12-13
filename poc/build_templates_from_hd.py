"""用解包出来的高清立绘，生成「副本状态面板」用的角色识别模板。

## 为什么能这么做（2026-12-12 实测）

面板里那 36×33 的小头像，和客户端 `DLG_UNIT_SELECT_IMG_GUST_USER_<CODE>.PNG`
（128×128 立绘）**是同一张图**，只是分辨率/缩放不同。把立绘缩到 36×33 并做一次轻微
高斯模糊之后：

| 匹配方式 | 四页截图 36 行的准确率 |
|---|---|
| 灰度、不模糊 | 14/36 |
| 灰度 + 模糊 9 | 19/36 |
| **彩色 + 模糊 5~13** | **36/36** |

（彩色是关键：缩略图的分辨率太接近，灰度会把发色/瞳色这些最重要的区分信息丢掉。）

## 好处

- 账号里**没有的角色**也能有识别模板（以前只能用面板截图裁，没那个角色就没有模板）
- 模板是**无损**从客户端取的，比截图裁的更干净（没有面板边框、没有高光粒子）

## 用法

    python poc/build_templates_from_hd.py            # 全部重生成
    python poc/build_templates_from_hd.py 塞特 VR     # 只生成指定角色
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

WORKSPACE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WORKSPACE / "poc"))

import char_detect as CD  # noqa: E402

HD_DIR = WORKSPACE / "poc" / "assets" / "characters_hd"
OUT_DIR = WORKSPACE / "poc" / "assets" / "characters"

#: 模板尺寸 —— 必须和面板里那列头像一致
TPL_W, TPL_H = 36, 33
#: 缩放后轻微模糊，抹平重采样差异（实测 blur 5~13 都能 36/36）
BLUR = 9


def _imread(path) -> np.ndarray | None:
    """读图。不能用 cv2.imread：中文路径会静默失败。"""
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
        if data.size == 0:
            return None
        return cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
    except Exception:  # noqa: BLE001
        return None


def _imwrite(path, img) -> bool:
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        return False
    buf.tofile(str(path))
    return True


def make_template(name: str) -> np.ndarray | None:
    img = _imread(HD_DIR / f"{name}.PNG")
    if img is None or getattr(img, "size", 0) == 0:
        return None
    if img.ndim == 3 and img.shape[2] == 4:
        img = img[..., :3]
    small = cv2.resize(np.ascontiguousarray(img), (TPL_W, TPL_H),
                       interpolation=cv2.INTER_AREA)
    return cv2.GaussianBlur(small, (BLUR, BLUR), 0)


def main() -> int:
    wanted = sys.argv[1:]
    names = sorted(p.stem for p in HD_DIR.glob("*.PNG")) if HD_DIR.exists() else []
    if wanted:
        names = [n for n in names if n in set(wanted)]
    if not names:
        print(f"没有可用的立绘（{HD_DIR}）")
        return 1

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    made = 0
    for name in names:
        tpl = make_template(name)
        if tpl is None:
            print(f"  {name}: 立绘读不到")
            continue
        path = OUT_DIR / f"{name}.png"
        if _imwrite(path, tpl):
            made += 1
            print(f"  {name} -> {path.name} {tpl.shape[1]}x{tpl.shape[0]}")
        else:
            print(f"  {name}: 写文件失败")
    print(f"\n生成 {made} 个模板，现在有 {len(CD.list_templates())} 个："
          f"{CD.list_templates()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
