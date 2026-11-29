---
name: mv_story
description: 剧情向歌词 MV：人物剪影、火车进站/离站、车窗、电视里的鱼、字幕划改，按事件分镜而不是按关键词铺背景
modes: [work]
# 渲染依赖由 animation 引擎统一检查（story_mv_start 会返回缺什么），这里不重复声明
requires: []
external: true
when:
  keywords: [剧情, 女主, 男主, 锦鲤, 谐音梗, 字幕, 划去, 电视, 首尾呼应, 车窗]
  action_words: [做一个, 做一段, 做成, 渲染, 生成, 拍一段, 剪一段, 帮我做]
  not_crisis: true
  base: 0.6
  bonus: 0.3
steps:
  - [story_mv_start, {prompt: $text, style: $style, section: $section, lyrics_file: $lyrics_file, audio: $audio, conversation_id: $conversation_id}]
---
剧情 MV 和「氛围动画」的区别：它按**事件**分镜，不是按歌词关键词换背景。

适合：用户明确要人物（女主/男主）、剧情线（火车离站→进站首尾呼应）、
电视/锦鲤/谐音梗、字幕划改、小花贯穿这类叙事需求。

不适合：只要「雨夜车站/海边/星空」这种氛围镜头——那个用 animation 技能更快更稳。

当前分镜（v1）四段——**主角不再是剪影，而是角色卡里的手绘 Clawd 形象**：

* station_depart / station_arrive：小镇车站，火车出站/进站，主角站在站台（书架角色，发间小花）
* window：夜车窗、雨丝、玻璃里主角的倒影
* tv：电视里主角与游动的鱼，「经理」划线改成「锦鲤」
* stars：鱼跃出画面化作星星，收在小花星座

**分镜与试片门禁**：起任务后先写 `STORYBOARD.md`（逐句地点/事件/动作/镜头/转场/读点）
并渲 4 张接触片，任务停在「待确认」；用户在任务栏点「看分镜/试片」→「确认出片」后才渲全片。
用户说「直接出片 / 不用确认」才跳过。等确认的任务 24 小时后自动清理。

工作流产出的分镜会带 `cast`（本镜出镜角色）、`blocking`（站位）和 `fx`（逐句特效）：
同一镜可以画多个角色（`castByName` 取卡、`castFigure` 多次调用），全片锁定在同一套背景里。

用户自己的分镜图（可选）：上传 kind=storyboard 的 png/jpg（一句歌词一张，不够就循环），
`story_mv_start` 会把它们拷进项目并做成 Ken Burns 推拉的整屏画面，字幕照旧压在上面；
给了图就不再按事件画剪影——图的内容由用户定。

边界（必须如实说）：人物是手绘 Clawd 造型（配色/帽子/道具可定制），不是写实长相；
镜头只有车站/车窗/电视/星空四类事件；「经理→锦鲤」的字幕划改只在电视镜头生效；
「154 BPM 每句 8 拍」目前按歌词句首对齐，不做逐帧卡点。

起任务用 story_mv_start；查进度用 animation_status；改需求重渲用 animation_rerender。
分镜和试片在任务目录（`STORYBOARD.md` / `preview.jpg`），任务栏里能直接看、直接确认。
不满意时在「看分镜/试片」弹层里写一句要改哪里（如「车站换雨夜、主角小一点」），
会重写场景并重渲试片；同一条意见提第 3 次会被判定卡住，需要换说法或换风格。