/**
 * 设定图镜头：作为「一个只有一帧的镜头」注册进 shots2，这样能直接用
 * 现有的 driver + Chrome 管线出 PNG，不需要另写一套浏览器启动逻辑。
 *
 * 用法：
 *   node driver.mjs --plan=<只有这一镜的 plan> --out=x.mp4 --frames=1
 * 然后从 frames/ 里取那一张 PNG。
 */

import { Canvas, rgb, mix, shade, hash01, INK } from './paint.js'
import { drawFigure, PROPORTION, face, skeleton } from './figure.js'
import { holdHands, hand, hugArms } from './contact.js'

const GIRL = {
  kind: 'girl', cloth: [206, 118, 104], cloth2: [96, 88, 108],
  hair: [58, 42, 48], skin: [247, 216, 194],
}
const BOY = {
  kind: 'boy', cloth: [124, 146, 178], cloth2: [78, 86, 112],
  hair: [46, 38, 44], skin: [244, 212, 190],
}

function label(c, x, y, text, size = 22, color = INK, anchor = 'center') {
  c.save()
  c.font = `700 ${size}px "Microsoft YaHei","PingFang SC",sans-serif`
  c.textAlign = anchor
  c.textBaseline = 'middle'
  c.fillStyle = rgb(color)
  c.fillText(text, x, y)
  c.restore()
}

function line(c, x0, y0, x1, y1, color = [150, 138, 122], width = 1, dash = []) {
  c.save()
  c.strokeStyle = rgb(color, 0.7)
  c.lineWidth = width
  c.setLineDash(dash)
  c.beginPath()
  c.moveTo(x0, y0)
  c.lineTo(x1, y1)
  c.stroke()
  c.restore()
}

