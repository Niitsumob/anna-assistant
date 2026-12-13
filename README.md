# 安娜小助手

封印者（CLOSERS）自动化助手 —— PySide6 图形界面 + MaaFramework 识别 + 波动门筛选刷图。

## 功能

- **日常挂机**：刷图、每日任务、邮件、签到、奖励领取、健康检查
- **波动门筛选**：识别 6 种门色（蓝/绿/黄/红/紫/彩）与门内奖励图标，按用户配置的奖励优先级自动选门
- **技能组编辑**：从游戏读取角色技能栏，自定义技能释放顺序与按键
- **运行日志**：每轮结束按门色高亮显示各角色获得的波动门奖励
- **安全保护**：分辨率不对时提示、全局强制中止热键（默认 F9，可自定义）
- **自动更新**：启动时检查 GitHub Release，有新版本弹窗提示

## 运行环境

- Windows 10/11 64 位
- 游戏客户端窗口 **1280×720（16:9）**，窗口模式下运行
- 助手与游戏均需**以管理员身份运行**（游戏反作弊要求，否则无法发送按键）
- 打包版运行 `poc/` 内的自动化脚本时需要系统安装 **Python 3.12**（依赖 `maa`、`opencv-python`、`numpy`）

## 安装

从 [Releases](../../releases) 下载 `安娜小助手.zip`，解压后双击 `安娜小助手.exe` 启动。
配置与识别模板都在解压目录内，升级时覆盖即可（`poc/ui_config.json` 会保留）。

## 源码结构

```
entry_main.py           打包入口（PyInstaller 调用）
build_release.py        一键构建便携版 + zip
tools/ui/               界面层（PySide6）
  app.py                主窗口、任务卡片、运行调度
  hotkey.py             Win32 全局热键（WM_HOTKEY）
  updater.py            GitHub Release 版本检查
  skills.py             技能组编辑器
  gate_filter_panel.py  波动门奖励筛选面板（拖拽优先级）
  widgets.py / theme.py 通用控件与主题
poc/                    自动化脚本（由系统 Python 执行）
  dungeon_farm.py       刷图主流程
  dungeon_gate.py       波动门交互（选门/领取奖励）
  gate_filter.py        波动门决策层
  gate_scan.py          门上奖励图标识别
  farm_rotate.py        多角色轮转
  skill_groups.py       技能组数据
  keys.py               键码表（DirectInput scancode）
  assets/               识别模板与图标（catalog_icons、characters…）
closers-maa/            MaaFramework 工程骨架（pipeline / agent / 回归集）
docs/                   开发与交接文档
```

## 说明

- 本工具仅供个人学习与自动化技术研究使用，请遵守游戏服务条款。
- 更新检测读取 `https://api.github.com/repos/Niitsumob/anna-assistant/releases/latest`，只读、无遥测。
