"""技能组可视化编辑器。

双击打开就能用，改完点「保存」直接写回 `poc/skills/<角色名>.json`，
机器人下次跑就是新配置。

能改的东西：
  - 每个技能组的**按键序列**（增删、上下移）
  - 每一步的**间隔**（组级 gap + 单步 after）
  - 每一步是否要**按住某个方向键**释放（例如 ↓G）
  - 组是否「整组按住前进方向键」
  - 刷图时的**输出循环顺序**（damage → damage → aoe 之类）

运行：
    python tools/skill_editor.py
"""

from __future__ import annotations

import json
import sys
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "poc" / "skills" / "塞特.json"

sys.path.insert(0, str(ROOT / "poc"))
try:
    import skill_presets
    from skill_groups import DIR_KEYS, VK, validate  # noqa: E402
except ImportError:  # 编辑器单独跑时兜底
    VK = {}
    DIR_KEYS = ("UP", "DOWN", "LEFT", "RIGHT")
    validate = lambda *_: []  # noqa: E731

ALL_KEYS = list(VK.keys()) or [
    "SPACE", "Z", "X", "C", "A", "S", "D", "F", "G", "Q", "W", "E", "R", "T",
    "V", "B", "H", "1", "2", "3", "4", "5", "6",
]
ALL_KEYS = sorted(set(ALL_KEYS))
DIR_CHOICES = ["(无)"] + list(DIR_KEYS)

GROUP_ORDER = ["open_buff", "form", "move", "damage", "aoe", "escape", "dodge"]
GROUP_LABEL = {
    "open_buff": "开局 BUFF（进图只放一次）",
    "form": "开局 BUFF（老名字）",
    "move": "赶路 / 位移",
    "damage": "伤害",
    "aoe": "全屏伤害",
    "escape": "强制打断（保命）",
    "dodge": "闪避",
}


def is_group(name: str, v) -> bool:
    if name.startswith("_") or not isinstance(v, dict):
        return False
    return isinstance(v.get("steps"), list) or isinstance(v.get("keys"), list)


def get_steps(g: dict) -> list[dict]:
    raw = g.get("steps")
    if not isinstance(raw, list):
        raw = [{"key": k} for k in (g.get("keys") or []) if isinstance(k, str)]
    out = []
    for s in raw:
        if isinstance(s, str):
            out.append({"key": s})
        elif isinstance(s, dict) and isinstance(s.get("key"), str):
            out.append(dict(s))
    return out


def step_text(i: int, st: dict) -> str:
    key = st.get("key", "?")
    d = st.get("dir")
    head = f"{i + 1:02d}.  [{d}]+{key}" if d else f"{i + 1:02d}.  {key}"
    extra = []
    if st.get("after"):
        extra.append(f"后等 {st['after']}s")
    if st.get("before"):
        extra.append(f"前等 {st['before']}s")
    return head + ("   (" + ", ".join(extra) + ")" if extra else "")


