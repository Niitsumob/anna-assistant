# 封印者日常助手 —— 工程骨架

基于 MaaFramework v5.16.1 + MaaPracticeBoilerplate 结构。

```
closers-maa/
├─ assets/
│  ├─ interface.json              PI V2 主文件
│  ├─ tasks/                      PI 片段（import 引入）
│  └─ resource/                   主资源包
│     ├─ default_pipeline.json
│     ├─ pipeline/{Common,Daily,Dungeon,Combat}/*.json
│     └─ image/                  模板图，目录与 pipeline 同构
├─ agent/                         Python AgentServer
│  ├─ main.py                     版本校验 → start_up
│  ├─ custom/action/              EnvCheck / HoldUntil / CombatRunner / RotationRunner
│  ├─ custom/recognition/
│  ├─ combat/                     战斗引擎
│  └─ common/                     状态文件、看门狗、前台守卫
├─ tests/
│  ├─ screens/<模块>/*.png        720p 截图集（回归用）
│  └─ cases/*.json                回归用例
├─ tools/
│  ├─ stub_controller.py          离线测试用的桩控制器
│  └─ offline_reco.py             离线识别回归运行器
└─ docs/
   ├─ poc.md                      M0 实测记录
   ├─ 环境基线.md
   └─ 键位表.md
```

## 现状

- **M0 部分完成**：截图方式、输入方式已实测，游戏在后半夜画面冻结，详见 `docs/poc.md`。
- **M1 骨架**：pipeline、interface.json、回归运行器、Agent 骨架在搭建中。

## 快速开始

```powershell
# 安装依赖（注意：包名 maafw，导入名 maa）
python -m pip install -r requirements.txt

# 离线识别回归（不需要游戏）
python tools/offline_reco.py --cases tests/cases/common.json
```
