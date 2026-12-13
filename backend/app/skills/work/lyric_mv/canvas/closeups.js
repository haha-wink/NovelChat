/**
 * 特写镜头：用统一的蜡笔小人放大，不再各画一套脸。
 *
 * ## 为什么要重写
 *
 * 上一版这 4 个特写（她低头 / 他的脸 / 她的侧脸 / 车窗里的脸）
 * 各自画了一遍手绘五官：各自定 headR、各自定眼睛位置、各自定腮红和睫毛。
 * 结果同一个角色在远景和特写里长得不一样——这是「人物构造很诡异」的
 * 最直接原因。
 *
 * 现在全部改成：**`drawFigure()` 放大**。
 * 特写和远景的差别只在 `height`，比例、关节、五官位置完全一致。
 * 需要额外细节（睫毛、泪痕、窗光轮廓）时，用 `face()` 的参数控制，
 * 不另画一套。
 *
 * ## 特写怎么拍
 *
 * 人物在画面里的位置按「景别」定，不是靠整帧缩放：
 * - 近景：`height` = 画面高的 1.2–1.6 倍，人物从画面下缘伸进来
 * - 特写：`height` = 画面高的 2.0–2.6 倍，只露出头和肩
 * - 大特写：`height` = 画面高的 3.0 倍以上，只露出脸
 *
 * 这样「换景别」是真的重画了不同大小的东西，不是把同一张图放大。
 */

import {
  mix, shade, rgb, hash01, hashRange, clamp, smooth, ramp,
  rectPoints, ellipsePoints, arcPoints, INK, CREAM,
} from './paint.js'
import { mood } from './palette.js'
import * as S from './scenes2.js'
import { drawFigure, face, skeleton, PROPORTION } from './figure.js'

const pal = (p) => mood(p.mood || 'memory')
const prog = (p) => clamp((p.local || 0) / Math.max(0.3, p.dur || 1))

const GIRL = {
  kind: 'girl', cloth: [206, 118, 104], cloth2: [96, 88, 108],
  hair: [58, 42, 48], skin: [247, 216, 194],
}
const BOY = {
  kind: 'boy', cloth: [124, 146, 178], cloth2: [78, 86, 112],
  hair: [46, 38, 44], skin: [244, 212, 190],
}

/**
 * 近景/特写通用：人物放大的位置。
 *
 * 返回 `{ x, groundY, height }`，交给 `drawFigure`。
 * 人物从画面下缘伸进来——这是近景的正确构图，
 * 不是「整帧放大」（那样四周会被裁掉，构图和远景一样）。
 */
function closeupFraming(c, scale, opts = {}) {
  const { offsetX = 0, offsetY = 0 } = opts
  const h = c.h * scale
  return {
    x: c.w * (0.5 + offsetX),
    // 头顶在画面上方 12%，脚在画面下方 8%：这样头肩占满画面
    groundY: c.h * (1.08 + offsetY),
    height: h,
  }
}

// ===========================================================================
// 她低头害羞
// ===========================================================================

export function girlClose(c, t, p) {
  const P = pal(p)
  const k = prog(p)

  // 背景：虚化的麦田（保持远景的空间感，人物才不孤立）
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40),
    mix(P.sky[2], CREAM, 0.22), { alpha: 0.9, blur: 9, edge: 0, seed: 'gcbg', layers: 2 })
  c.poly(rectPoints(-40, c.h * 0.6, c.w + 40, c.h + 40),
    mix(P.ground, CREAM, 0.3), { alpha: 0.72, blur: 12, edge: 0, seed: 'gcbg2', layers: 2 })
  S.komorebi(c, { t, count: 20, seed: 'gck', alpha: 0.36, area: [0, 0, c.w, c.h * 0.8] })
  S.wheat(c, P, { t, horizon: 0.62, density: 70, seed: 'gcw', wind: 1.3 })

  // 人物：近景，头肩占画面。scale 1.35 = 身高是画面高的 1.35 倍
  const fr = closeupFraming(c, 1.35, { offsetX: -0.02, offsetY: 0.02 })
  drawFigure(c, fr.x, fr.groundY, fr.height, {
    ...GIRL, t, expr: 'shy', pose: 'stand', facing: 1,
    seed: 'gcf', boil: 8, look: 0.35,
  })

  // 光：从右上来，压一层暖光在她脸上
  c.glow(c.w * 0.62, c.h * 0.34, c.w * 0.42, [255, 244, 214], { strength: 0.22 })
  // 暗角
  c.shadeArea(rectPoints(-40, -40, c.w + 40, c.h + 40), [24, 20, 32],
    { alpha: 0.20, blur: c.h * 0.14 })
}

