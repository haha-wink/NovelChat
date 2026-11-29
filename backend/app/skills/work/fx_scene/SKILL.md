---
name: fx_scene
description: 设计特殊场景/逐句特效：锦鲤跃屏、化星、字幕划改（经理→锦鲤）、闪白、水彩擦除、首尾呼应
modes: [work]
requires: []
external: true
when:
  keywords: [特效, 转场, 闪白, 擦除, 锦鲤, 化星, 星星, 逐句特效, 划掉, 划改]
  action_words: [设计, 做, 加, 出, 实现]
  not_crisis: true
  base: 0.5
  bonus: 0.25
steps:
  - [fx_scene, {text: $text}]
---
逐句特效是 MV 工作流「歌词节拍串联」环节的一部分：识别需求里哪一句、第几拍要出什么效果。

**支持的效果**

* `tv_swap`：唱到「经理」时电视里人物变锦鲤，同句字幕划掉「经理」改成「锦鲤」；
* `koi_leap`：锦鲤跃出屏幕；`star`：鱼尾洒下星尘化作星星；`star_field`：星座连成小花；
* `flash` 闪白、`wipe` 水彩擦除转场、`petals` 花瓣、`echo` 首尾呼应。

**规则**：特效挂到具体歌词行上（`beat` 1–8），渲染时随该句触发；没有对应歌词就不要硬加。