/** 角色设定图：三视图 + 比例标注 + 表情表。 */
export function characterSheet(c, t, p) {
  const W = c.w
  const H = c.h
  const ctx = c.ctx

  ctx.fillStyle = rgb([243, 236, 222])
  ctx.fillRect(0, 0, W, H)
  // 纸纹：细密短线。
  //
  // 上一版画了 3200 根、每根 ±14px，密度 0.49——整张纸读起来是灰的，
  // 人物反而糊在里面。现在降到 1100 根、更短、更淡，只在空白处做质感。
  for (let i = 0; i < 1100; i++) {
    const x = hash01(`px${i}`) * W
    const y = hash01(`py${i}`) * H
    ctx.strokeStyle = hash01(`pc${i}`) > 0.5
      ? 'rgba(160,148,130,0.055)' : 'rgba(255,252,242,0.07)'
    ctx.lineWidth = 1
    ctx.beginPath()
    ctx.moveTo(x, y)
    ctx.lineTo(x + (hash01(`pd${i}`) - 0.5) * 9, y + (hash01(`pe${i}`) - 0.5) * 3)
    ctx.stroke()
  }

  label(ctx, W / 2, 52, '主角设定 · 蜡笔粗线小人', 34, [40, 34, 44])
  label(ctx, W / 2, 90, '全片唯一标准：比例 / 关节 / 五官 以此图为准', 19, [110, 100, 92])

  const FIG_H = 520
  const baseY = 750
  // 间距要够：身高 520 的人肩宽约 150，三个视图中心至少隔 290 才不粘连
  const cols = [
    { x: 230, name: '正面', facing: 1, pose: 'stand', look: 0 },
    { x: 530, name: '侧面 · 走', facing: 1, pose: 'walk', look: 0.4 },
    { x: 830, name: '背面', facing: -1, pose: 'stand', look: 0 },
  ]
  for (const col of cols) {
    drawFigure(c, col.x, baseY, FIG_H, {
      ...GIRL, t: 0.6, expr: 'neutral', pose: col.pose,
      facing: col.facing, seed: `g${col.name}`, look: col.look, boil: 0,
    })
    line(ctx, col.x - 95, baseY, col.x + 95, baseY, [130, 118, 104], 1.4, [4, 4])
    label(ctx, col.x, baseY + 34, col.name, 20, [80, 72, 68])
  }

  // 比例标注
  const hx = 230
  const sk = skeleton(hx, baseY, FIG_H, { facing: 1, pose: 'stand' })
  const topY = sk.head[1] - sk.headR
  label(ctx, hx - 112, topY + (baseY - topY) * 0.5,
    `${(1 / PROPORTION.head).toFixed(1)} 头身`, 19, [150, 90, 80])
  line(ctx, hx - 86, topY, hx - 86, baseY, [190, 120, 110], 1.6, [6, 5])
  const marks = [
    { y: sk.head[1], t: '头心' },
    { y: sk.shoulder[1], t: '肩' },
    { y: sk.arms[1].elbow[1], t: '肘' },
    { y: sk.hip[1], t: '胯' },
    { y: sk.arms[1].hand[1], t: '手' },
  ]
  for (const m of marks) {
    line(ctx, hx - 80, m.y, hx + 80, m.y, [180, 160, 140], 1, [3, 5])
    label(ctx, hx + 96, m.y, m.t, 16, [140, 128, 114], 'left')
  }

  // 男孩
  const BOY_X = 1180
  drawFigure(c, BOY_X, baseY, FIG_H, {
    ...BOY, t: 0.6, expr: 'neutral', pose: 'stand', facing: 1, seed: 'boy', boil: 0,
  })
  line(ctx, BOY_X - 95, baseY, BOY_X + 95, baseY, [130, 118, 104], 1.4, [4, 4])
  label(ctx, BOY_X, baseY + 34, '男孩 · 同一套比例', 20, [80, 72, 68])

  // 表情表
  const EXPR_Y = 880
  label(ctx, W / 2, 838, '表情表 · 只有眼睛和嘴', 24, [40, 34, 44])
  const exprKeys = ['neutral', 'happy', 'shy', 'sad', 'cry', 'surprise', 'speak', 'look_up']
  const cellW = 178
  const startX = (W - cellW * exprKeys.length) / 2 + cellW / 2
  exprKeys.forEach((key, i) => {
    const cx = startX + i * cellW
    const R = 46
    ctx.save()
    ctx.fillStyle = rgb(GIRL.skin, 0.97)
    ctx.strokeStyle = rgb([46, 38, 44], 0.9)
    ctx.lineWidth = 5
    ctx.beginPath()
    ctx.ellipse(cx, EXPR_Y, R, R * 1.04, 0, 0, Math.PI * 2)
    ctx.fill()
    ctx.stroke()
    ctx.restore()
    ctx.save()
    ctx.fillStyle = rgb(GIRL.hair, 0.96)
    ctx.beginPath()
    ctx.ellipse(cx, EXPR_Y - R * 0.55, R * 1.03, R * 0.66, 0, Math.PI, Math.PI * 2)
    ctx.fill()
    ctx.restore()
    face(c, [cx, EXPR_Y], R, key, { t: 0.4, seed: `ex${key}`, blink: false })
    label(ctx, cx, EXPR_Y + R + 32, key, 15, [110, 100, 92])
  })

  label(ctx, W / 2, 1032,
    '粗线 8–14px · 手绘抖动 8fps · 关节并集轮廓（不出现内线） · 五官只用眼睛和嘴',
    17, [130, 120, 110])
  label(ctx, W / 2, 1062,
    '禁用：圆头豆豆眼 / 腮红 / 没脖子 / 圆角矩形身体（huashu 停用清单）',
    16, [170, 110, 100])
}

