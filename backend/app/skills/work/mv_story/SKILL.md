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

当前分镜（v1）四段：

* station_depart / station_arrive：小镇车站，火车出站/进站，站台角色剪影，发间小花
* window：夜车窗、雨丝、玻璃倒影
* tv：电视屏里游动的鱼，「经理」划线改成「锦鲤」
* stars：鱼跃出画面化作星星，收在小花星座

用户自己的分镜图（可选）：上传 kind=storyboard 的 png/jpg（一句歌词一张，不够就循环），
`story_mv_start` 会把它们拷进项目并做成 Ken Burns 推拉的整屏画面，字幕照旧压在上面；
给了图就不再按事件画剪影——图的内容由用户定。

边界（必须如实说）：人物是剪影/插画，不是写实；真实长相、表演、任意屏幕特效做不到。
「154 BPM 每句 8 拍」目前按歌词句首对齐，不做逐帧卡点。

起任务用 story_mv_start；查进度用 animation_status；改需求重渲用 animation_rerender。