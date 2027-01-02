"""给其他 agent 用的命令行接口：不点界面就能看状态、改设置、跑任务、交实测记录。每条命令的用法加 `--help` 看。

    python -X utf8 -m anna.agent info
    python -X utf8 -m anna.agent status --role 银河
    python -X utf8 -m anna.agent settings --set "{\\"filter\\": {\\"max_refresh\\": 3}}"
    python -X utf8 -m anna.agent run wavegate --option characters=1 --case C02 --by agent7 --timeout 1800
    python -X utf8 -m anna.agent stop
    python -X utf8 -m anna.agent record --case C02 --by agent7 --pack last
    python -X utf8 -m anna.agent problem --by agent7 --title 进门后不动 --text … --pack last

每条命令在标准输出上只写一个 JSON 对象，`ok` 是做没做成，`error` 是原因；跑任务时的日志写到标准错误。做成了退出码
是 0，不然是 1。和界面走的是同一套检查和任务队列，中止热键同样有效。
"""

from __future__ import annotations

import argparse
import ctypes
import json
import sys
import threading
import time
from pathlib import Path

from anna import cloud, feedback, records, version
from anna.config import settings
from anna.config.files import Home, program_folder
from anna.dungeon import DUNGEONS
from anna.platform import window as game_window
from anna.runner import TaskQueue, spawn
from anna.ui import launch
from anna.vision.roles import CLASS_BY_NAME
from anna.vision.skills import POTION_KINDS

#: 用户文件夹里有这个文件就停下：另一个进程用 `stop` 命令放进去
STOP_FILE = "请停下"
POLL = 0.2


class Refused(Exception):
    """命令没法执行。内容写进 `error`。"""


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def _say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


# ---------------------------------------------------------------- 看

def info(home: Home, _arguments) -> dict:
    return {
        "version": version.VERSION, "commit": version.commit(), "home": str(home.root),
        "tasks": {name: {"name": launch.LABELS[name][0], "note": launch.LABELS[name][1], "options": settings.options(name)} for name in settings.TASKS},
        "dungeons": {key: entry.name for key, entry in DUNGEONS.items()},
        "roles": {role: home.role(role).is_file() for role in CLASS_BY_NAME},
        "abort_hotkey": settings.load(home)["hotkey"],
    }


def status(home: Home, arguments) -> dict:
    """现在游戏是什么情况。只看不动。"""
    from anna.images import write_image
    from anna.ui import skill_names
    from anna.vision import gate, scene
    from anna.vision.ocr import Reader
    from anna.vision.skillbar import read_bar

    found = game_window.find_game(game_window.Win32Windows())
    result = {"admin": is_admin(), "environment": feedback.environment(found, is_admin()), "game": found is not None}
    if found is None:
        return result
    verdict = game_window.judge(found.client, found.minimized, found.fullscreen, found.brightness)
    result["window"] = {"ok": verdict.ok, "problem": verdict.message}
    if found.minimized:
        return result
    frame = arguments.look(found.hwnd)
    if frame is None:
        raise Refused("截不到游戏画面")
    reader, details = Reader(), []
    where = scene.where(frame, details, reader, scene.TownTitle(reader, time.monotonic))
    result["scene"] = {"name": where, "why": details}
    if where == "gate":
        result["attempts"] = gate.read_attempts(frame, reader)
    if arguments.role:
        bar = read_bar(frame, _role(arguments.role))
        result["skillbar"] = {"on_screen": bar.on_screen, "unknown": [f"{row}-{col + 1}" for row, col in sorted(bar.unknown)],
                              "found": {f"{row}-{col + 1}": {"key": name, "name": skill_names.name(name)} for (row, col), name in bar.found.items()}}
    if arguments.shot:
        path = home.shots / f"agent_{time.strftime('%Y%m%d_%H%M%S')}.png"
        write_image(path, frame)
        result["shot"] = str(path)
    return result


def _role(name: str) -> str:
    if name not in CLASS_BY_NAME:
        raise Refused(f"没有这个职业：{name}。可以用的：{'、'.join(CLASS_BY_NAME)}")
    return name