/** 接触动作草图：牵手 / 拥抱，各出正侧两个角度。 */
export function contactSketch(c, t, p) {
  const W = c.w
  const H = c.h
  const ctx = c.ctx
  ctx.fillStyle = rgb([243, 236, 222])
  ctx.fillRect(0, 0, W, H)
  for (let i = 0; i < 2600; i++) {
    const x = hash01(`sx${i}`) * W
    const y = hash01(`sy${i}`) * H
    ctx.strokeStyle = hash01(`sc${i}`) > 0.5
      ? 'rgba(150,138,120,0.06)' : 'rgba(255,252,242,0.09)'
    ctx.lineWidth = 1
    ctx.beginPath()
    ctx.moveTo(x, y)
    ctx.lineTo(x + (hash01(`sd${i}`) - 0.5) * 12, y + (hash01(`se${i}`) - 0.5) * 4)
    ctx.stroke()
  }

  label(ctx, W / 2, 50, '接触动作草图 · 待确认', 32, [40, 34, 44])
  label(ctx, W / 2, 86, '牵手 / 拥抱 —— 确认后才写进正片', 18, [120, 100, 92])

  const H2 = 400
  const baseY = 620

  // ---- 1. 牵手（侧面）----
  label(ctx, 240, 140, '① 牵手 · 侧面', 21, [60, 52, 58])
  const g1 = drawFigure(c, 180, baseY, H2, {
    ...GIRL, t: 0.5, expr: 'happy', pose: 'hold', facing: 1, seed: 'h1g', boil: 0,
  })
  const b1 = drawFigure(c, 330, baseY, H2, {
    ...BOY, t: 0.5, expr: 'smile_soft', pose: 'hold', facing: -1, seed: 'h1b', boil: 0,
  })
  // 握持：和正片完全同一个函数（holdHands）
  const hold = holdHands(c, g1.hand, b1.hand, {
    t: 0.5, size: H2 * 0.115, seed: 'sk',
  })
  const hx1 = hold.x
  const hy1 = hold.y
  // 握持处放大圈
  ctx.save()
  ctx.strokeStyle = rgb([190, 110, 96], 0.8)
  ctx.lineWidth = 2
  ctx.setLineDash([5, 4])
  ctx.beginPath()
  ctx.arc(hx1, hy1, 46, 0, Math.PI * 2)
  ctx.stroke()
  ctx.restore()
  label(ctx, hx1, hy1 + 70, '手扣在一起（不是贴着手边）', 15, [170, 100, 90])
  line(ctx, 140, baseY, 380, baseY, [130, 118, 104], 1.2, [4, 4])

  // ---- 2. 拥抱（正面）----
  label(ctx, 700, 140, '② 拥抱 · 正面', 21, [60, 52, 58])
  const g2 = drawFigure(c, 660, baseY, H2, {
    ...GIRL, t: 0.5, expr: 'happy', pose: 'hug', facing: 1, seed: 'h2g', boil: 0,
  })
  const b2 = drawFigure(c, 760, baseY, H2, {
    ...BOY, t: 0.5, expr: 'smile_soft', pose: 'hug', facing: -1, seed: 'h2b', boil: 0,
  })
  // 环抱：和正片完全同一个函数（hugArms）
  hugArms(c, g2, b2, { t: 0.5, height: H2 })
  label(ctx, 710, baseY + 46, '手臂环到对方背上', 15, [170, 100, 90])
  line(ctx, 580, baseY, 850, baseY, [130, 118, 104], 1.2, [4, 4])

  // ---- 3. 特写：握持的手 ----
  label(ctx, 1120, 140, '③ 握持特写（大图）', 21, [60, 52, 58])
  const CX = 1120
  const CY = 400
  const SZ = 110
  // 左手（女孩）
  ctx.save()
  ctx.fillStyle = rgb(GIRL.skin, 0.98)
  ctx.strokeStyle = rgb([46, 38, 44], 0.92)
  ctx.lineWidth = 9
  ctx.beginPath()
  ctx.ellipse(CX - SZ * 0.42, CY, SZ * 0.52, SZ * 0.44, -0.18, 0, Math.PI * 2)
  ctx.fill()
  ctx.stroke()
  ctx.restore()
  // 右手（男孩）
  ctx.save()
  ctx.fillStyle = rgb(BOY.skin, 0.98)
  ctx.strokeStyle = rgb([46, 38, 44], 0.92)
  ctx.lineWidth = 9
  ctx.beginPath()
  ctx.ellipse(CX + SZ * 0.42, CY, SZ * 0.52, SZ * 0.44, 0.18, 0, Math.PI * 2)
  ctx.fill()
  ctx.stroke()
  ctx.restore()
  // 交扣的手指：四道弧
  for (let i = 0; i < 4; i++) {
    const fy = CY - SZ * 0.30 + i * SZ * 0.20
    ctx.save()
    ctx.strokeStyle = rgb([46, 38, 44], 0.9)
    ctx.lineWidth = 12
    ctx.lineCap = 'round'
    ctx.beginPath()
    ctx.arc(CX, fy, SZ * 0.40, -0.18 * Math.PI, 0.18 * Math.PI)
    ctx.stroke()
    ctx.restore()
  }
  // 手腕
  ctx.save()
  ctx.strokeStyle = rgb([46, 38, 44], 0.85)
  ctx.lineWidth = 16
  ctx.lineCap = 'round'
  ctx.beginPath()
  ctx.moveTo(CX - SZ * 0.86, CY + SZ * 0.22)
  ctx.lineTo(CX - SZ * 0.52, CY + SZ * 0.08)
  ctx.moveTo(CX + SZ * 0.86, CY + SZ * 0.22)
  ctx.lineTo(CX + SZ * 0.52, CY + SZ * 0.08)
  ctx.stroke()
  ctx.restore()
  label(ctx, CX, CY + SZ * 1.35, '四指交扣 · 拇指压在上方', 16, [170, 100, 90])

  label(ctx, W / 2, H - 46,
    '这两个动作在正片里只出现在 hands_close / field_walk / hands_hold_close / embrace_close 四镜',
    17, [130, 120, 110])
}
