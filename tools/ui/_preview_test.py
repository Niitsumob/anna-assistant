"""实时截图自测：起 PreviewWorker，拿到 5 帧就退出，第一帧存盘。

跑法（必须提权，否则抓不到游戏画面）：
    powershell -File poc\\run_elevated.ps1 -Script C:\\DSH\\AIWORK\\tools\\ui\\_preview_test.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tools.ui.app import find_games  # noqa: E402
from tools.ui.preview import PreviewWorker  # noqa: E402

OUT = Path(__file__).resolve().parents[2] / "poc" / "out" / "preview_frame.png"


def main() -> int:
    app = QApplication(sys.argv)
    games = find_games()
    print(f"窗口：{games}")
    if not games:
        print("FAIL 没找到游戏窗口")
        return 1

    worker = PreviewWorker(games[0][0], fps=8)
    state = {"n": 0}

    def on_frame(img) -> None:  # noqa: ANN001
        state["n"] += 1
        if state["n"] == 1:
            OUT.parent.mkdir(parents=True, exist_ok=True)
            img.save(str(OUT))
            print(f"第一帧 {img.width()}x{img.height()} -> {OUT}")
        if state["n"] >= 5:
            print("OK 收到 5 帧")
            worker.stop()
            app.quit()

    worker.frame_ready.connect(on_frame)
    worker.failed.connect(lambda m: (print(f"FAIL {m}"), app.quit()))
    worker.start()
    QTimer.singleShot(8000, lambda: (print(f"TIMEOUT 只收到 {state['n']} 帧"),
                                     worker.stop(), app.quit()))
    app.exec()
    worker.wait(2000)
    return 0 if state["n"] >= 5 else 1


if __name__ == "__main__":
    raise SystemExit(main())