# ---------------------------------------------------------------- 设置

def change_settings(home: Home, arguments) -> dict:
    """看设置，或者合并进一部分改动。`filter` 是选门，`keys` 是技能栏键位，其他的是任务设置。"""
    change = arguments.set or {}
    if not isinstance(change, dict):
        raise Refused("--set 要是一个 JSON 对象")
    notes = ["fetch_potions 已经没有了，改成了 potions 里的四个开关，这次没有管它"] if "fetch_potions" in change else []
    change = {name: value for name, value in change.items() if name != "fetch_potions"}
    unknown = set(change) - {"tasks", "checked", "claim", "together", "options", "hotkey", "check_updates", "diagnose", "potions", "plans", "retries", "filter", "keys"}
    if unknown:
        raise Refused(f"没有这些设置：{'、'.join(sorted(unknown))}")
    asked = change.get("options") if isinstance(change.get("options"), dict) else {}
    for potions in ([change["potions"]] if "potions" in change else []) + [one["potions"] for one in asked.values() if isinstance(one, dict) and "potions" in one]:
        wrong = set(potions) - set(POTION_KINDS) if isinstance(potions, dict) else {"potions"}
        if wrong:
            raise Refused(f"potions 里没有：{'、'.join(sorted(wrong))}。有：{'、'.join(POTION_KINDS)}，值是 true 或 false")
    chosen = settings.load(home)
    if "potions" in change:
        notes.append("potions 现在每个任务各设各的，在 options 里。这次给每个任务都改了")
    if "keys" in change:
        layout = settings.layout_of({**{name: getattr(settings.load_layout(home), name) for name in settings.EXTRA_KEYS}, **change["keys"]}
                                    if isinstance(change["keys"], dict) else None)
        if layout is None:
            raise Refused('keys 要写成 {"top": [11 个键], "bottom": [12 个键], "attack": 普通攻击键, "jump": 跳跃键, "dungeon": 副本技键}，没绑键的写空字符串')
        settings.save_layout(home, layout)
    if "filter" in change:
        settings.save_filter(home, {**settings.load_filter(home), **change["filter"]})
    if set(change) - {"filter", "keys"}:
        options = {}
        for name, before in chosen["options"].items():
            values = asked.get(name) or {}
            options[name] = {**before, **values}
            if "potions" in before:
                options[name]["potions"] = {**before["potions"], **change.get("potions", {}), **values.get("potions", {})}
        merged = {**chosen, **{name: value for name, value in change.items() if name not in ("filter", "keys", "options", "potions")}, "options": options}
        settings.save(home, merged)
    layout = settings.load_layout(home, notes.append)
    return {"settings": settings.load(home, notes.append), "filter": settings.load_filter(home, notes.append),
            "keys": {"top": layout.top, "bottom": layout.bottom, **{name: getattr(layout, name) for name in settings.EXTRA_KEYS}, "calibrated": home.skillbar.is_file()}, "notes": notes}


# ---------------------------------------------------------------- 跑任务

def _option(text: str) -> tuple[str, object]:
    name, sign, value = text.partition("=")
    if not sign:
        raise argparse.ArgumentTypeError("要写成 名字=值")
    try:
        return name, json.loads(value)
    except ValueError:
        return name, value              # 不是 JSON 就当文字：role=银河


