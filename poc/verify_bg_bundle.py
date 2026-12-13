"""验证 resource_bg 覆写包：必须和主资源包**一起**加载才有效。

MaaFramework 的覆写包是「在主资源包之上再叠一层」，单独加载会因为引用了
主包里的节点名而校验失败（实测：`Invalid next node name [node.name=Goto_Town_Check]`）。

所以测试方法是：先加载 resource，再加载 resource_bg，然后对比节点是否被覆写。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "closers-maa" / "tools"))

from maa.resource import Resource  # noqa: E402

MAIN = ROOT / "closers-maa" / "assets" / "resource"
BG = ROOT / "closers-maa" / "assets" / "resource_bg"


def main() -> int:
    r = Resource()
    if not r.post_bundle(str(MAIN)).wait().succeeded:
        print("主资源包加载失败")
        return 1
    before = set(r.node_list)
    print(f"主资源包：{len(before)} 个节点")

    if not r.post_bundle(str(BG)).wait().succeeded:
        print("覆写包加载失败")
        return 1
    after = set(r.node_list)
    print(f"叠加覆写包：{len(after)} 个节点")

    added = after - before
    print(f"新增节点 {len(added)} 个：{sorted(added)}")

    # 验证覆写生效
    checks = [
        ("Key_Escape", "enabled", False),
        ("Key_Inventory", "enabled", False),
        ("Goto_Town_CloseMenu", "enabled", False),
    ]
    ok = True
    for node, field, want in checks:
        try:
            data = r.get_node_data(node)
            got = data.get(field)
            good = got == want
            ok &= good
            print(f"  {'PASS' if good else 'FAIL'} {node}.{field} = {got}（期望 {want}）")
        except Exception as exc:  # noqa: BLE001
            ok = False
            print(f"  FAIL {node}: {exc}")

    # Goto_Town 的 next 应该不再包含 CloseMenu
    try:
        gt = r.get_node_data("Goto_Town")
        names = [n["name"] if isinstance(n, dict) else n for n in gt.get("next", [])]
        good = "Goto_Town_CloseMenu" not in " ".join(str(n) for n in names)
        ok &= good
        print(f"  {'PASS' if good else 'FAIL'} Goto_Town.next = {names}")
    except Exception as exc:  # noqa: BLE001
        ok = False
        print(f"  FAIL Goto_Town: {exc}")

    print()
    print("覆写包生效" if ok else "覆写包未生效")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
