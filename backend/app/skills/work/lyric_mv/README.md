# lyric_mv · 歌词 MV 技能（开发副本）

> 隔离开发目录：`skills-dev/lyric_mv/`。**不影响主程序**——
> 主程序只扫 `backend/app/skills/{chat,work}/` 和 `SKILLS_EXTRA_DIRS`，
> 这里两个都不在，所以后端启动时完全看不到它。

## 目录

```
skills-dev/lyric_mv/
├── SKILL.md            技能声明（modes/when/steps）+ 给模型看的说明
├── engine.py           工具：lyric_mv_start / _status / _capabilities
├── canvas/             ★ canvas 路线（默认，快 7 倍）
│   ├── paint.js        画法底层：离屏柔边 / 沸腾墨线 / 加色光 / 纸纹
│   ├── palette.js      情绪 → 配色（10 套）
│   ├── scenes.js       场景零件：天空、远山、麦田、小镇、城市、火车、站台、人物…
│   ├── shots.js        镜头库：19 个事件镜头
│   ├── main.js         浏览器入口：window.renderAt(t)
│   ├── index.html      页面壳
│   └── driver.mjs      Node 侧：CDP 逐帧驱动 + 多浏览器并行 + ffmpeg
├── lib/                pillow 路线（兜底）
│   ├── palette.py      情绪 → 配色（10 套）
│   ├── paint.py        画法底层（PIL 版）
│   ├── scenes.py       场景零件（PIL 版）
│   ├── shots.py        镜头库（PIL 版）
│   ├── timeline.py     LRC 解析 → 事件分镜（两条路线共用）
│   ├── render.py       逐帧并行合成 + 字幕 + ffmpeg
│   ├── render_canvas.py canvas 路线的 Python 封装
│   └── storyboard.py   导出 STORYBOARD.md
├── _make.py            pillow 路线出片
├── _make_canvas.py     canvas 路线出片
├── _preview.py         渲每个镜头的关键帧
├── _check.py           画面体检（亮度/对比/饱和/细节量）
├── _look.py            没有视觉模型时用字符图看画面
├── _selftest.py        技能契约自测
└── out/                产物（成片、关键帧、分镜表）
```

## 怎么用

```bash
# 出全片（canvas 路线，8 并行，约 2 分钟）
python lyric_mv/_make_canvas.py --workers=8

# 只出 25-40 秒（试片）
python lyric_mv/_make_canvas.py 25 40

# pillow 路线（没有浏览器时的兜底）
python lyric_mv/_make.py

# 只看构图：渲每个镜头一张
python lyric_mv/_preview.py

# 画面体检
python lyric_mv/_check.py

# 技能自测（走 engine 的完整链路）
python lyric_mv/_selftest.py
```

`_make.py` / `_preview.py` 默认吃这两个文件，换歌改脚本顶部常量即可：

* 歌词：`D:\edge 下载\小镇姑娘-陶喆-歌词.lrc`
* 配乐：`D:\edge 下载\M500000ZsfxD0ZTeV6.mp3`

## 依赖

| 依赖 | 用途 | 说明 |
|---|---|---|
| **Pillow** | 全部绘图 | `pip install pillow` |
| **numpy** | 噪点/调色/加法光 | `pip install numpy` |
| **ffmpeg** | 编码混音 | 自动找 `skills/work/animation/bin/ffmpeg.exe`；也可设 `LYRIC_MV_FFMPEG` |
| **中文字体** | 字幕 | Windows 用微软雅黑；找不到会报缺字体 |

没有 node、没有无头 Chrome、没有 npm——这条路线是**纯 Python 画帧**，
启动快、依赖少、在 Windows 上不会卡（动画技能那套 p5 + Chrome 在这台机器上
渲 20 分钟一帧不出，就是被 GPU 抢死的）。

## 设计要点（踩过的坑都写进注释了）

### canvas 路线（性能相关的三条，全是实测）

1. **`ctx.filter = 'blur()'` 一次 9ms**，一帧二十笔就是 180ms。改成「离屏 1/8 小画布
   画硬边、放大贴回」后 0.1ms/笔，快 90 倍。柔边本来就是水彩的观感，看不出区别。
2. **`imageSmoothingQuality` 必须是 `'low'`**：`'high'` 做双线性插值 312ms/帧，
   `'low'` 只要 79ms。这一条单独把全片从 12 分钟压到 3 分钟。
