"""查「折叠头展开后里面是空的」。

**已过期（2026-12-11）**：技能组编辑器从波动门卡片的折叠区搬到了独立的「技能组」列，
`win._fold_skill` 已经不存在，这个脚本现在跑会直接 AttributeError。
留着只为查当年那个 bug 的现场，别再拿它当自检用。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from PySide6.QtWidgets import QApplication  # noqa: E402

from tools.ui import app as A  # noqa: E402


def main() -> int:
    qapp = QApplication(sys.argv)
    orig = A.load_config

    def patched():
        cfg = orig()
        cfg["tasks"] = ["daily_all", "mail", "signin", "reward", "farm", "health"]
        return cfg

    A.load_config = patched
    win = A.MainWindow()
    win.show()
    qapp.processEvents()

    card = win.cards["farm"]
    card.setExpanded(True)
    qapp.processEvents()
    print("卡片展开后高度:", card.height(), " body 可见:", card.body.isVisible())

    fold = win._fold_skill
    print("折叠前 content:", fold.content.size(), fold.content.isVisible())
    fold.set_expanded(True)
    for _ in range(4):
        qapp.processEvents()
    print("折叠后 content:", fold.content.size(), fold.content.isVisible())
    print("  skills:", win.skills.size(), win.skills.isVisible(),
          "parent=", type(win.skills.parent()).__name__)
    print("  content 布局条目数:", fold.content_lay.count())
    print("  卡片高度:", card.height(), " sizeHint:", card.sizeHint().height())
    print("  body sizeHint:", card.body.sizeHint().height(),
          " body 高度:", card.body.height())
    win.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
