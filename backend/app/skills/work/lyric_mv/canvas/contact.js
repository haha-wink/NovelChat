/**
 * 接触动作：牵手 / 拥抱 / 握持特写。
 *
 * ## 为什么单独一个文件
 *
 * huashu 的规范把「手是手」列为角色交付线的第 3 条：
 * 「看得出手指或手套的形状，能真的握住物（物在手里，不是贴在手边）」。
 *
 * 上一版这三个镜头都是把两个人的手各自画完，再用一条线连起来——
 * 线是「贴在手上」的，不是「手扣在一起」。用户说「人物构造很诡异」，
 * 牵手看起来假是其中一条。
 *
 * 这里实现真正的握持：
 * 1. 两只手**重叠**在同一位置（不是一个在左一个在右）
 * 2. 手指**绕过去**扣住：先画一只手，再画另一只手的手指跨过它
 * 3. 拇指压在上方（这是「握住」和「并排」的区别）
 *
 * ## 用户要求：接触动作先出草图
 *
 * 「遇到拥抱、牵手这类两人有肢体接触的动作，先单独出一张草图供我确认，
 * 再写进正片」——草图在 `sheetshot.js` 的 `contactSketch()`，
 * 确认前不要改这里的参数。所以这里的每个数值都要和草图一致。
 */

import { rgb, mix, shade, hash01, clamp, smooth, ramp } from './paint.js'
import { crayonStroke, limb } from './figure.js'

/**
 * 画一只握持中的手（蜡笔线）。
 *
 * @param c      2d context
 * @param cx,cy  手腕位置
 * @param size   手的大小（手掌直径）
 * @param dir    +1 手朝右 / -1 朝左（哪只手）
 * @param opts   skin 肤色 / t 时间 / seed / above 是否画在另一只手上层
 */
export function hand(c, cx, cy, size, dir, opts = {}) {
  const {
    skin = [247, 216, 194], t = 0, seed = 'h', above = true,
    lineColor = [46, 38, 44], lineWidth = null, grip = 0.6,
  } = opts
  const ctx = c.ctx || c
  c = ctx
  const lw = lineWidth || Math.max(2.4, size * 0.115)

  c.save()
  c.globalAlpha = above ? 1 : 0.94

  // 手掌：一个略扁的椭圆，朝 dir 方向
  const palm = new Path2D()
  palm.ellipse(cx, cy, size * 0.52, size * 0.46, dir * 0.16, 0, Math.PI * 2)
  c.fillStyle = rgb(skin, 0.98)
  c.fill(palm)
  c.strokeStyle = rgb(lineColor, 0.92)
  c.lineWidth = lw * 1.6
  c.lineJoin = 'round'
  c.stroke(palm)

  // 四根手指：从手掌朝 dir 方向伸出，指尖往回收（扣住的姿态）
  for (let i = 0; i < 4; i++) {
    const fy = cy - size * 0.30 + i * size * 0.20
    const len = size * (0.52 - Math.abs(i - 1.5) * 0.05)
    const curl = size * 0.16 * grip
    const tipX = cx + dir * len
    const tipY = fy + curl * dir * 0.5
    // 手指本体：一段粗线
    c.save()
    c.strokeStyle = rgb(skin, 0.97)
    c.lineWidth = size * 0.155
    c.lineCap = 'round'
    c.beginPath()
    c.moveTo(cx + dir * size * 0.28, fy)
    c.quadraticCurveTo(cx + dir * size * 0.46, fy - curl * 0.3, tipX, tipY)
    c.stroke()
    // 手指轮廓：蜡笔线
    crayonStroke(c, [
      [cx + dir * size * 0.26, fy - size * 0.078],
      [cx + dir * size * 0.48, fy - size * 0.062],
      [tipX, tipY - size * 0.06],
      [tipX + dir * size * 0.04, tipY],
      [tipX, tipY + size * 0.06],
      [cx + dir * size * 0.46, fy + size * 0.070],
      [cx + dir * size * 0.26, fy + size * 0.078],
    ], lineColor, {
      width: lw * 0.85, alpha: 0.88, t, seed: `${seed}f${i}`, boil: 8, amp: lw * 0.5,
    })
    c.restore()
  }

  // 拇指：压在手掌上方（这是「握住」和「并排」的区别）
  c.save()
  c.strokeStyle = rgb(skin, 0.97)
  c.lineWidth = size * 0.185
  c.lineCap = 'round'
  c.beginPath()
  c.moveTo(cx - dir * size * 0.10, cy - size * 0.34)
  c.quadraticCurveTo(cx + dir * size * 0.22, cy - size * 0.52,
    cx + dir * size * 0.40, cy - size * 0.30)
  c.stroke()
  crayonStroke(c, [
    [cx - dir * size * 0.12, cy - size * 0.42],
    [cx + dir * size * 0.22, cy - size * 0.60],
    [cx + dir * size * 0.44, cy - size * 0.36],
  ], lineColor, {
    width: lw * 0.8, alpha: 0.85, t, seed: `${seed}thumb`, boil: 8, amp: lw * 0.5,
  })
  c.restore()

  c.restore()
  return { cx, cy, size, dir }
}

