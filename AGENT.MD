# AGENT.MD

本文件记录 `anna-assistant` 当前阶段的架构、开发规范与协作约定，供后续开发者和 AI 代理直接遵循。

## 1. 项目定位

- **目标**：基于 **MaaFramework（Pipeline v2 + Project Interface V2）** 的《封印者（CLOSERS）》自动化项目，最终通过官方通用 UI **MXU** 运行与分发。
- **原则**：
  - 常规识别、点击、滚动、按键与流程调度**一律收束到 MaaFW Pipeline JSON**，避免重新在 Python 中手写 `while` 状态循环。
  - 仅在内置算法/动作确实无法覆盖时（如战斗循环、角色面板头像/昵称校验、波动门奖励筛选）使用 `CustomRecognition` / `CustomAction`。
  - 原自维护 PySide6 UI 与 PyInstaller 打包脚本已移除；`poc/` 仅作历史实现参考，**不再新增对 `poc/` 的依赖**。

## 2. 目录结构

```text
.github/workflows/
  check.yml                  CI：依赖安装、Pipeline 校验、Agent 单测
  install.yml                CI：拉取 MaaFramework + MXU 打包 win-x86_64 Release
closers-maa/
  agent/
    main.py                  Agent 入口（管理员检查、版本校验、Custom 注册）
    common/                  通用工具（foreground / image_io / state_store / watchdog）
    custom/action/           EnvCheck / FatalStop / CombatRunner / RotationRunner / wavegate_stubs
    custom/recognition/      wavegate_stubs
  assets/
    interface.json           PI V2 主配置（唯一默认控制器 + 任务与 option）
    resource/
      default_pipeline.json  Pipeline v2 全局默认属性
      model/ocr/             PP-OCRv6 模型（本地存放，已 gitignore）
      image/                 识别模板（重构校准期间按需补齐）
      pipeline/
        Common/              Nav.json / Popup.json / Scene.json
        Daily/               Daily.json（总调度）/ Mail.json / Reward.json / SignIn.json
        Dungeon/             WaveGate.json
  requirements.txt           Agent 运行与测试依赖（maafw>=5.16.1）
  tests/agent/               Agent 单元测试（pytest）
  tools/                     offline_reco.py / stub_controller.py
tools/
  install.py                 按 MaaPracticeBoilerplate 规范打包至 install/
  validate_pipeline.py       校验 JSON、Resource 加载、引用、锚点、枚举、注册表
  requirements.txt           工具脚本依赖（json-with-comments）
poc/                         历史 PoC 代码（仅参考，勿继续耦合）
```

## 3. 环境与常用命令

- **Python 环境**：`E:\MiniForge\envs\torch\python.exe`（已装 `maafw v6.0.0`、`pytest`、`pyyaml`、`Pillow`、`numpy`）。
- **校验 Pipeline 与资源包**：
  ```powershell
  E:\MiniForge\envs\torch\python.exe tools/validate_pipeline.py
  ```
- **运行 Agent 单元测试**（该环境下需禁用 `debugging` 插件以避免 `select.pyd` DLL 冲突）：
  ```powershell
  E:\MiniForge\envs\torch\python.exe -m pytest -p no:debugging closers-maa/tests/agent -v
  ```
- **校验 CI YAML**：
  ```powershell
  E:\MiniForge\envs\torch\python.exe -c "import yaml; [yaml.safe_load(open(f, encoding='utf-8')) for f in ('.github/workflows/check.yml', '.github/workflows/install.yml')]"
  ```

## 4. 控制器与分辨率规范

- **唯一控制器**：`closers-maa/assets/interface.json` 中仅保留 **`Win32-Background`** 作为默认控制器，所有任务统一绑定 `["Win32-Background"]`。
- **用户已配置完成的 `win32` 属性不要擅自改动**（当前为 `ScreenDC` / `SendMessageWithCursorPos` / `Seize`、`display_short_side: 1080`、`permission_required: true`）。
- **实测经验**：
  - 游戏进程 `CW.exe` 以管理员身份运行，非提权进程会被 UIPI 拦截（`error=5`），因此始终申请管理员权限。
  - 实测仍需保持游戏在前台运行；`SendMessageWithCursorPos` 下应使用原生 `Action: Click`，**不要**拆成 `touch_move` → `touch_down` → `touch_up`（光标复位会误触拖动面板）。
  - `display_short_side: 1080` 下 PP-OCRv6 识别精度显著高于 720p。
  - `EnvCheck` 默认放行 `>= 1280×720` 且宽高比接近 `16:9`（容差 `0.08`，兼容 `2560×1400` 等无边框客户区）的分辨率；若需严格相等可传 `allow_scaling: false`。

