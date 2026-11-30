---
name: writing
description: 要写东西时给结构和语气建议（邮件 / 周报 / 报告 / 文案 / 通知）
modes: [work]
when:
  keywords: [写, 帮我写, 文案, 邮件, 周报, 报告, 通知, 措辞, 改一下]
  action_words: [帮我写, 写一份, 写个, 起草, 改一下, 润色, 措辞]
  # 要成片的活归 animation / mv_story，writing 只出文字方案。
  # 「帮我写一段歌词」没有做片子的说法，仍然归 writing。
  not_keywords: [做一支MV, 做一支 MV, 做成片, 渲染成片, 出片, 生成视频, 做一个MV, 做一个 MV, 做一段MV, 做一段 MV, 帮我做MV, 帮我做 MV]
  not_crisis: true
  # 比 animation(0.55+0.30=0.85) 略高：纯写作请求（含「写一段歌词」）归 writing。
  # 真要做片子时上面 not_keywords 会直接把它清零，让给 animation/mv_story。
  base: 0.62
  bonus: 0.25
steps:
  - [writing_outline, {text: $text}]
---
给**结构和要点**，不要一次性把整篇文章写出来——先对齐框架，再填内容。