class Editor(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("封印者助手 · 技能组编辑器")
        self.geometry("980x640")
        self.minsize(860, 560)

        self.cfg: dict = {}
        self.current: str | None = None
        self.dirty = False

        self._build_ui()
        self.load()

    # ------------------------------------------------------------ UI

    def _build_ui(self):
        pad = {"padx": 8, "pady": 6}

        top = ttk.Frame(self)
        top.pack(fill="x", **pad)
        ttk.Label(top, text="配置文件：").pack(side="left")
        self.path_var = tk.StringVar(value=str(CONFIG))
        ttk.Entry(top, textvariable=self.path_var, width=58).pack(
            side="left", fill="x", expand=True, padx=(4, 8))
        ttk.Button(top, text="重新载入", command=self.load).pack(side="right")

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, **pad)

        # 左：组列表
        left = ttk.LabelFrame(body, text="技能组")
        left.pack(side="left", fill="y", padx=(0, 8))
        self.group_list = tk.Listbox(left, width=26, height=16,
                                     exportselection=False)
        self.group_list.pack(fill="y", expand=True, padx=6, pady=6)
        self.group_list.bind("<<ListboxSelect>>", self._on_select_group)

        lt = ttk.Frame(left)
        lt.pack(fill="x", padx=6, pady=(0, 6))
        ttk.Button(lt, text="新建组", command=self.new_group).pack(
            side="left", expand=True, fill="x", padx=1)
        ttk.Button(lt, text="删除组", command=self.del_group).pack(
            side="left", expand=True, fill="x", padx=1)

        # 右：编辑区
        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True)

        self.title_var = tk.StringVar(value="（未选择）")
        ttk.Label(right, textvariable=self.title_var,
                  font=("Microsoft YaHei UI", 11, "bold")).pack(
            anchor="w", pady=(0, 6))

        # 组参数
        opts = ttk.LabelFrame(right, text="组参数")
        opts.pack(fill="x", pady=(0, 8))
        row = ttk.Frame(opts)
        row.pack(fill="x", padx=8, pady=6)

        ttk.Label(row, text="每组间隔(秒)").pack(side="left")
        self.gap_var = tk.StringVar(value="0.35")
        ttk.Spinbox(row, from_=0.02, to=3.0, increment=0.01, width=7,
                    textvariable=self.gap_var,
                    command=self._mark_dirty).pack(side="left", padx=(4, 18))

        self.hold_dir_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(row, text="整组按住「前进」方向键",
                        variable=self.hold_dir_var,
                        command=self._mark_dirty).pack(side="left", padx=(0, 18))

        ttk.Label(row, text="重复次数").pack(side="left")
        self.repeat_var = tk.StringVar(value="1")
        ttk.Spinbox(row, from_=1, to=20, width=5, textvariable=self.repeat_var,
                    command=self._mark_dirty).pack(side="left", padx=(4, 0))

        # 步骤列表
        steps_box = ttk.LabelFrame(right, text="按键序列（从上到下依次执行）")
        steps_box.pack(fill="both", expand=True)

        cols = ("step",)
        self.tree = ttk.Treeview(steps_box, columns=cols, show="headings",
                                 height=10)
        self.tree.heading("step", text="步骤")
        self.tree.column("step", width=420)
        self.tree.pack(side="left", fill="both", expand=True,
                       padx=(6, 0), pady=6)
        self.tree.bind("<<TreeviewSelect>>", self._on_select_step)

        sb = ttk.Scrollbar(steps_box, orient="vertical",
                           command=self.tree.yview)
        sb.pack(side="left", fill="y", pady=6)
        self.tree.configure(yscrollcommand=sb.set)

        side = ttk.Frame(steps_box)
        side.pack(side="left", fill="y", padx=6, pady=6)
        for text, cmd in [
            ("添加步骤", self.add_step),
            ("修改步骤", self.edit_step),
            ("删除步骤", self.del_step),
            ("上移", lambda: self.move_step(-1)),
            ("下移", lambda: self.move_step(1)),
        ]:
            ttk.Button(side, text=text, width=10, command=cmd).pack(
                fill="x", pady=2)

        # 备注
        note = ttk.Frame(right)
        note.pack(fill="x", pady=(8, 0))
        ttk.Label(note, text="备注").pack(side="left")
        self.note_var = tk.StringVar()
        ttk.Entry(note, textvariable=self.note_var).pack(
            side="left", fill="x", expand=True, padx=(6, 0))

        # 输出循环
        loop_box = ttk.LabelFrame(self, text="刷图输出循环（按顺序循环执行）")
        loop_box.pack(fill="x", **pad)
        lrow = ttk.Frame(loop_box)
        lrow.pack(fill="x", padx=8, pady=6)
        self.cycle_var = tk.StringVar()
        ttk.Entry(lrow, textvariable=self.cycle_var, width=60).pack(
            side="left", fill="x", expand=True)
        ttk.Label(lrow, text="  用逗号分隔，例如 damage,damage,aoe").pack(
            side="left")

        # 底部按钮
        bottom = ttk.Frame(self)
        bottom.pack(fill="x", **pad)
        self.status = ttk.Label(bottom, text="就绪")
        self.status.pack(side="left")
        ttk.Button(bottom, text="保存", command=self.save).pack(side="right")
        ttk.Button(bottom, text="校验", command=self.check).pack(
            side="right", padx=6)

    # ------------------------------------------------------------ 载入 / 保存

    def load(self):
        path = Path(self.path_var.get())
        if not path.exists():
            messagebox.showerror("找不到文件", str(path))
            return
        try:
            self.cfg = skill_presets.unpack(json.loads(path.read_text(encoding="utf-8")))
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("读取失败", str(exc))
            return

        self.group_list.delete(0, "end")
        names = [n for n, v in self.cfg.items() if is_group(n, v)]
        names.sort(key=lambda n: (GROUP_ORDER.index(n)
                                  if n in GROUP_ORDER else 99, n))
        for n in names:
            label = GROUP_LABEL.get(n, n)
            self.group_list.insert("end", f"{n}  ·  {label}")

        cycle = self.cfg.get("loop", {}).get("attack_cycle", [])
        self.cycle_var.set(",".join(cycle))
        self.dirty = False
        self.current = None
        self.title_var.set("（未选择）")
        self.tree.delete(*self.tree.get_children())

        # 默认选中第一组，省得打开是空白面板
        if names:
            self.group_list.selection_set(0)
            self._on_select_group()

        self.status.config(text=f"已载入 {len(names)} 个技能组")

    def save(self):
        # 把界面上改过的值写回 cfg
        if self.current:
            self._commit_group()

        loop = self.cfg.setdefault("loop", {})
        cycle = [x.strip() for x in self.cycle_var.get().split(",") if x.strip()]
        loop["attack_cycle"] = cycle

        probs = []
        for name, v in self.cfg.items():
            if not is_group(name, v):
                continue
            for st in get_steps(v):
                if st["key"] not in ALL_KEYS:
                    probs.append(f"{name}: 未知键 {st['key']}")
        if probs:
            if not messagebox.askyesno("有可疑配置",
                                       "发现这些问题：\n\n" + "\n".join(probs)
                                       + "\n\n仍要保存吗？"):
                return

        path = Path(self.path_var.get())
        path.write_text(json.dumps(skill_presets.pack(self.cfg), ensure_ascii=False, indent=4),
                        encoding="utf-8")
        self.dirty = False
        self.status.config(text=f"已保存到 {path.name}")
        messagebox.showinfo("保存成功", f"已写入\n{path}")

    def check(self):
        probs = []
        for name, v in self.cfg.items():
            if not is_group(name, v):
                continue
            for st in get_steps(v):
                if st["key"] not in ALL_KEYS:
                    probs.append(f"{name}: 未知键 {st['key']}")
        cycle = [x.strip() for x in self.cycle_var.get().split(",") if x.strip()]
        for n in cycle:
            if not is_group(n, self.cfg.get(n, {})):
                probs.append(f"输出循环引用了不存在的组：{n}")
        if probs:
            messagebox.showwarning("校验发现问题", "\n".join(probs))
        else:
            messagebox.showinfo("校验通过", "配置没问题")

    # ------------------------------------------------------------ 组操作

    def _mark_dirty(self, *_):
        self.dirty = True

    def _selected_name(self):
        sel = self.group_list.curselection()
        if not sel:
            return None
        text = self.group_list.get(sel[0])
        return text.split("  ·  ")[0].strip()

    def _on_select_group(self, _evt=None):
        name = self._selected_name()
        if not name or name == self.current:
            return
        self._commit_group()
        self.current = name
        g = self.cfg[name]
        self.title_var.set(f"{name}  ——  {GROUP_LABEL.get(name, '')}")
        self.gap_var.set(str(g.get("gap", 0.2)))
        self.hold_dir_var.set(bool(g.get("hold_dir", False)))
        self.repeat_var.set(str(g.get("repeat", 1)))
        self.note_var.set(g.get("note", ""))
        self._refresh_steps()

    def _refresh_steps(self):
        self.tree.delete(*self.tree.get_children())
        if not self.current:
            return
        for i, st in enumerate(get_steps(self.cfg[self.current])):
            self.tree.insert("", "end", iid=str(i), values=(step_text(i, st),))

    def _commit_group(self):
        """把右侧面板的值写回当前组。"""
        if not self.current:
            return
        g = self.cfg[self.current]
        try:
            g["gap"] = round(float(self.gap_var.get()), 3)
        except ValueError:
            pass
        try:
            g["repeat"] = max(1, int(float(self.repeat_var.get())))
        except ValueError:
            pass
        g["hold_dir"] = bool(self.hold_dir_var.get())
        note = self.note_var.get().strip()
        if note:
            g["note"] = note
        elif "note" in g:
            del g["note"]

    def new_group(self):
        name = tk.simpledialog.askstring("新建技能组", "组名（例如 burst）：") \
            if hasattr(tk, "simpledialog") else None
        if not name:
            return
        name = name.strip()
        if not name or name in self.cfg:
            messagebox.showwarning("名字冲突", "这个组名已存在")
            return
        self.cfg[name] = {"steps": [], "gap": 0.2, "note": ""}
        self.load()

    def del_group(self):
        name = self._selected_name()
        if not name:
            return
        if not messagebox.askyesno("删除", f"确定删除技能组「{name}」？"):
            return
        del self.cfg[name]
        self.current = None
        self.load()

    # ------------------------------------------------------------ 步骤操作

    def _selected_step(self):
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def _on_select_step(self, _evt=None):
        pass

    def add_step(self):
        if not self.current:
            return
        st = StepDialog(self, None).result
        if st is None:
            return
        steps = get_steps(self.cfg[self.current])
        steps.append(st)
        self.cfg[self.current]["steps"] = steps
        self.cfg[self.current].pop("keys", None)
        self._refresh_steps()
        self.dirty = True

    def edit_step(self):
        idx = self._selected_step()
        if idx is None or not self.current:
            return
        steps = get_steps(self.cfg[self.current])
        st = StepDialog(self, steps[idx]).result
        if st is None:
            return
        steps[idx] = st
        self.cfg[self.current]["steps"] = steps
        self._refresh_steps()
        self.dirty = True

    def del_step(self):
        idx = self._selected_step()
        if idx is None or not self.current:
            return
        steps = get_steps(self.cfg[self.current])
        steps.pop(idx)
        self.cfg[self.current]["steps"] = steps
        self._refresh_steps()
        self.dirty = True

    def move_step(self, delta: int):
        idx = self._selected_step()
        if idx is None or not self.current:
            return
        steps = get_steps(self.cfg[self.current])
        j = idx + delta
        if not (0 <= j < len(steps)):
            return
        steps[idx], steps[j] = steps[j], steps[idx]
        self.cfg[self.current]["steps"] = steps
        self._refresh_steps()
        self.tree.selection_set(str(j))
        self.dirty = True