## 5. Pipeline v2 编写规范

参考 MaaFramework 固定文档提交：
`https://github.com/MaaXYZ/MaaFramework/tree/d1a1f5aae10c9201a5b243b3c1ea7d7c1e479ca4/docs/zh_cn`

- 统一使用 **Pipeline v2** 结构：`recognition: { "type": "...", "param": {...} }`、`action: { "type": "...", "param": {...} }`。
- 禁用已废弃的 `is_sub` / `interrupt`，统一使用 `[JumpBack]` 与 `[Anchor]`。
- **`[JumpBack]` 不可写在 `on_error` 中**（文档明确在错误处理路径不回跳）。
- **`Scroll` 动作**：Windows 标准滚轮每格 `120`（`WHEEL_DELTA`），向下滚动 5 格写 `dx: 0, dy: -600`。
- **`ColorMatch` 动作**：`method: 4` 为 **RGB**（非 BGR），`method: 40` 为 **HSV**。
- **使用 `max_hit` 防死循环**：带 `[JumpBack]` 的循环节点必须设置合理的 `max_hit` 与退出条件（及必要的 `on_error`），避免在无法清空的状态下卡死。
- **避免空 `next` 或空锚点导致的异常**：条件插槽全被禁用或末尾回调时，需指向明确的收尾节点（如 `Daily_Finish`），防止超时或 `error handling loop detected`。

## 6. 任务解耦与协作工作流

1. **先出文字逻辑稿，确认后再改 JSON**：重构新模块前先梳理现有流程与问题，给出文字逻辑链并确认关键决策（按键/鼠标、上限、退出条件、是否留兜底），用户确认后再写入文件。
2. **手动校准占位规范**：涉及需要校准坐标/文本的节点时，统一先写入占位值交由用户使用工具手动校准：
   - `roi` / `target`：`[0, 0, 0, 0]`
   - OCR `expected`：`""`（用户已明确给出的关键字可直接填入，如 `"月签到"`）
3. **任务与子任务解耦（PI V2 `checkbox` + `[Anchor]`）**：
   - 同一大类在 `interface.json` 中只保留一个任务入口（如 `Daily_Task`），通过 `option` 的 `type: "checkbox"` 控制启停各 `*_Slot`（默认 `enabled: false`）。
   - 各子任务文件（如 `Mail.json` / `Reward.json` / `SignIn.json`）**彼此零交叉引用**，完成或异常时统一回调 `[Anchor]`，由总调度文件（`Daily.json`）绑定下一跳。
   - 多活动可扩展结构（如 `SignIn.json`）同样通过 `anchor` 串联，后续新增活动只需挂载新节点并调整锚点指向。
   - **已通过实测的文件未经要求不要覆盖改动**。

## 7. Agent 与 Custom 节点注意事项

- `AgentServer.register_custom_action` / `register_custom_recognition` **传入实例，不是类**。
- **`maafw v6.0.0` 实测坑**：
  - `context.run_recognition(node, img)` 在未命中或节点 `enabled: false` 时仍可能返回 `RecognitionDetail` 对象（truthy），必须显式判断 `reco is not None and bool(getattr(reco, "hit", False))`。
  - `argv.custom_action_param` 可能为字符串 `"null"`，解析时统一写 `(json.loads(argv.custom_action_param) if argv.custom_action_param else None) or {}`。
- `agent/main.py` 中的 `ensure_admin()`：
  - 独立启动且非管理员时通过 UAC（`ShellExecuteW("runas", ...)`）重启提权；
  - 由宿主 UI 经 `socket_id` 启动时若非管理员则明确报错退出，避免脱离 socket。
- `closers-maa/assets/interface.json` 开发态下 `agent.child_args` 为 `["../agent/main.py"]`；`tools/install.py` 打包时会自动改写为 `["./agent/main.py"]` 并写入 `version`。

## 8. 校验与 Git 约定

- 每次修改 Pipeline / `interface.json` / `agent/` 后尽量运行 `tools/validate_pipeline.py` 与 `pytest`。
  - 注：占位 ROI `[0, 0, 0, 0]` 触发的 `rect out of 1920x1080 bounds` 警告属预期提醒。
- 修改在特性分支（当前为 `refactor/maafw-pipeline`）进行，**未经用户明确要求不推送远端**。
- 不提交本地产物与个人配置：`.vscode/`、`deps/`、`install/`、`closers-maa/assets/resource/model/ocr/` 等。
- 临时下载或分析文件不要污染仓库根目录。
