"""打包入口：PyInstaller 从这里启动（不是 tools/ui/app.py）。

`tools/ui/app.py` 用的是相对导入（`from . import ...`），直接当 `__main__`
跑会崩。PyInstaller 必须以**包模块**身份导入它，所以入口单独放一个。

另外提前把打包后的「根目录」告诉 `paths`：PyInstaller 的 `_MEIPASS` 只含
`tools/`，`poc/` 是 exe 旁边的数据，`paths.app_root()` 会自己处理。
"""

import sys
from pathlib import Path

# 让 PyInstaller 的产物也能 import tools.ui.app（源码运行时也一样）
sys.path.insert(0, str(Path(__file__).resolve().parent))

from tools.ui.app import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
