"""`python -m anna` 打开界面；`--task 任务名 …` 跑一个任务；`--agent …` 是给其他 agent 用的接口。打包后的 exe 也从这里进，界面用同一个 exe 启动任务进程。"""

from __future__ import annotations

import sys


def _verify() -> int:
    """打包以后试一下：核心要用的模块都带上了没有，截图库加载得了吗，文字识别认得出一行字吗。不联网，不碰游戏。"""
    import importlib

    from anna import cloud
    for name in cloud.NEEDS:
        importlib.import_module(name)
    import cv2
    import numpy as np
    from maa.library import Library

    from anna.vision.ocr import Reader
    Library.version()
    line = np.full((60, 260, 3), 30, np.uint8)
    cv2.putText(line, "ANNA 2026", (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (255, 255, 255), 2, cv2.LINE_AA)
    good = "2026" in "".join(item.text for item in Reader().read(line))
    print("运行库都能用" if good else "文字识别用不了", flush=True)
    return 0 if good else 1


def main() -> int:
    for stream in (sys.stdout, sys.stderr):     # 打包后不认 PYTHONIOENCODING，自己定成 UTF-8、按行输出
        if stream is not None:
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    if sys.argv[1:] == ["--verify"]:
        return _verify()
    if sys.argv[1:2] == ["--task"]:
        from anna import tasks
        return tasks.main(sys.argv[2:])
    if sys.argv[1:2] == ["--agent"]:
        from anna import agent
        return agent.main(sys.argv[2:])
    from anna.ui import app
    return app.main()


if __name__ == "__main__":
    sys.exit(main())
