"""检查新版本（不需要额外依赖）。

用户 2026-12-13：以后推了新版本，用户打开软件就能看到更新提示。

## 怎么工作

去 GitHub Release 的公开 API 拿最新 tag：
    GET https://api.github.com/repos/<owner>/<repo>/releases/latest
返回 `{"tag_name": "v1.0.1", "html_url": "...", "body": "..."}`。
拿 `tag_name` 跟本程序的 `APP_VERSION` 比，**比我们大**就提示。

## 国内网络

api.github.com 在国内经常连不上/超时。所以按顺序试多个入口，
第一个成功的就用：
    1. api.github.com（官方）
    2. gh-proxy.com 等公共反代（GitHub 镜像）
    3. api.kkgithub.com（GitHub API 镜像）

## 手动点「检查更新」和后台自动查的区别

后台查：失败静默（不能打扰用户，也不拖慢启动）。
手动查：调用方拿到 `CheckResult`，**不管成功失败都要给用户反馈** ——
用户 2026-12-13 反馈「点了更新没反应」，就是因为以前失败时什么都不显示。
"""

from __future__ import annotations

import json
import re
import urllib.request

#: 发布仓库（"owner/repo"）。留空 = 关闭自动检查。
UPDATE_REPO = "Niitsumob/anna-assistant"

#: 按顺序尝试的 API 入口（{repo} 会被替换）。
#: 官方优先；后面的镜像用于国内网络环境。
API_URLS = [
    "https://api.github.com/repos/{repo}/releases/latest",
    "https://gh-proxy.com/https://api.github.com/repos/{repo}/releases/latest",
    "https://api.kkgithub.com/repos/{repo}/releases/latest",
]
TIMEOUT = 3.0


class CheckResult:
    """一次检查的结果。`status` 是给界面看的：

    - ``new``       发现新版本（`info` 有值）
    - ``latest``    已是最新（`current` 有值）
    - ``no_repo``   没配置仓库
    - ``error``     网络/解析失败（`error` 有值）
    """

    def __init__(self, status: str, info: dict | None = None,
                 current: str = "", error: str = ""):
        self.status = status
        self.info = info or {}
        self.current = current
        self.error = error

    def __repr__(self) -> str:  # 调试用
        return f"CheckResult({self.status!r}, {self.info.get('version')!r})"


def _parse_version(text: str) -> tuple[int, ...] | None:
    """`v1.2.3` / `1.2.3-beta` → (1, 2, 3)。认不出返回 None。"""
    m = re.search(r"(\d+(?:\.\d+)*)", str(text or ""))
    if not m:
        return None
    return tuple(int(x) for x in m.group(1).split("."))


def is_newer(latest: str, current: str) -> bool:
    """`latest` 是否比 `current` 新（按数字段逐位比，缺位补 0）。"""
    a, b = _parse_version(latest), _parse_version(current)
    if a is None or b is None:
        return False
    n = max(len(a), len(b))
    a = a + (0,) * (n - len(a))
    b = b + (0,) * (n - len(b))
    return a > b


def check_detailed(repo: str, current: str,
                   timeout: float = TIMEOUT) -> CheckResult:
    """查最新版本，返回带状态的结果（手动检查按钮用这个）。"""
    repo = str(repo or "").strip()
    if not repo or "/" not in repo:
        return CheckResult("no_repo", current=current)
    last_err = ""
    for tpl in API_URLS:
        url = tpl.format(repo=repo)
        req = urllib.request.Request(
            url,
            headers={"Accept": "application/vnd.github+json",
                     "User-Agent": f"anxiaozhushou/{current}"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
        except Exception as exc:  # noqa: BLE001
            last_err = f"{type(exc).__name__}: {exc}"
            continue
        tag = str(data.get("tag_name") or "")
        if not tag:
            last_err = "接口返回里没有 tag_name"
            continue
        if not is_newer(tag, current):
            return CheckResult("latest", current=current)
        # 优先「代码包」（-code.zip，约 6 MB）：只含 exe/脚本/配置，
        # 用户本地已有的 Python 运行时和素材不动。没有代码包再退回完整包。
        code_url = full_url = ""
        for asset in data.get("assets") or []:
            name = str(asset.get("name") or "")
            if not name.lower().endswith(".zip"):
                continue
            url_ = str(asset.get("browser_download_url") or "")
            if name.lower().endswith("-code.zip") and not code_url:
                code_url = url_
            elif not full_url:
                full_url = url_
        return CheckResult("new", info={
            "version": tag,
            "url": str(data.get("html_url") or ""),
            "notes": str(data.get("body") or "")[:800],
            "zip": code_url or full_url,
            "code_only": bool(code_url),
        }, current=current)
    return CheckResult("error", current=current, error=last_err or "网络不可用")


def check(repo: str, current: str, timeout: float = TIMEOUT) -> dict | None:
    """后台自动检查用：有更新返回 `{"version", "url", "notes", "zip"}`，否则 None。

    失败一律 None —— 启动时的静默检查不能打扰用户。
    """
    r = check_detailed(repo, current, timeout)
    return r.info if r.status == "new" else None


def _selftest() -> int:
    fails = 0

    def expect(name, cond, extra=""):
        nonlocal fails
        if cond:
            print(f"  [ok] {name}")
        else:
            fails += 1
            print(f"  [FAIL] {name} {extra}")

    expect("v1.0.1 比 v1.0.0 新", is_newer("v1.0.1", "v1.0.0"))
    expect("v1.0.0 不比 v1.0.0 新", not is_newer("v1.0.0", "v1.0.0"))
    expect("v1.0 不比 v1.0.0 新（缺位补 0）", not is_newer("v1.0", "v1.0.0"))
    expect("v2 比 v1.9.9 新", is_newer("v2", "v1.9.9"))
    expect("带后缀也能解析", _parse_version("1.2.3-beta") == (1, 2, 3))
    expect("乱码不抛异常", not is_newer("abc", "v1.0.0"))
    expect("没配仓库返回 no_repo", check_detailed("", "v1.0.0").status == "no_repo")
    expect("多入口列表非空", len(API_URLS) >= 1)
    bad = CheckResult("error", error="x")
    expect("错误结果带原因", bad.error == "x")
    print(f"\n{'全部通过' if fails == 0 else f'{fails} 个失败'}")
    return fails


if __name__ == "__main__":
    raise SystemExit(_selftest())
