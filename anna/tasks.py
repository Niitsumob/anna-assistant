"""任务进程的入口。任务本身在核心里，核心不在本机，见 `cloud`。

核心一般由启动这个进程的界面从标准输入交过来；直接在命令行里跑的时候自己取。
任务名和参数由核心解释，写错了核心会说明。
"""

from __future__ import annotations

import os
import sys

from anna import cloud


def main(argv: list[str] | None = None) -> int:
    cloud.kept, cloud.free = os.environ.pop(cloud.KEPT, ""), os.environ.pop(cloud.FREE, "")
    try:
        core = sys.stdin.buffer.read(cloud.LIMIT + 1) if os.environ.pop(cloud.ENV, "") == "stdin" else cloud.fetch()
        commit = cloud.install(core)
    except cloud.Refused as problem:
        print(f"[启动失败] {problem}", flush=True)
        return problem.code
    del core
    print(f"[核心] {commit}", flush=True)
    from anna import task_impl
    return task_impl.main(sys.argv[1:] if argv is None else argv)


if __name__ == "__main__":
    sys.exit(main())