3. **调色不在 canvas 里做**：`ctx.filter='contrast(...)'` 处理整幅 1280×720 要
   319ms/帧，改由 ffmpeg 的 `eq` 滤镜在编码时做，零成本。

### 两条路线共用的规则

4. **每帧必须是 t 的纯函数**：帧并行、乱序渲染，任何跨帧状态都会让画面闪。
   随机数用 `hash01(key)`（键哈希），不用 `Math.random()`。
5. **加色光要按遮罩加权**：PIL 版早期多乘了一个 255，每个光点加爆成纯白。
6. **事件匹配用「一段」而不是「扫到底」**：第一版扫到列表末尾，
   第一段副歌把后面三次重复的副歌全吃了，车站/办公室整段消失。
7. **关键词单向匹配**：`line in keyword` 也算命中时，片头的「小镇姑娘 -」
   会认领尾奏那一句，光标一跳，整片只剩两个镜头。
8. **重复镜头要变体**：四次副歌都走星空，靠 `variant` 换人物/月亮/星座落点。
9. **中文 Windows 上别用 `text=True` 跑 ffmpeg**：GBK 解码 banner 里的版权符号
   会抛 UnicodeDecodeError，直接让整条链路挂掉。
10. **ES module 有进程级缓存**：同一个 Chrome 进程里，相同 URL 的 module 永远
    返回第一次那份。改完 JS 重跑还是旧的，调试时会以为代码没生效——所以
    `driver.mjs` 每次给页面带一个 nonce，`main.js` / `shots.js` / `scenes.js`
    的 `import` 也跟着带 query。
11. **`{ ...opts, bbox }` 的顺序会咬人**：写成 `{ bbox: bboxOf(pts), ...opts }`
    时，调用方传的任何键都会覆盖算好的 bbox，`wash` 于是退回整幅画布，
    贴回来是一块不透明色块（草地整片发黑就是这么来的）。

## 已整合进主程序（2026-12-02）

技能已经拷进 `backend/app/skills/work/lyric_mv/`，主程序后端**热重载后已生效**：

* `GET /api/skills` 能看到 `lyric_mv`（`available: true`）
* 7 个 API 端点：`/lyric-mv`、`/capabilities`、`/start`、`/{id}`、
  `/{id}/video`、`/{id}/storyboard`、`/{id}/preview`
* 触发打分 8/8 正确（歌词 MV 走 lyric_mv，写歌词走 writing，
  氛围动画走 animation，剧情 MV 走 mv_story）

整合时踩到并修掉的三个问题（都在主程序里）：

1. **`capabilities.check` 找不到包外的 ffmpeg**：技能声明 `requires: [ffmpeg]`，
   而检测只查 PATH 和包内 `bin/`。animation 包里有 ffmpeg 但不算数——
   最后把 ffmpeg 拷进 `lyric_mv/bin/`，技能真正自包含。
2. **frontmatter 不支持跨行列表**：`not_keywords` 折行后后面的词全丢，
   而且不报错。已写进 `docs/skills.md`。
3. **`Content-Disposition` 塞中文文件名会 500**：HTTP 头只能 latin-1。
   改成 RFC 5987（`filename*=UTF-8''...`），顺手修好了 animation 同类端点。

## 整合步骤（存档）

```bash
# 1. 拷进主程序的 work 技能目录
cp -r skills-dev/lyric_mv backend/app/skills/work/lyric_mv

# 2. 删掉开发期脚本（主程序不需要）
rm backend/app/skills/work/lyric_mv/_*.py
rm -rf backend/app/skills/work/lyric_mv/out

# 3. 重启后端（技能是启动时加载的）
#    然后 GET /api/skills 应该能看到 lyric_mv
```

`engine.py` 的 import 用的是 `from core.config import ...` / `from .lib import ...`，
和 animation 技能一致，**放进 skills/work/ 就能直接加载**，不用改代码。

`canvas/` 目录要跟着一起拷——`lib/render_canvas.py` 按
`Path(__file__).parent.parent / "canvas"` 找它，相对位置不变就行。

注意：`skills/work/lyric_mv/` 和 `skills/work/animation/` 都会注册 `domain="media"`
的工具，工具名不冲突（`lyric_mv_*` vs `animation_*` / `story_mv_*`）。