def run(home: Home, arguments) -> dict:
    """跑一个任务，跑完才返回。"""
    name = arguments.task
    chosen = settings.load(home)
    override = dict(arguments.option)
    unknown = set(override) - set(settings.options(name))
    if unknown:
        raise Refused(f"「{launch.LABELS[name][0]}」没有这些选项：{'、'.join(sorted(unknown))}。有：{'、'.join(settings.options(name)) or '无'}")
    if name in chosen["options"]:
        chosen["options"][name] = settings.options(name, {**chosen["options"][name], **override})
    chosen["tasks"], chosen["checked"], chosen["claim"] = [name], [name], False
    chosen["retries"] = arguments.retries       # 不管界面上设的：实测要看到第一次失败的样子
    if name in DUNGEONS:                # 界面上开没开训练场实测不算数，只看这次给没给 --train
        chosen["options"][name]["training"] = bool(arguments.train)
    if arguments.train:
        if name not in DUNGEONS:
            raise Refused(f"--train 只能和副本任务一起用：{'、'.join(DUNGEONS)}")
        _role(arguments.train)
    queue = launch.jobs(home, chosen, arguments.train)
    job, = queue
    found = game_window.find_game(game_window.Win32Windows())
    problem = launch.obstacle(home, chosen, queue, found, is_admin())
    if problem is not None and not (problem.can_go_on and arguments.odd_size):
        raise Refused(problem.text + ("（加 --odd-size 可以坚持开始）" if problem.can_go_on else ""))
    if job.resume_argv and job.has_progress():
        if arguments.resume:
            job.resume = True
        else:
            launch.drop_progress(home, name)
            _say("[提示] 上次没做完的断点已留底，这次重新开始。要接着做就加 --resume")
    elif arguments.resume:
        raise Refused("没有可以接着做的断点")
    options, skills = launch.used_settings(home, chosen, queue)
    recorder = feedback.Recorder(home, queue, env=feedback.environment(found, is_admin()), options=options, skills=skills, by=arguments.by, case=arguments.case,
                                 diagnosing=arguments.diagnose)
    ended = _run_queue(home, queue, recorder, arguments)
    return {"ok": ended, "result": recorder.info["结果"], "reason": recorder.info["原因"], "seconds": recorder.info["用时"], "pack": recorder.folder.name,
            "folder": str(recorder.folder), "shots": recorder.info["截图"]}


def _run_queue(home: Home, jobs, recorder: feedback.Recorder, arguments) -> bool:
    keys, hotkeys = arguments.devices()
    stop_file = home.root / STOP_FILE
    stop_file.unlink(missing_ok=True)
    queue, core = None, cloud.Shared()
    queue = TaskQueue(jobs, release_key=keys[0], release_mouse=keys[1], spawn=lambda command: spawn(command, program_folder(), core.get(), core.notes),
                      online=cloud.online, keep=core.keep, log_folder=home.logs, version=version.VERSION, **recorder.callbacks(lambda: queue.stopped, on_log=_say))
    done = threading.Event()

    def halt(reason: str) -> None:
        recorder.log(f"[提示] {reason}")
        recorder.info["原因"] = reason
        queue.stop(hard=True)

    def watch() -> None:
        """超时、或者别的进程要求停下。"""
        end = time.monotonic() + arguments.timeout
        while not done.wait(POLL):
            if stop_file.exists():
                stop_file.unlink(missing_ok=True)
                return halt("收到 stop 命令")
            if time.monotonic() >= end:
                return halt(f"到了 --timeout 的 {arguments.timeout:g} 秒")

    text = settings.load(home)["hotkey"]
    if not hotkeys.start({text: lambda: halt(f"按了中止热键 {text}")}).get(text):
        _say(f"[警告] 中止热键 {text} 被别的程序占用，只能用 stop 命令停下")
    threading.Thread(target=watch, daemon=True).start()
    try:
        return queue.run()
    except KeyboardInterrupt:
        halt("按了 Ctrl+C")
        recorder.finish(False, True)
        return False
    finally:
        done.set()
        hotkeys.stop()


def stop(home: Home, _arguments) -> dict:
    """让正在跑的 `run` 停下。"""
    home.root.mkdir(parents=True, exist_ok=True)
    (home.root / STOP_FILE).touch()
    return {}


# ---------------------------------------------------------------- 交记录

def list_packs(home: Home, _arguments) -> dict:
    found = []
    for path in feedback.packs(home):
        data = json.loads((path / feedback.RUN).read_text(encoding="utf-8"))
        found.append({"pack": path.name, "case": data["用例"], "by": data["执行者"], "result": data["结果"], "reason": data["原因"], "seconds": data["用时"]})
    return {"packs": found}


