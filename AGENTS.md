# 给 agent 的说明

用中文交流。这个仓库只有公开部分。

分两种角色：

- **实测端**：在真实游戏里跑助手，把看到的和自动记下的数据交回来。不改代码。看下面「实测端」。
- **开发端**：不进游戏，读记录改代码。看下面「开发端」。

## 实测端

### 准备

1. Windows 10/11，Python 3.12。`python -m pip install -r requirements.txt`。
2. 用**管理员身份**的终端：不是管理员的话，按键和点击发不进游戏。
3. 游戏登录到城镇，画面是 1280×720 窗口，或者 16:9 全屏。
4. 第一次用要有技能配置和技能栏键位：打开界面 `python -X utf8 -m anna` 在「设置」页从旧版搬，或者手工填。

### 一轮实测怎么做

```powershell
python -X utf8 -m anna.agent info                                      # 有哪些任务、选项、角色
python -X utf8 -m anna.agent status --role 银河                         # 游戏在不在、在哪个界面、技能栏认得对不对。只看不动
python -X utf8 -m anna.agent run check --by agent7 --case G01           # 环境自检
python -X utf8 -m anna.agent run wavegate --train 银河 --option fight_seconds=60 --by agent7 --case C01
python -X utf8 -m anna.agent run wavegate --option characters=1 --by agent7 --case C02 --timeout 1800
python -X utf8 -m anna.agent record --case C02 --by agent7 --pack last  # 生成记录，把刚才的数据一起放进去
```

然后打开生成的 `实测/记录/*.md`，把每个检查点从「未测」改成实际结果，写清楚看到了什么，最后跑：

```powershell
python -X utf8 tools/check_records.py
```

- 用例在 `实测/用例/`，先测哪些、结果怎么写见 `实测/README.md`。
- 用例之外的问题用 `python -X utf8 -m anna.agent problem --by agent7 --title 进门后不动 --text "……" --pack last`。
- 从界面上点「开始」跑的也会自动记下数据，同样能用 `--pack` 附上；`packs` 命令列出本机有哪些。
- 全部命令、返回的字段见 `docs/接口.md`。

### 停下来

任务跑的时候会占用键盘鼠标。三种办法都会马上停手并松开按着的键：按中止热键（默认 F9）；另开一个终端
`python -X utf8 -m anna.agent stop`；到了 `--timeout`。**不要直接杀进程**，那样按着的键可能松不开。

### 不能做、不能交的

- 没有得到账号主人同意，不要跑会花次数、领奖励、切角色的任务。
- 不要交：反馈包里的 `诊断/` 和 `截图/`、整屏截图、账号、角色昵称、公会名、聊天内容、`用户数据/` 文件夹。要图就用 `crop` 命令裁一小块。
- 不改代码，不改用例。觉得用例写错了，用 `problem` 报。

### 怎么交回来

只提交 `实测/记录/` 里的东西，推到这个仓库。文件名带日期、用例和执行者，不会互相冲突：

```powershell
git add 实测/记录
git commit -m "实测 C02：agent7"
git pull --rebase
git push
```

没有推送权限的话，把 `实测/记录/` 整个文件夹打包给用户。

## 开发端

1. `git pull`，然后 `python -X utf8 tools/feedback.py`：没通过的检查点、为什么停下（带代码位置）、可疑的日志，按次数排好。
2. `python -X utf8 tools/feedback.py --pack 名字` 看一次运行的细节：每趟多久、哪里停顿、按键次数。
   `python -X utf8 tools/diagnose.py 反馈包文件夹` 看各阶段用时（这个工具不在这个仓库里）；开过诊断记录的，加 `--from 秒 --to 秒` 导出那一段的画面和判断。
3. 改之前先用离线测试把问题再现出来。识别模板、坐标、时序、阈值是实机试出来的，要改得有记录支持。
4. 改完在对应用例里补检查点，提交说明里写上是哪份记录。
5. 跑 `python -X utf8 -m unittest discover -s tests`。离线测试不许碰真的游戏、键盘和鼠标。

不改版本号，不发布，不推标签，除非用户要求。
