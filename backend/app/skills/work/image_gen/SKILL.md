---
name: image_gen
description: 要一张图（画一个/画张/插画/海报/封面/头像/立绘/配图）：直接出一张静态图，不起渲染任务
modes: [work]
requires: []
external: true
when:
  keywords: [画一个, 画一张, 画个, 画张, 帮我画, 绘制, 出图, 做图, 一张图, 图片, 插画, 立绘, 海报, 封面, 头像, 壁纸, 表情包, 配图, 改图, 抠图]
  action_words: [画, 绘制, 出, 做, 生成, 帮我, 给我, 来一张, 要一张]
  # 要「会动的东西」就不归这里：视频/动画/MV 走 animation 或 mv_story。
  not_keywords: [MV, mv, 视频, 动画, 成片, 短片, 分镜, 歌词, 配乐, 时间轴, 逐帧, 渲染成片]
  not_crisis: true
  base: 0.7
  bonus: 0.25
steps:
  - [image_generate, {prompt: $text}]
---
只出一张静态画面。提示词只写画得出来的东西：主体、位置、时间/天气、配色、构图、风格。

不要写剧情、镜头运动、时间轴、配乐——一张图没有这些。也不要承诺「稍后动起来」：
用户要视频的话该走 animation，这个技能只交付一张图。