def _handed_in(home: Home, arguments) -> list[str]:
    """把选的反馈包放进记录文件夹，返回名字。"""
    try:
        chosen = [feedback.find(home, name) for name in arguments.pack]
    except LookupError as error:
        raise Refused(str(error)) from error
    return [feedback.export(path, arguments.root / "记录" / "数据").name for path in chosen]


def _environment_line(home: Home, packs: list[str]) -> str:
    if not packs:
        return "（写：连接方式和分辨率、游戏窗口还是全屏、系统版本）"
    env = json.loads((feedback.find(home, packs[0]) / feedback.RUN).read_text(encoding="utf-8"))["环境"]
    game = env["游戏窗口"]
    size = f"游戏 {game['画面']} {'全屏' if game['全屏'] else '窗口'}" if game else "没开游戏"
    return f"{'微软远程桌面' if env['微软远程桌面'] else '本机桌面或别的远程工具'}，{size}，{env['系统']}"


def _write_record(arguments, name: str, make) -> dict:
    if not (arguments.root / "用例").is_dir():
        raise Refused(f"{arguments.root} 里没有实测用例。用 --root 指到项目的「实测」文件夹")
    text = make()
    folder = arguments.root / "记录"
    folder.mkdir(exist_ok=True)
    path = next(path for number in range(1, 1000) if not (path := folder / (name + (f"-{number}" if number > 1 else "") + ".md")).exists())
    path.write_text(text, encoding="utf-8", newline="\n")
    return {"record": str(path), "next": "填好以后跑 python -X utf8 tools/check_records.py 检查格式"}


def record(home: Home, arguments) -> dict:
    """按用例生成一份记录：检查点都列好、环境和版本填好、反馈包一起放进去。结果由执行的人填。"""
    cases = records.load_cases(arguments.root)
    if arguments.case not in cases:
        raise Refused(f"没有用例 {arguments.case}。有：{'、'.join(cases) or '无'}")
    return _write_record(arguments, f"{time.strftime('%Y-%m-%d')}-{arguments.case}-{arguments.by}", lambda: records.draft(
        arguments.case, cases[arguments.case], by=arguments.by, commit=version.commit(), packs=(packs := _handed_in(home, arguments)),
        environment=_environment_line(home, packs)))


def problem(home: Home, arguments) -> dict:
    """不属于哪个用例的问题：想到什么报什么。"""
    return _write_record(arguments, f"{time.strftime('%Y-%m-%d')}-问题-{arguments.by}", lambda: records.draft_problem(
        arguments.title, arguments.text, by=arguments.by, commit=version.commit(), packs=(packs := _handed_in(home, arguments)),
        environment=_environment_line(home, packs)))


def crop(home: Home, arguments) -> dict:
    """从截图里裁一小块，放进记录的「图」里。整屏截图不能交。"""
    from anna.images import read_image, write_image

    image = read_image(arguments.source if arguments.source.is_file() else home.shots / arguments.source.name)
    if image is None:
        raise Refused(f"读不了这张图：{arguments.source}")
    x, y, width, height = arguments.box
    height_all, width_all = image.shape[:2]
    if not (0 <= x < x + width <= width_all and 0 <= y < y + height <= height_all):
        raise Refused(f"裁剪范围出界了，这张图是 {width_all}×{height_all}")
    if width * height > width_all * height_all / 4:
        raise Refused("裁得太大了，最多是整张图的四分之一。只裁有问题的那一小块，避开昵称和聊天")
    path = arguments.root / "记录" / "图" / f"{Path(arguments.name).stem}.png"
    if not write_image(path, image[y:y + height, x:x + width]):
        raise Refused("图没写上")
    return {"image": str(path)}


# ---------------------------------------------------------------- 入口

def _devices():
    """真实的松键动作和热键。"""
    from anna.platform.hotkey import HotkeyListener
    from anna.platform.keys import Keyboard, Win32Keys

    backend = Win32Keys()
    return (Keyboard(backend).up, backend.release_mouse), HotkeyListener(log=_say)


