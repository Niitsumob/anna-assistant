# 解包立绘 ↔ 中文角色名 对照

> 2026-12-12 由用户逐个确认。来源 `poc\assets\extracted\characters\`
> （`DLG_UNIT_SELECT_IMG_GUST_USER_<CODE>.PNG`，128×128 RGBA）。

| 职业码 | 中文名 | 有没有识别模板 |
|---|---|---|
| BEAST | 塞特 | ✅ |
| ARMS | 缇娜 | ✅ |
| WITCH | 蕾比雅 | ✅ |
| RANGER | 尤莉 | ✅ |
| CASTER | 李瑟钰 | ✅ |
| AEGIS | 露娜 | ✅ |
| DEVILISH | 艾莉 | ✅ |
| ASTRA | 索玛 | ✅ |
| MYSTIC | 白 | ✅ |
| IDOL | 歌姬 | ✅ |
| LIBRARIAN | VR | ✅ |
| ALTEREGO | 露西 | ✅ |
| KNIVES | 银河 | ✅ |
| VALKYRIE | 薇尔莉 | ✅ |
| REAPER | 未来 | ✅ |
| **NONAME** | **YSY** | ❌ 没有该角色的面板截图 |
| LANCER | 米斯丁 | ❌ |
| STRIKER | 李世赫 | ❌ |
| FIGHTER | J | ❌ |
| HUNTER | 纳塔 | ❌ |
| ROGUE | 哈比 | ❌ |
| VAGABOND | 特莉丝 | ❌ |
| NULL | （空槽图，不是角色） | — |

## 注意

1. **莫娅不在这 23 张里**。把 211,823 个资源名全搜过，`MOA` 只有两把武器的贴图，
   「角色选择界面」这套立绘没有她。她继续用面板截的 36×33 小图当头像。
2. **立绘 ≠ 面板小头像**。两者是同一角色的不同渲染：把面板模板拿到立绘里做多尺度搜索，
   最高只到 0.63（如果是同一张图应该接近 1.0）。所以：
   - **显示**用立绘（清晰）→ `poc\assets\characters_hd\`
   - **识别**必须用面板截的 36×33 模板 → `poc\assets\characters\`
3. **识别模板只能从面板截图裁**。账号里没有的角色，拿不到模板，程序在面板里认不出
   （会当成「未识别」跳过）。哪天有账号拥有它们、能给一张副本状态面板截图，
   用 `python poc\build_from_pages.py` 就能补上，补齐后会自动出现在界面的角色列表里。