class StepDialog(tk.Toplevel):
    """添加 / 修改单个步骤。"""

    def __init__(self, master, step: dict | None):
        super().__init__(master)
        self.title("步骤")
        self.resizable(False, False)
        self.result = None
        self.transient(master)
        self.grab_set()

        frm = ttk.Frame(self, padding=12)
        frm.pack(fill="both", expand=True)

        ttk.Label(frm, text="按键").grid(row=0, column=0, sticky="w", pady=4)
        self.key_var = tk.StringVar(value=(step or {}).get("key", "A"))
        ttk.Combobox(frm, textvariable=self.key_var, values=ALL_KEYS,
                     width=12, state="readonly").grid(row=0, column=1, pady=4)

        ttk.Label(frm, text="按住方向").grid(row=1, column=0, sticky="w", pady=4)
        self.dir_var = tk.StringVar(
            value=(step or {}).get("dir") or "(无)")
        ttk.Combobox(frm, textvariable=self.dir_var, values=DIR_CHOICES,
                     width=12, state="readonly").grid(row=1, column=1, pady=4)

        ttk.Label(frm, text="按完后等待(秒)").grid(row=2, column=0,
                                                 sticky="w", pady=4)
        self.after_var = tk.StringVar(
            value=str((step or {}).get("after", 0) or 0))
        ttk.Spinbox(frm, from_=0, to=5, increment=0.05, width=10,
                    textvariable=self.after_var).grid(row=2, column=1, pady=4)

        hint = ttk.Label(
            frm,
            text="「按住方向」用于有形态差异的技能，例如 ↓G 就填 DOWN + G。",
            foreground="#666")
        hint.grid(row=3, column=0, columnspan=2, sticky="w", pady=(8, 0))

        btns = ttk.Frame(frm)
        btns.grid(row=4, column=0, columnspan=2, pady=(12, 0), sticky="e")
        ttk.Button(btns, text="取消", command=self.destroy).pack(side="right")
        ttk.Button(btns, text="确定", command=self._ok).pack(
            side="right", padx=(0, 6))

        self.wait_window(self)

    def _ok(self):
        st = {"key": self.key_var.get()}
        d = self.dir_var.get()
        if d and d != "(无)":
            st["dir"] = d
        try:
            a = float(self.after_var.get())
        except ValueError:
            a = 0.0
        if a > 0:
            st["after"] = round(a, 3)
        self.result = st
        self.destroy()


def main():
    import tkinter.simpledialog  # noqa: F401  让 new_group 能用到

    app = Editor()
    app.mainloop()


if __name__ == "__main__":
    main()