// ===========================================================================
// 男孩的脸：眉头皱起来
// ===========================================================================

export function boyClose(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40),
    mix(P.sky[1], CREAM, 0.4), { alpha: 0.9, blur: 9, edge: 0, seed: 'bcbg', layers: 2 })
  c.poly(rectPoints(-40, c.h * 0.62, c.w + 40, c.h + 40),
    mix(P.ground, CREAM, 0.28), { alpha: 0.7, blur: 11, edge: 0, seed: 'bcbg2', layers: 2 })
  S.komorebi(c, { t, count: 16, seed: 'bck', alpha: 0.3 })

  const fr = closeupFraming(c, 1.42, { offsetX: 0.03, offsetY: 0.02 })
  drawFigure(c, fr.x, fr.groundY, fr.height, {
    ...BOY, t, expr: 'determined', pose: 'stand', facing: -1,
    seed: 'bcf', boil: 8, look: -0.2,
  })

  c.glow(c.w * 0.38, c.h * 0.32, c.w * 0.40, [255, 246, 220], { strength: 0.20 })
  c.shadeArea(rectPoints(-40, -40, c.w + 40, c.h + 40), [24, 20, 32],
    { alpha: 0.18, blur: c.h * 0.13 })
}

// ===========================================================================
// 她的侧脸：窗光勾轮廓
// ===========================================================================

export function girlWindowClose(c, t, p) {
  const P = pal(p)
  const k = prog(p)

  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40), shade(P.sky[0], 0.2), {
    alpha: 0.94, blur: 7, edge: 0, seed: 'gwcw', layers: 2,
  })
  S.cityBlocks(c, P, { t, horizon: 0.6, layers: 2, seed: 'gwcc', lit: 0.9, lights: 0.9 })
  c.shadeArea(rectPoints(-40, -40, c.w + 40, c.h + 40), shade(P.sky[0], 0.25),
    { alpha: 0.4, blur: c.h * 0.07 })
  S.rainGlass(c, { t, alpha: 0.4, seed: 'gwcrg', count: 20 })

  // 侧脸：facing 侧转 + look 偏
  const fr = closeupFraming(c, 1.55, { offsetX: -0.06, offsetY: 0.03 })
  drawFigure(c, fr.x, fr.groundY, fr.height, {
    ...GIRL, cloth: [96, 100, 128], t, expr: 'sad', pose: 'stand',
    facing: 1, seed: 'gwcf', boil: 8, look: 0.55,
  })

  // 窗光勾轮廓：沿着人物右侧描一道暖光
  const sk = skeleton(fr.x, fr.groundY, fr.height, { facing: 1, pose: 'stand' })
  c.ink(arcPoints(sk.head[0] + sk.headR * 0.15, sk.head[1],
    sk.headR * 1.10, sk.headR * 1.14, -0.45 * Math.PI, 0.40 * Math.PI, 14),
    mix(P.light, CREAM, 0.5), {
      width: sk.headR * 0.13, alpha: 0.5, t, seed: 'gwcrim', boil: sk.headR * 0.02,
    })

  c.shadeArea(rectPoints(-40, -40, c.w + 40, c.h + 40), [24, 20, 32],
    { alpha: 0.20, blur: c.h * 0.13 })
}

// ===========================================================================
// 车窗里的脸：玻璃反光叠在脸上，泪痕
// ===========================================================================

