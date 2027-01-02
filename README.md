# 安娜小助手

封印者（CLOSERS）自动化助手。官方助手**永久免费，谨防倒卖**，QQ 群 472769968。

这里公开的是界面、配置、画面识别和更新工具。

## 怎么运行

要 Windows 10/11 和 Python 3.12。会请求管理员权限：不是管理员的话按键发不进游戏。

```powershell
python -m pip install -r requirements.txt
```

```powershell
python -X utf8 -m anna
```

配置、日志、截图都在程序旁边的 `用户数据/` 里。用过旧版（v2.0.9 及以前）的，在「设置」页点「选旧版的文件夹」把配置搬过来。

也可以直接下载[发布页](https://github.com/Niitsumob/anna-assistant/releases/latest)上的完整包，解压后双击 `安娜小助手.exe`。

发布新版：

1. 改 `anna/version.py` 里的版本号，写好 `发布说明/版本号.md`，提交。
2. 推 `v3.2.11` 这样的标签，GitHub 会自动打包、写好更新清单并签名，全部传好再公开（`.github/workflows/release.yml`）。推之前可以先在本机检查：

```powershell
python -X utf8 tools/release.py --check
```

助手只装更新清单里写着的包，清单要签过名。签名用的密钥只要准备一次：

```powershell
python -X utf8 tools/release.py --new-key 仓库外面的文件.key
```

显示出来的公钥填进 `anna/update.py` 的 `UPDATE_KEY`；文件里的私钥存成仓库的 Actions secret `UPDATE_SIGNING_KEY`，另外备份好。私钥丢了或者换了，
用旧公钥的版本就不能在软件里更新了，只能重新下载。

只想在本机打个包看看（产物在 `out/`，只试打的加 `--trial`）：

```powershell
python -m pip install -r requirements-dev.txt -c constraints.txt
```

```powershell
python -X utf8 tools/build.py
```

## 能做什么

- **波动门**：认角色、进门、选门、战斗、领奖，多个角色轮换。
- **剪刀狐狸**：每个角色把三张图各打一次，打完自动换人。
- **巴力**：用当前角色打。
- **懒惰博士的密室**：用当前角色连着刷，自动补疲劳，统计一把出了几个 Boss。
- **懒惰之储物舱**：每个角色每周一次，打完自动换人。
- **深夜摩天大厦的舞会**：可以一个角色连着刷，也可以把每个角色的疲劳度刷到只剩设定的点数。
- **开箱筛选**：打开机械王触发器箱，四条词条的伤害量或掉落率合计达到设定的存进个人仓库，其他的分解掉。
- **日常**：邮件、每日签到、每日和每周任务奖励。打开「自动领取每日、每周奖励」，角色打完副本后顺手领掉。
- **技能**：技能组和释放次序自己编，能从游戏里读技能栏，能导入导出。
- **打完所有任务再换人**：一个角色把勾选的波动门、剪刀狐狸、储物舱、多角色舞会都打完，领了奖再换下一个。
- **定时开始**（可以打断正在跑的任务）、中途暂停、断点接着打、失败自动重试。

支持 1280×720 的窗口，和 16:9 的全屏。助手运行时会占用键盘鼠标，按中止热键（默认 F9）马上停下。

## 目录

```
anna/
  platform/   截图、按键、窗口、热键（唯一碰系统的地方）
  vision/     画面识别
  combat/     技能组执行和走位
  config/     配置的读写、检查、分享、从旧版搬过来
  ui/         界面（PySide6）
  data/       模板图、坐标和默认配置
tests/        离线测试，不需要游戏
tools/        打包和发布
发布说明/     每个版本的更新说明
```

## 自检

```powershell
python -X utf8 -m unittest discover -s tests -v
```

## 说明

本工具仅供个人学习与自动化技术研究使用，请遵守游戏服务条款。
