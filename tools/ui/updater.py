"""检查新版本（不需要额外依赖）。

用户 2026-12-13：以后推了新版本，用户打开软件就能看到更新提示。

## 怎么工作

启动后（和每隔几小时）去 GitHub Release 的公开 API 拿最新 tag：
    GET https://api.github.com/repos/<owner>/<repo>/releases/latest
返回 `{"tag_name": "v1.0.1", "html_url": "...", "body": "..."}`。
拿 `tag_name` 跟本程序的 `APP_VERSION` 比，**比我们大**就提示。

## 没配仓库时

`UPDATE_REPO` 留空 = 不检查（不会打扰用户，也不会报错）。发布时在这里填
`"owner/repo"` 即可；也可以写进 `ui_config.json` 的 `update_repo` 覆盖。

## 为什么不用第三方库

只需要一个 GET，`urllib.request` 就够了；打包 exe 时少一个依赖少一堆坑。
请求超时 3 秒、失败静默（网络不好不能拖慢启动）。
"""

from __future__ import annotations

import json
import re
import urllib.request

#: 发布仓库（"owner/repo"）。留空 = 关闭自动检查。
UPDATE_REPO = "Niitsumob/anna-assistant"
API_URL = "https://api.github.com/repos/{repo}/releases/latest"
TIMEOUT = 3.0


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


def check(repo: str, current: str, timeout: float = TIMEOUT) -> dict | None:
    """查最新版本。有更新返回 `{"version", "url", "notes", "zip"}`，否则 None。

    网络错误、JSON 错误、限流（GitHub 未登录 60 次/小时）一律返回 None ——
    更新提示是锦上添花，不能因为查更新失败影响正常使用。

    `zip` 是发布里第一个 `.zip` 附件的下载地址（直接给软件内更新用）；
    发布没传 zip 时为空字符串，界面就退回「打开下载页」。
    """
    repo = str(repo or "").strip()
    if not repo or "/" not in repo:
        return None
    req = urllib.request.Request(
        API_URL.format(repo=repo),
        headers={"Accept": "application/vnd.github+json",
                 "User-Agent": f"anxiaozhushou/{current}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001
        return None
    tag = str(data.get("tag_name") or "")
    if not is_newer(tag, current):
        return None
    zip_url = ""
    for asset in data.get("assets") or []:
        name = str(asset.get("name") or "")
        if name.lower().endswith(".zip"):
            zip_url = str(asset.get("browser_download_url") or "")
            break
    return {"version": tag,
            "url": str(data.get("html_url") or ""),
            "notes": str(data.get("body") or "")[:800],
            "zip": zip_url}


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
    expect("没配仓库直接跳过", check("", "v1.0.0") is None)
    print(f"\n{'全部通过' if fails == 0 else f'{fails} 个失败'}")
    return fails


if __name__ == "__main__":
    raise SystemExit(_selftest())
