"""连不上服务器时查一遍这台电脑的网络，说出是哪里不通、该怎么办。

一项一项往外查：能不能上网 → 有没有代理 → 找不找得到服务器 → 端口通不通 → 加密连接有没有被换 → 服务器有没有回应。
只是连一下，不带任何用户的内容；进程只看名字，只在本机对照，不发出去。
"""

from __future__ import annotations

import ctypes
import ipaddress
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes
from dataclasses import dataclass
from typing import Callable
from urllib import parse, request

from anna import cloud
from anna.version import VERSION

#: 每一步最多等多久（秒）
TIMEOUT = 5.0
#: 国内一直开着的地址，用来看能不能上网。第一个是数字地址，不用解析，能分出「没网」和「解析坏了」
OUTSIDE = (("223.5.5.5", 443), ("www.baidu.com", 443), ("www.qq.com", 443))
#: 同样开着 8443 端口的别家地址：它们通、我们的不通，就不是用户的网络不让连这个端口
SAME_PORT = (("1.1.1.1", 8443), ("www.cloudflare.com", 8443))
#: Windows 自己用来判断要不要登录网页的地址，正常时内容是固定的
PORTAL, PORTAL_SAYS = "http://www.msftconnecttest.com/connecttest.txt", b"Microsoft Connect Test"
#: 加速器、代理软件接管网络以后，解析出来的都是这一段里的假地址
TAKEN_OVER = ipaddress.ip_network("198.18.0.0/15")
#: 会拦网络、改网络的软件：进程名（小写）→ 名字
MEDDLERS = {
    "360tray.exe": "360安全卫士", "360sd.exe": "360杀毒", "qqpctray.exe": "腾讯电脑管家", "hipstray.exe": "火绒", "hipsdaemon.exe": "火绒",
    "kxetray.exe": "金山毒霸", "avp.exe": "卡巴斯基", "ekrn.exe": "ESET", "avastui.exe": "Avast", "avgui.exe": "AVG", "mcshield.exe": "McAfee",
    "uu.exe": "网易UU加速器", "leigod.exe": "雷神加速器", "xunyou.exe": "迅游加速器", "steam++.exe": "Watt Toolkit",
    "clash.exe": "Clash", "clash for windows.exe": "Clash", "clash-verge.exe": "Clash Verge", "mihomo.exe": "Clash", "verge-mihomo.exe": "Clash Verge",
    "flclash.exe": "FlClash", "v2ray.exe": "v2ray", "v2rayn.exe": "v2rayN", "xray.exe": "Xray", "sing-box.exe": "sing-box", "nekoray.exe": "NekoRay",
    "shadowsocks.exe": "Shadowsocks", "fiddler.exe": "Fiddler", "charles.exe": "Charles",
}
CLOSE_PROXY = "到 Windows「设置 → 网络 → 代理」里把代理关掉"
HOTSPOT = "换成手机热点试试"


@dataclass(frozen=True)
class Item:
    """查过的一项。`good` 是空的表示不算好坏，只是告诉用户。"""

    name: str
    good: bool | None
    text: str


@dataclass(frozen=True)
class Found:
    """查完的结论。`fine` 是现在又能连上了。"""

    text: str
    fine: bool = False


def _reach(host: str, port: int) -> BaseException | None:
    """连一下就断开。连得上返回 None。"""
    try:
        socket.create_connection((host, port), TIMEOUT).close()
    except OSError as problem:
        return problem
    return None


def _any(places) -> list[bool]:
    with ThreadPoolExecutor(len(places)) as pool:
        return [problem is None for problem in pool.map(lambda place: _reach(*place), places)]


def _portal() -> bool:
    """现在的网络是不是要先在网页里登录（酒店、学校、公司）。"""
    try:
        with request.build_opener(request.ProxyHandler({})).open(PORTAL, timeout=TIMEOUT) as answer:
            return PORTAL_SAYS not in answer.read(4096)
    except (OSError, ValueError):
        return False
    except Exception:  # noqa: BLE001  登录网页回的东西可能不合规矩，那也说明不了什么
        return False


class _Process(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD), ("heap", ctypes.c_size_t), ("module", wintypes.DWORD),
                ("threads", wintypes.DWORD), ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD), ("name", wintypes.WCHAR * 260)]


