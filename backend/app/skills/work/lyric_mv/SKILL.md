---
name: lyric_mv
description: 用户给了一首歌 + 歌词，要「画面跟着歌词走」的歌词 MV：起一个后台渲染任务，先把进度告诉用户
modes: [work]
# 两条渲染路线：canvas（node + Chrome/Edge + ffmpeg，快）/ pillow（Pillow+numpy+ffmpeg，兜底）
requires: [ffmpeg]
external: true
# 会起后台渲染任务：工作流已经接管这一轮时不能再起（否则任务栏两个成片）
starts_job: true
when:
  keywords: [MV, mv, 歌词, lrc, LRC, 歌曲, 配乐, 成片, 字幕]
  action_words: [帮我, 给我, 做一个, 做一段, 做成, 做, 生成, 渲, 剪, 拍一段, 出一段, 为这首歌, 配个]
  # 必须有「要成片」的硬信号：只提到「歌词」+「帮我」不算（那是 writing 的活）。
  # 这一条是防「帮我写一段歌词」被抢：那句话没有 MV/成片/视频/配乐，
  # 也没有「做成/生成/渲」这类成片动词。
  need_words: [[MV, mv, 成片, 视频, 短片, 配乐, 画面, 出片, 渲染, 做成, 生成, 渲, 剪, 拍一段, 出一段]]
  # 纯文字创作（填词/作词）不是起渲染任务；剧情向 MV 归 mv_story。
  # 注意：loader 的 frontmatter 解析**不支持跨行的列表值**（换行会被截断），
  # 这一行必须写完整，别为了好读去折行。
  not_keywords: [填词, 作词, 帮我写词, 只写方案, 不要渲染, 先别渲, 别做成片, 不用做成片, 剧情, 女主, 男主, 锦鲤, 谐音梗, 首尾呼应, 字幕划改, 划去, 划改]
  not_crisis: true
  base: 0.62
  bonus: 0.3
steps:
  - [lyric_mv_start, {prompt: $text, lyrics_file: $lyrics_file, audio: $audio, conversation_id: $conversation_id}]
---
歌词 MV：**画面跟着歌词走**，不是随机换背景。

## 和 animation / mv_story 的分工

| 需求 | 用哪个 |
|---|---|
| 「这首歌做成 MV，画面跟着歌词走」 | **本技能**（按事件分镜 + 逐句字幕 + 混音） |
| 「雨夜车站 / 海边 / 星空」这种氛围动画 | animation |
| 要人物剧情、火车首尾呼应、字幕划改、锦鲤谐音梗 | mv_story |

本技能强在**分镜表**：24 个镜头按歌曲叙事排（麦田牵手 → 星空 → 通知单 → 车站 →
大城市 → 车窗 → 办公室 → 归乡），每句歌词落在哪个事件里都有交代，
并且能一键导出 `STORYBOARD.md` 给人看。

## 起任务要什么

* **必填**：`prompt`（用户原话，写清想要什么感觉）
* 歌词：`lyrics`（直接贴）或 `lyrics_file`（.lrc 最好，带时间轴）
* 配乐：`audio`（mp3/wav/m4a）。没给歌词时会去歌旁边找同名 .lrc
* 可选：`section`（full / chorus 副歌 / verse 主歌）、`quality`（standard / fast）

给了 .lrc 就按**真实时间轴**走；只给纯文本歌词就按行数均分。

## 两条渲染路线

| 路线 | 依赖 | 速度 | 什么时候用 |
|---|---|---|---|
| **canvas**（默认） | node + Chrome/Edge + ffmpeg | **71ms/帧**，8 并行 | 有浏览器就用这条 |
| pillow | Pillow + numpy + ffmpeg | 500ms/帧 | 没有浏览器时的兜底 |

`lyric_mv_capabilities` 会报当前走哪条。canvas 路线是**代码动画**：
分镜写成 JS 里的 `renderAt(t)`，无头 Chrome 逐帧截图，ffmpeg 编码——
和 dsh-fy-code-animation / dsh-ai-fastvideo 是同一套思路，
但不用装 Playwright（Node 24 自带 WebSocket，直接走 CDP）。

## 说完就等

起任务立刻返回 `job_id`，渲染在后台线程跑（canvas 路线四分钟的片子约 2 分钟，
pillow 路线十几分钟）。**不要在回复里假装成片已经好了**——说「正在做，好了发你」就够。
进度用 `lyric_mv_status` 查，成片路径在 `job.out`，分镜表在 `job.storyboard`。

## 画面怎么定的

* **按事件分镜**：一句歌词归到哪个事件，靠事件表里的关键词；重复的副歌按顺序
  依次落到不同的副歌事件上（不会四次都是同一张图）。
* **情绪 → 配色**：`memory` 暖黄昏 / `night` 深蓝星空 / `dawn` 小镇清晨 /
  `city` 城市夜 / `cityday` 城市白天 / `station` 车站 / `stationnight` 雨夜站台 /
  `office` 办公室 / `home` 归乡暖金 / `sepia` 泛黄回忆。
* **每个镜头都有事件**：牵手、抬头看星、伸手拿通知单、火车进站、雨刷玻璃、
  星子连成星座——不是「站着好看」。
* 人物是手绘水彩小像（发色/衣服/脸都有），不是剪影；描边用同色系深色，
  小尺寸也读得出来。
* 字幕统一压在下三分之一，带淡色描边和一层薄暗带，压在任何画面上都读得清。

## 边界（必须如实说）

* 人物是手绘造型，**不是写实长相**；写「照着照片画」做不到。
* 镜头是**预置的事件库**（19 类），不能凭空生成新场景；要新场景得加镜头代码。
* 不做逐字卡拉 OK 式字幕（整句淡入淡出）。
* 不做转场特效库（只有淡入淡出 + 整帧化到纸色）。
* 换风格目前只换配色，不换画法。

## 工具

* `lyric_mv_start`：起任务（立刻返回）
* `lyric_mv_status`：查进度 / 成片路径 / 分镜表路径
* `lyric_mv_capabilities`：这台机器能不能渲（canvas / pillow 两条路线分别报）

渲不了就直说缺什么，不要假装在做。
