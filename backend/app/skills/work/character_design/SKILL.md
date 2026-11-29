---
name: character_design
description: 给 MV/短片做主角设计：从书架角色里选真名，定造型/配色/道具/母题载体（手绘 Clawd 角色卡）
modes: [work]
requires: []
external: true
when:
  keywords: [主角设计, 角色设计, 人设, 造型, 配色, 角色卡, 主角, 女主, 男主]
  action_words: [设计, 定, 做, 给, 出, 画]
  not_crisis: true
  base: 0.5
  bonus: 0.25
steps:
  - [character_design, {text: $text}]
---
角色设计是 MV 工作流里的第 2 个环节（场景·角色·风格设计）的一部分，也可以单独调用。

**规则**

* 角色名必须从书架群成员里选真名（例如路明非/上杉绘梨衣），不要自己造「男主/女主」；
  需求里只写了「女主」「男主」时，按性别线索挑同性别成员。
* 每个角色给：Clawd 配色（col/dk/lt）、道具（发间小花=母题 / 背长刀 / 领带 / 雨伞）、母题载体。
* 主角色只能有一个（screen=lead）；同框第二人用 support，站位由分镜环节决定。

**边界**：只定造型参数与身份，不做写实长相；渲染器画的是手绘 Clawd 形象。