def _running() -> set[str]:
    """正在运行的程序的文件名（小写）。"""
    kernel = ctypes.WinDLL("kernel32")
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.Process32FirstW.argtypes = kernel.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_Process))
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)            # 2：只要进程的清单
    if snapshot in (None, ctypes.c_void_p(-1).value):
        return set()
    names, one = set(), _Process()
    one.size = ctypes.sizeof(one)
    try:
        more = kernel.Process32FirstW(snapshot, ctypes.byref(one))
        while more:
            names.add(one.name.lower())
            more = kernel.Process32NextW(snapshot, ctypes.byref(one))
    finally:
        kernel.CloseHandle(snapshot)
    return names


def _meddlers() -> list[str]:
    try:
        running = _running()
    except (AttributeError, OSError):
        return []
    return list(dict.fromkeys(name for process, name in MEDDLERS.items() if process in running))


def look(say: Callable[[Item], object], address: str = "") -> Found:
    """从头查一遍，查完一项就用 `say` 说一项，最后返回结论。最多十几秒。"""
    address = address or cloud.URL
    parts = parse.urlsplit(address)
    host, port = parts.hostname or "", parts.port or 443

    with ThreadPoolExecutor(1) as pool:                 # 两样一起查，没网的时候少等几秒
        asked = pool.submit(_portal)
        by_number, *by_name = _any(OUTSIDE)
        login = asked.result()
    online = by_number or any(by_name)
    if login:
        say(Item("上网", False, "要先在网页里登录"))
    else:
        say(Item("上网", online, "正常" if online else "连不上任何网站"))

    used = cloud.proxy(address)
    alive = False
    if used:
        at = parse.urlsplit("//" + used)
        alive = _reach(at.hostname or "", at.port or 80) is None
        say(Item("系统代理", None if alive else False, f"开着（{used}）" if alive else f"设了 {used}，代理软件没在运行"))
    else:
        say(Item("系统代理", True, "没有设"))

    trouble = _straight(say, host, port, online, any(by_name))
    if used:
        try:
            cloud.knock_as_usual(address, TIMEOUT)
        except Exception as problem:  # noqa: BLE001  各种断法都算不通
            say(Item("经过代理", False, f"连不上服务器（{cloud.mark(problem)}）"))
            if not trouble:
                return Found(f"点「重试」，会绕过系统代理直接连。经过代理（{used}）连不上，"
                             + ("" if alive else "它的软件已经退出了，设置还留着，") + f"用不到就{CLOSE_PROXY}", fine=True)
            trouble += f"。系统代理（{used}）也连不上，用不到就{CLOSE_PROXY}"
        else:
            say(Item("经过代理", True, "能连上服务器"))
            trouble = ""                # 平时就是这样连的，这样能通就行
    if trouble and online and cloud.astray(address):
        try:
            cloud.knock(host, port, TIMEOUT, cloud.SPARE)
        except Exception as problem:  # noqa: BLE001  各种断法都算不通
            say(Item("备用地址", False, f"也连不上（{cloud.mark(problem)}）"))
        else:
            say(Item("备用地址", True, "能连上服务器"))
            return Found("这台电脑把服务器的地址解析错了。点「重试」，会直接连正确的地址", fine=True)
    if trouble and online and cloud.relayed(address):
        try:
            good = cloud.knock(host, port, TIMEOUT, cloud.RELAY) < 500
        except Exception:  # noqa: BLE001  各种断法都算不通
            good = False
        say(Item("备用线路", good, "能连上服务器" if good else "也不通"))
        if good:
            return Found("平常的线路不通，备用线路是好的。点「重试」，会自动走备用线路", fine=True)
    if login and trouble:
        return Found("现在的网络要先登录才能用：打开浏览器随便开一个网页，按提示登录，再点「重试」")
    if trouble and not online:
        return Found("电脑现在上不了网。看看网线、无线网有没有连好，能打开网页了再点「重试」")
    return Found(trouble) if trouble else Found("现在能连上服务器了，刚才可能是网络断了一下。点「重试」", fine=True)