/**
 * 两个人牵手：两只手**重叠**在同一处，手指交扣。
 *
 * 关键：手的位置由两个人的手腕位置算出，取中点。
 * 两只手都画在中点上（一前一后），不是各自在自己手腕的位置上。
 */
export function holdHands(c, a, b, opts = {}) {
  // 解包：接受 Canvas 包装对象或裸 context（同 figure.js 的约定）
  const ctx0 = c.ctx || c
  c = ctx0
  const {
    t = 0, size = 46, seed = 'hh',
    skinA = [247, 216, 194], skinB = [244, 212, 190],
    lineColor = [46, 38, 44],
  } = opts
  // 握持点：两个人手腕的中点，稍微往下一档（牵手是自然下垂的）
  const mx = (a[0] + b[0]) / 2
  const my = (a[1] + b[1]) / 2 + size * 0.10

  // 先画后面那只手（A），再画前面那只（B），前面那只的手指跨过去
  hand(c, mx - size * 0.20, my, size, 1, {
    skin: skinA, t, seed: `${seed}a`, lineColor, grip: 0.7,
  })
  hand(c, mx + size * 0.20, my, size, -1, {
    skin: skinB, t, seed: `${seed}b`, lineColor, grip: 0.7,
  })

  // 交扣的横线：几道短线表示手指压在一起
  c.save()
  c.strokeStyle = rgb(lineColor, 0.55)
  c.lineWidth = Math.max(1.6, size * 0.045)
  c.lineCap = 'round'
  for (let i = 0; i < 3; i++) {
    const y = my - size * 0.16 + i * size * 0.16
    c.beginPath()
    c.moveTo(mx - size * 0.22, y)
    c.lineTo(mx + size * 0.22, y + size * 0.03)
    c.stroke()
  }
  c.restore()
  return { x: mx, y: my, size }
}

/**
 * 两个人拥抱：手臂环到对方背上。
 *
 * 关键：不是「各画各的手臂」，而是**从一个人的肩出发，画到另一个人的背后**。
 * 上一版是把两条胳膊各自画完，看起来像两个人挨着站。
 */
export function hugArms(c, ga, gb, opts = {}) {
  // 解包 + 结构兼容。
  //
  // `drawFigure()` 返回 `{sk, head, headR, hand, hands, height}`，
  // 骨架在 `.sk` 里；而 `scenes2.person()` 返回的结构多一层兼容字段。
  // 这里统一取骨架，避免调用方每次自己判断。
  const ctx0 = c.ctx || c
  c = ctx0
  const ska = ga.sk || ga
  const skb = gb.sk || gb
  if (!ska || !skb || !ska.arms || !skb.arms) return
  const {
    t = 0, seed = 'hug',
    clothA = [206, 118, 104], clothB = [124, 146, 178],
    skinA = [247, 216, 194], skinB = [244, 212, 190],
    lineColor = [46, 38, 44], height = 300,
  } = opts
  c = ctx0

  // A 的手臂环到 B 的背上（从 A 的左肩 → B 的右背）
  // B 的手臂环到 A 的背上
  const pairs = [
    { from: ska.arms[0].shoulder, to: [skb.shoulder[0] + height * 0.10, skb.shoulder[1] + height * 0.10],
      cloth: clothA, skin: skinA, seed: 'a' },
    { from: skb.arms[1].shoulder, to: [ska.shoulder[0] - height * 0.10, ska.shoulder[1] + height * 0.10],
      cloth: clothB, skin: skinB, seed: 'b' },
  ]

  for (const pr of pairs) {
    const [x0, y0] = pr.from
    const [x1, y1] = pr.to
    const midX = (x0 + x1) / 2
    const midY = Math.min(y0, y1) - height * 0.055
    // 袖子（上臂）：粗胶囊
    const path = new Path2D()
    const A = [x0, y0]
    const M = [midX, midY]
    // 用两段胶囊拼成弯臂
    const seg1 = limb(A, M, height * 0.055, height * 0.048)
    const seg2 = limb(M, [x1, y1], height * 0.048, height * 0.040)
    c.save()
    c.strokeStyle = rgb(lineColor, 0.92)
    c.lineWidth = height * 0.016
    c.stroke(seg1)
    c.stroke(seg2)
    c.fillStyle = rgb(pr.cloth, 0.97)
    c.fill(seg1)
    c.fill(seg2)
    c.restore()
    // 手：搭在对方背上
    c.save()
    c.fillStyle = rgb(pr.skin, 0.97)
    c.strokeStyle = rgb(lineColor, 0.9)
    c.lineWidth = height * 0.013
    c.beginPath()
    c.ellipse(x1, y1, height * 0.032, height * 0.028, 0.3, 0, Math.PI * 2)
    c.fill()
    c.stroke()
    c.restore()
  }
}
