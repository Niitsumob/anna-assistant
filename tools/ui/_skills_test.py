"""技能组编辑器的逻辑自测（不弹窗口，改的是配置文件的副本）。

覆盖 2026-12-11 拆分后的结构：一份 `SkillModel` + 两个视图
（`SkillGroupEditor` 组列 / `SkillOrderEditor` 释放顺序），
验证「两边改的是同一份 cfg、保存时一起落盘」。

    python tools/ui/_skills_test.py <临时文件路径>
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from PySide6.QtWidgets import QApplication  # noqa: E402

from tools.ui import skills as S  # noqa: E402


def main() -> int:
    app = QApplication(sys.argv)
    tmp = Path(sys.argv[1])
    tmp.write_text(json.dumps({
        "damage": {"steps": ["Q", "W"], "gap": 0.25},
        "open_buff": {"enabled": True, "steps": ["A"]},
        "loop": {"attack_cycle": ["damage"]},
    }), encoding="utf-8")

    model = S.SkillModel(tmp)
    groups = S.SkillGroupEditor(model)
    order = S.SkillOrderEditor(model)
    app.processEvents()
    print(f"组数={groups.group_list.count()}  当前={groups.current}")
    assert groups.group_list.count() == 2
    assert groups.cfg is order.cfg is model.cfg, "两个视图必须共用同一份 cfg"

    # 1) 选中一个组，参数应跟着变
    groups._select("damage")
    app.processEvents()
    assert groups.current == "damage"
    assert groups.step_list.count() == 2

    # 2) 组间间隔改动不覆盖已有组内间隔
    groups.speed.spins[1].setValue(0.15)
    app.processEvents()
    print(f"dirty={model.dirty}  gap={model.cfg['damage']['gap']} "
          f"standard={model.cfg['_seconds'][1]}")
    assert model.dirty
    assert abs(model.cfg["damage"]["gap"] - 0.25) < 1e-9
    assert abs(model.cfg["_seconds"][1] - 0.15) < 1e-9

    # 3) 按键顺序：上移 / 下移
    groups.step_list.setCurrentRow(0)
    groups._move_step(1)
    app.processEvents()
    steps = S._steps(model.cfg["damage"])
    print(f"第一键现在={steps[0]['key']} 第二键={steps[1]['key']}")
    assert steps[0]["key"] == "W" and steps[1]["key"] == "Q"
    groups._move_step(-1)

    # 4) 加个新组并写进释放顺序（组列表在列里，顺序在卡片里）
    model.cfg["burst"] = {"steps": [{"key": "R"}, {"key": "T"}], "gap": 0.2,
                          "cooldown": 9.0, "note": "自测加的"}
    model.mark_dirty()
    groups._reload_all(keep="burst")
    app.processEvents()
    order._order_append(order.attack_list, "burst")
    app.processEvents()
    print(f"输出循环={[order.attack_list.item(i).text()
                     for i in range(order.attack_list.count())]}")

    # 5) 保存并回读：两份改动（组内的 gap、组间的 group_gap）一起落盘
    ok = model.save()
    print(f"保存={ok}")
    cfg = S.presets.unpack(json.loads(tmp.read_text(encoding="utf-8")))
    print(f"damage.gap={cfg['damage']['gap']} standard={cfg['_seconds'][1]} "
          f"attack_cycle={cfg['loop']['attack_cycle']}")
    assert ok
    assert abs(cfg["damage"]["gap"] - 0.25) < 1e-9
    assert abs(cfg["_seconds"][1] - 0.15) < 1e-9
    assert "burst" in cfg["loop"]["attack_cycle"]
    assert not model.dirty

    # 6) 运行时能读回来，并且 group_gap / 开局 BUFF 都对
    import importlib
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "poc"))
    import skill_groups as SG
    importlib.reload(SG)
    problems = SG.validate(tmp)
    print(f"校验问题={problems}")
    cfg2 = SG.load_config(tmp)
    print(f"standard={cfg2['_seconds'][1]} "
          f"enabled={cfg2['open_buff'].get('enabled')}")

    class FakeCtrl:  # GroupRunner 只要有个 ctrl 占位，group_gap 不碰键
        pass

    r = SG.GroupRunner(FakeCtrl(), cfg2)
    print(f"runner.standard={r.cfg['_seconds'][1]}  open_buff={r.open_buff_name()}")
    assert abs(r.cfg['_seconds'][1] - 0.15) < 1e-6
    assert r.open_buff_name() == "open_buff"
    assert not problems, problems

    # 7) 每角色技能组：切到「不存在的角色文件」→ 空配置、不落盘、也不算脏
    char_dir = tmp.parent / "closers_skill_test_char"
    if char_dir.exists():
        shutil.rmtree(char_dir, ignore_errors=True)
    char_dir.mkdir(parents=True, exist_ok=True)
    target = char_dir / "某角色.json"
    ok = model.switch_to(target, ask=False)
    print(f"切到角色配置={ok} 路径={model.path.name} seeded={model.seeded} "
          f"dirty={model.dirty} 文件存在={target.exists()}")
    assert ok and model.path == target and model.seeded
    assert not model.dirty, "只是切过去看一眼，不能算未保存改动"
    assert not target.exists(), "还没保存就不该凭空建文件"
    assert not model.group_names()
    assert not groups.step_list.count() and not order.attack_list.count()

    # 8) 首次为该角色建组并保存
    model.cfg["damage"] = {"steps": ["R"], "gap": 0.31}
    model.cfg["loop"]["attack_cycle"] = ["damage"]
    model.reloaded.emit()
    model.mark_dirty()
    saved = model.save()
    print(f"保存到角色配置={saved} 文件存在={target.exists()}")
    assert saved and target.exists()
    again = json.loads(target.read_text(encoding="utf-8"))
    assert abs(again["damage"]["gap"] - 0.31) < 1e-9
    assert not model.seeded and not model.dirty

    # 9) 有脏改动 + 不确认 → 切不走（保护改动）；清掉后能切回原角色
    model.mark_dirty()
    blocked = not model.switch_to(tmp, ask=False)
    assert blocked, "有未保存改动时不应该悄悄切走"
    model.dirty = False
    assert model.switch_to(tmp, ask=False)
    assert model.path == tmp
    print("每角色技能组：OK")
    shutil.rmtree(char_dir, ignore_errors=True)

    print("OK 全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