def _straight(say: Callable[[Item], object], host: str, port: int, online: bool, names_work: bool) -> str:
    """不经过代理，一步一步连到服务器。返回哪里不对、该怎么办，全都通就是空的。"""
    try:
        where = [found[4][0] for found in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
    except (OSError, UnicodeError) as problem:
        say(Item("服务器地址", False, f"找不到（{cloud.mark(problem)}）"))
        if online and not names_work:
            return f"电脑的 DNS 坏了，什么网址都解析不了。把 DNS 改成 223.5.5.5，或者{HOTSPOT}"
        return f"现在的网络找不到服务器的地址，别的网站是好的。把 DNS 改成 223.5.5.5，或者{HOTSPOT}"
    spot = ipaddress.ip_address(where[0].split("%")[0])
    taken = spot in TAKEN_OVER if spot.version == 4 else False
    if (spot.is_loopback or spot.is_unspecified) and host not in ("localhost", str(spot)):
        say(Item("服务器地址", False, f"被指到了本机（{spot}）"))
        return f"服务器的地址在这台电脑上被改掉了，多半是 hosts 文件或者去广告的软件改的。删掉 hosts 里带 {host} 的那一行，或者关掉那个软件"
    say(Item("服务器地址", None if taken else True, f"被加速器或者 VPN 接管了（{spot}）" if taken else f"找到了（{spot}）"))

    if problem := _reach(host, port):
        say(Item(f"{port} 端口", False, f"连不上（{cloud.mark(problem)}）"))
        return _blame(say, problem, port, taken, online)
    say(Item(f"{port} 端口", True, "通的"))

    try:
        status = cloud.knock(host, port, TIMEOUT)
    except Exception as problem:  # noqa: BLE001  各种断法都算不通
        maker = getattr(problem, "maker", "")
        say(Item("加密连接", False, (f"被换掉了，证书是「{maker}」的" if maker else "没建立起来") + f"（{cloud.mark(problem)}）"))
        return _blame(say, problem, port, taken, online)
    say(Item("加密连接", True, "正常"))
    if status >= 500:
        say(Item("服务器回应", False, f"出错了（{status}）"))
        return "服务器自己出了问题，不是这台电脑的原因。过几分钟再试，一直这样就在群里说一声"
    say(Item("服务器回应", True, "正常"))
    return ""


def _blame(say: Callable[[Item], object], problem: BaseException, port: int, taken: bool, online: bool) -> str:
    """连接断在半路了：能分清是谁的就说清楚，电脑上有会拦网络的软件就点名。"""
    around = _meddlers()
    if around:
        say(Item("可能有关的软件", None, "、".join(around)))
    names = f"先退出正在运行的 {'、'.join(around)} 再试。" if around else ""
    if taken:
        return f"加速器或者 VPN 接管了网络，经过它连不到服务器。退出它再点「重试」{'（正在运行的有：' + '、'.join(around) + '）' if around else ''}"
    if online and isinstance(problem, (TimeoutError, ConnectionRefusedError)):
        if any(_any(SAME_PORT)):
            say(Item(f"别家的 {port} 端口", True, "能连上"))
            return f"电脑的网络是好的，{port} 端口也没有被拦，是到服务器这一段不通，或者服务器正在重启。过几分钟再试，一直这样就{HOTSPOT}，还不行在群里说一声"
        say(Item(f"别家的 {port} 端口", False, "也连不上"))
        return f"{names}多半是现在的网络或者防火墙不让连 {port} 端口。{HOTSPOT}"
    if maker := getattr(problem, "maker", ""):
        return f"加密连接被「{maker}」换掉了。退出这个软件，或者关掉它检查加密网页的功能，再点「重试」"
    return names + cloud.why(problem, port)


class Check:
    """在后台查。`items` 是查到现在的几项，`found` 有了就是查完了。线程不拦着程序退出。"""

    def __init__(self, look=look) -> None:
        self.items: list[Item] = []
        self.found: Found | None = None
        self._look = look
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        try:
            self.found = self._look(self.items.append)
        except Exception as problem:  # noqa: BLE001  查的时候自己出错，也要有个结果
            self.found = Found(f"没查出来（{type(problem).__name__}）。关掉加速器、VPN 再试，还不行就{HOTSPOT}")

    def text(self) -> str:
        """复制出去给别人看的全文。"""
        lines = [f"安娜小助手 {VERSION} 连接检测 {time.strftime('%Y-%m-%d %H:%M:%S')}"]
        lines += [f"{ {True: '[正常]', False: '[不通]', None: '[注意]'}[item.good]} {item.name}：{item.text}" for item in list(self.items)]
        return "\n".join(lines + ([f"结论：{self.found.text}"] if self.found else []))