def _look(hwnd: int):
    from anna.ui.workers import look_once
    return look_once(hwnd)


def _box(text: str) -> tuple[int, ...]:
    parts = tuple(int(part) for part in text.split(","))
    if len(parts) != 4 or min(parts) < 0 or 0 in parts[2:]:
        raise argparse.ArgumentTypeError("要写成 左,上,宽,高")
    return parts


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(prog="anna.agent", description="给其他 agent 用的接口，输出是 JSON")
    result.add_argument("--home", type=Path, help="用户文件夹，默认是程序旁边的「用户数据」")
    result.add_argument("--root", type=Path, default=program_folder() / "实测", help="项目里的「实测」文件夹")
    commands = result.add_subparsers(dest="command", required=True)

    def add(name: str, call, text: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=text, description=text)
        command.set_defaults(call=call)
        return command
    add("info", info, "版本、任务和选项、角色、副本")
    command = add("status", status, "游戏窗口、现在在哪个界面、技能栏认出了什么。只看不动")
    command.add_argument("--role", default="", help="按哪个职业认技能栏")
    command.add_argument("--shot", action="store_true", help="把画面存到本机的截图文件夹")
    command = add("settings", change_settings, "看设置，或者用 --set 改一部分")
    command.add_argument("--set", type=json.loads, metavar="JSON")
    command = add("run", run, "跑一个任务，跑完才返回")
    command.add_argument("task", choices=settings.TASKS)
    command.add_argument("--option", type=_option, action="append", default=[], metavar="名字=值", help="这一次用的选项，不写进设置。可以写好几个")
    command.add_argument("--train", default="", metavar="角色", help="训练场实测这个角色")
    command.add_argument("--resume", action="store_true", help="接着上次没做完的轮换")
    command.add_argument("--retries", type=int, default=0, metavar="次数", help="失败后自动重试，连续失败这么多次才放弃。不加就是失败就停")
    command.add_argument("--timeout", type=float, default=7200, help="最多跑多少秒，默认两小时")
    command.add_argument("--odd-size", action="store_true", help="画面尺寸不在支持范围也坚持开始")
    command.add_argument("--diagnose", action="store_true", help="开诊断记录：把游戏画面和程序的判断存进反馈包，只留在本机。不看界面上的设置")
    command.add_argument("--case", default="", help="在测哪个用例")
    command.add_argument("--by", default="agent", help="谁在跑")
    add("stop", stop, "让正在跑的任务停下")
    add("packs", list_packs, "本机的反馈包")
    command = add("record", record, "按用例生成一份实测记录，并把反馈包放进去")
    command.add_argument("--case", required=True)
    command = add("problem", problem, "报一个不属于哪个用例的问题")
    command.add_argument("--title", required=True)
    command.add_argument("--text", required=True, help="看到了什么、本来应该怎样、怎么再现")
    for name in ("record", "problem"):
        commands.choices[name].add_argument("--by", required=True)
        commands.choices[name].add_argument("--pack", action="append", default=[], metavar="名字", help="附上哪个反馈包，last 是最近一次。可以写好几个")
    command = add("crop", crop, "从截图里裁一小块，放进记录里")
    command.add_argument("--from", dest="source", type=Path, required=True, help="截图的路径，或者本机截图文件夹里的文件名")
    command.add_argument("--box", type=_box, required=True, metavar="左,上,宽,高")
    command.add_argument("--name", required=True, help="图的名字，比如 C04-13-门色")
    return result


def main(argv: list[str] | None = None, *, devices=_devices, look=_look) -> int:
    arguments = parser().parse_args(argv)
    arguments.devices, arguments.look = devices, look
    game_window.enable_dpi_awareness()
    try:
        answer = {"ok": True, **arguments.call(Home(arguments.home.resolve()) if arguments.home else Home.default(), arguments)}
    except (Refused, OSError, ValueError) as error:
        answer = {"ok": False, "error": str(error) or type(error).__name__}
    print(json.dumps(answer, ensure_ascii=False, indent=2), flush=True)
    return 0 if answer["ok"] else 1


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