export function trainWindowFace(c, t, p) {
  const P = pal(p)
  const k = prog(p)

  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40), shade(P.sky[1], 0.2), {
    alpha: 0.94, blur: 7, edge: 0, seed: 'twfbg', layers: 2,
  })
  // 窗外：掠过的灯 + 建筑剪影 + 电线杆（提供高频边缘，见 V2.md 的教训）
  const offset = (t * 320) % (c.w * 0.4)
  for (let i = 0; i < 8; i++) {
    const x = i * c.w * 0.16 - offset
    const col = i % 3 === 0 ? [255, 190, 130] : [255, 226, 180]
    c.poly(rectPoints(x, c.h * 0.24, x + c.w * 0.10, c.h * 0.32), col, {
      alpha: 0.24, blur: c.h * 0.04, edge: 0, seed: `twfl${i}`,
    })
  }
  const boff = (t * 240) % (c.w * 0.30)
  for (let i = -1; i < 6; i++) {
    const bx = i * c.w * 0.30 - boff
    const bh = c.h * (0.10 + hash01(`twfb${i}`) * 0.16)
    c.poly(rectPoints(bx, c.h * 0.42 - bh, bx + c.w * 0.22, c.h * 0.42),
      shade(P.sky[0], 0.32), {
        alpha: 0.55, blur: 3, edge: 0.14, seed: `twfbuild${i}`, layers: 2,
      })
  }
  for (let i = -1; i < 5; i++) {
    const px = i * c.w * 0.42 - (t * 420) % (c.w * 0.42)
    c.ink([[px, c.h * 0.10], [px, c.h * 0.46]], shade(P.sky[0], 0.4), {
      width: 3.5, alpha: 0.55, t, seed: `twfpole${i}`, boil: 0.4, taper: false,
    })
  }

  // 她：大特写，靠左，垂着眼
  const fr = closeupFraming(c, 1.70, { offsetX: -0.10, offsetY: 0.04 })
  drawFigure(c, fr.x, fr.groundY, fr.height, {
    ...GIRL, t, expr: 'cry', pose: 'stand', facing: 1,
    seed: 'twff', boil: 8, look: 0.2,
  })

  // 泪痕：两道从眼角往下（用 face 的眼睛位置算，不另定）
  const sk = skeleton(fr.x, fr.groundY, fr.height, { facing: 1, pose: 'stand' })
  const tear = smooth(ramp(p.local, 0.3, Math.max(1.0, p.dur * 0.85)))
  const eyeY = sk.head[1] + sk.headR * 0.06
  for (const side of [-1, 1]) {
    const ex = sk.head[0] + side * sk.headR * 0.40
    const end = eyeY + sk.headR * (0.20 + tear * 0.85)
    c.ink([[ex, eyeY + sk.headR * 0.14], [ex + side * sk.headR * 0.04, end]],
      [206, 224, 240], {
        width: sk.headR * 0.075, alpha: 0.5 * tear, t, seed: `twftear${side}`,
        boil: sk.headR * 0.012, taper: true,
      })
  }

  // 玻璃反光：斜着一条亮带
  const ctx = c.ctx
  ctx.save()
  ctx.translate(c.w * 0.5, c.h * 0.5)
  ctx.rotate(-0.55)
  const g = ctx.createLinearGradient(-c.w * 0.5, 0, c.w * 0.5, 0)
  g.addColorStop(0, rgb([255, 255, 255], 0))
  g.addColorStop(0.45, rgb([255, 255, 255], 0.10))
  g.addColorStop(0.55, rgb([255, 255, 255], 0.14))
  g.addColorStop(1, rgb([255, 255, 255], 0))
  ctx.fillStyle = g
  ctx.fillRect(-c.w * 0.6, -c.h * 0.06, c.w * 1.2, c.h * 0.12)
  ctx.restore()

  // 窗框
  c.poly(rectPoints(-40, -40, c.w * 0.05, c.h + 40), shade(P.build[2], 0.3),
    { alpha: 0.9, blur: 3, edge: 0.1, seed: 'twffl', layers: 2 })
  c.poly(rectPoints(c.w * 0.95, -40, c.w + 40, c.h + 40), shade(P.build[2], 0.3),
    { alpha: 0.9, blur: 3, edge: 0.1, seed: 'twffr2', layers: 2 })
  c.shadeArea(rectPoints(-40, -40, c.w + 40, c.h + 40), [24, 20, 32],
    { alpha: 0.18, blur: c.h * 0.12 })
}
