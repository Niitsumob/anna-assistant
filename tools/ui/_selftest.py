"""任务执行器自测：起两个子进程（一成功一失败），把信号打印出来。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from PySide6.QtWidgets import QApplication  # noqa: E402

from tools.ui.runner import Job, QueueRunner  # noqa: E402


def main() -> int:
    app = QApplication(sys.argv)
    jobs = [
        Job("a", "测试A", "tools/ui/_probe.py", []),
        Job("b", "测试B", "tools/ui/_probe.py", ["--fail"]),
    ]
    runner = QueueRunner(jobs)
    runner.log.connect(lambda s: print("LOG  ", s))
    runner.task_started.connect(lambda k: print("START", k))
    runner.task_finished.connect(lambda k, ok, t: print("DONE ", k, ok, f"{t:.2f}s"))

    def finished(ok: bool, total: float) -> None:
        print("ALL  ", ok, f"{total:.2f}s")
        app.quit()

    runner.queue_finished.connect(finished)
    runner.start()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
