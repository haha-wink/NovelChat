/**
 * 场景零件 v2：给 71 个镜头用的积木。
 *
 * 和 v1 的 scenes.js 的区别：
 * - **每个零件都带母题动画**（风、光斑、飘动），画面不会「死」；
 * - 天空/地面用多层水彩洗染（`wash` 的 layers），有颜料感；
 * - 不再有「星空」这种万能背景——每类场景都写得具体。
 *
 * 约定：所有函数都是 t 的纯函数，随机数走 `hash01(key)`。
 */

import {
  Canvas, mix, shade, rgb, hash01, hashRange, clamp, smooth, ramp,
  rectPoints, ellipsePoints, arcPoints, hillPoints, INK, CREAM,
} from './paint.js'
import { cel, smoothPath, rectPath, ellipsePath, castShadow, impasto, lightPool } from './style.js'
import { drawFigure, PROPORTION, face } from './figure.js'

// ---------------------------------------------------------------------------
// 天空
// ---------------------------------------------------------------------------

/**
 * 天空：三段渐变 + 云 + 大气光。
 *
 * ``kind`` 决定云量：``clear`` 无云、``cloud`` 几朵、``overcast`` 满天。
 */
export function sky(c, pal, opts = {}) {
  const {
    t = 0, horizon = 0.62, seed = 'sky',
    kind = 'cloud', cloud = 0.6, drift = 1.0,
  } = opts
  const [top, mid, low] = pal.sky
  const hy = c.h * horizon

  // 底：一次渐变（快），再用两层低 α 洗染叠出水彩的不均匀
  const g = c.ctx.createLinearGradient(0, 0, 0, hy + 10)
  g.addColorStop(0, rgb(top))
  g.addColorStop(0.55, rgb(mid))
  g.addColorStop(1, rgb(low))
  c.ctx.save()
  c.ctx.fillStyle = g
  c.ctx.fillRect(-4, -4, c.w + 8, hy + 12)
  c.ctx.restore()

  // 大气：地平线附近压一层暖雾
  c.poly(rectPoints(-40, hy - c.h * 0.16, c.w + 40, hy + c.h * 0.04),
    mix(low, CREAM, 0.42), {
      alpha: 0.30, blur: c.h * 0.055, edge: 0, seed: `${seed}fog`, layers: 2,
    })

  // 云：3–9 团，慢慢飘（每团自己的速度）
  if (kind !== 'clear') {
    const count = kind === 'overcast' ? 9 : 5
    for (let i = 0; i < count; i++) {
      const baseX = hashRange(`${seed}cx${i}`, -0.15, 1.15) * c.w
      const speed = hashRange(`${seed}cv${i}`, 4, 14) * drift
      const x = ((baseX + t * speed) % (c.w * 1.4)) - c.w * 0.2
      const y = c.h * hashRange(`${seed}cy${i}`, 0.06, 0.42) * (horizon / 0.62)
      const scale = hashRange(`${seed}cs${i}`, 0.6, 1.5)
      const puffs = 5
      for (let p = 0; p < puffs; p++) {
        const px = x + (p - puffs / 2) * c.w * 0.032 * scale
        const py = y + Math.sin(p * 1.7 + i) * c.h * 0.008
        const r = c.w * hashRange(`${seed}cr${i}${p}`, 0.018, 0.038) * scale
        c.blob(px, py, r, mix(CREAM, mid, 0.22), {
          alpha: 0.30 * cloud, blur: r * 0.7, squash: 0.62,
          seed: `${seed}cp${i}${p}`, wobble: 0.18,
        })
      }
    }
  }

  // 太阳/月亮的位置由各镜头自己加（不是每个镜头都有）
}

/** 远山：三层，越远越淡越蓝。 */
export function hills(c, pal, opts = {}) {
  const { horizon = 0.62, layers = 3, t = 0, seed = 'hill', phase = 0 } = opts
  const hy = c.h * horizon
  for (let layer = layers; layer >= 1; layer--) {
    const depth = layer / layers
    const baseY = hy - depth * c.h * 0.09
    let color = mix(pal.hill2, pal.hill, 1 - depth)
    color = mix(color, pal.sky[2], depth * 0.5)
    const pts = hillPoints(c.w, baseY, c.h * (0.03 + 0.05 * depth),
      `${seed}${layer}`, 6, phase + Math.sin(t * 0.12) * 0.3)
    c.poly(pts, color, {
      alpha: 0.52 - depth * 0.1, blur: c.h * 0.018, edge: 0.12,
      wobble: 5, seed: `${seed}w${layer}`, layers: 2,
    })
  }
}

/** 地面：近处压深，加一层草的质感。 */
export function ground(c, pal, opts = {}) {
  const { horizon = 0.62, t = 0, seed = 'g', grass = 0.5 } = opts
  const hy = c.h * horizon
  c.poly(rectPoints(-40, hy - 6, c.w + 40, c.h + 40), pal.ground, {
    alpha: 0.60, blur: c.h * 0.05, edge: 0.08, seed: `${seed}base`, layers: 2,
  })
  c.poly(rectPoints(-40, c.h * 0.84, c.w + 40, c.h + 40), pal.ground2, {
    alpha: 0.44, blur: c.h * 0.06, edge: 0, seed: `${seed}near`, layers: 2,
  })
  // 草叶：一层短线，被风吹得摆
  if (grass > 0) {
    const count = Math.round(120 * grass)
    const ctx = c.ctx
    ctx.save()
    ctx.lineCap = 'round'
    for (let i = 0; i < count; i++) {
      const depth = hash01(`${seed}gd${i}`)
      const y = hy + depth * (c.h - hy) * 1.05
      const x = hashRange(`${seed}gx${i}`, -20, c.w + 20)
      const scale = 0.4 + depth * 1.4
      const sway = Math.sin(t * 1.5 + x * 0.014 + depth * 2.4) * 7 * scale
      ctx.globalAlpha = 0.28 + depth * 0.28
      ctx.strokeStyle = rgb(mix(shade(pal.ground, 0.12), [120, 150, 96], 0.5))
      ctx.lineWidth = Math.max(1, 1.6 * scale)
      ctx.beginPath()
      ctx.moveTo(x, y)
      ctx.quadraticCurveTo(x + sway * 0.4, y - 9 * scale, x + sway, y - 16 * scale)
      ctx.stroke()
    }
    ctx.restore()
  }
}

/**
 * 麦田：会摆的麦穗。
 *
 * 这是本片最重要的母题——每片麦田都要有风浪扫过，不能静止。
 */
export function wheat(c, pal, opts = {}) {
  const {
    t = 0, horizon = 0.62, density = 150, seed = 'wheat',
    wind = 1, golden = 0,
  } = opts
  const hy = c.h * horizon
  const ctx = c.ctx
  ctx.save()
  ctx.lineCap = 'round'
  for (let i = 0; i < density; i++) {
    const depth = hash01(`${seed}d${i}`)
    const y = hy + depth * (c.h - hy) * 1.06
    const x = hashRange(`${seed}x${i}`, -20, c.w + 20)
    const scale = 0.45 + depth * 1.5
    // 风是一阵一阵的：相位沿 x 推进，看得出一道风浪扫过
    const gust = 0.5 + 0.5 * Math.sin(3.1 * t - 0.018 * x)
    // 摆幅：从 9 提到 16（近处再乘 scale，最大约 40px）。
    // 上一版 9px 在 1280 宽画面上只有 0.7%，12fps 下相邻帧几乎一样——
    // 麦田是这片子最主要的母题，它不动，整个画面就死了。
    const sway = Math.sin(t * 1.7 + x * 0.012 + depth * 3) * 16 * scale * wind
      + gust * 9 * scale * wind
    const height = 28 * scale
    let color = mix(shade(pal.ground, 0.05), [226, 196, 128], 0.45 + depth * 0.4)
    if (golden > 0) color = mix(color, [244, 198, 108], golden * 0.7)
    ctx.globalAlpha = 0.5 + depth * 0.32
    ctx.strokeStyle = rgb(color)
    ctx.lineWidth = Math.max(1, 2.1 * scale)
    ctx.beginPath()
    ctx.moveTo(x, y)
    ctx.quadraticCurveTo(x + sway * 0.4, y - height * 0.6, x + sway, y - height)
    ctx.stroke()
    // 麦穗头
    ctx.globalAlpha = 0.5 + depth * 0.34
    ctx.fillStyle = rgb(mix([236, 206, 138], [250, 214, 120], golden))
    ctx.beginPath()
    ctx.ellipse(x + sway, y - height, 2.4 * scale, 3.8 * scale, 0, 0, Math.PI * 2)
    ctx.fill()
  }
  ctx.restore()
}

/** 远处小镇：屋顶、炊烟、窗灯。 */
export function town(c, pal, opts = {}) {
  const {
    horizon = 0.62, t = 0, scale = 1, seed = 'town',
    lights = 0.4, smoke = 0.5,
  } = opts
  const hy = c.h * horizon
  const baseY = hy + c.h * 0.012
  const body = mix(pal.hill2, [206, 196, 186], 0.32)
  const roof = mix(pal.accent, [150, 110, 100], 0.38)
  let x = -30
  let index = 0
  while (x < c.w + 30) {
    const w = hashRange(`${seed}w${index}`, 44, 104) * scale
    const h = hashRange(`${seed}h${index}`, 32, 88) * scale
    const kind = hash01(`${seed}k${index}`)
    if (kind > 0.74) {
      // 树：树冠会摇
      const sway = Math.sin(t * 1.1 + index) * 2.5 * scale
      c.blob(x + w * 0.4 + sway, baseY - h * 0.36, h * 0.44,
        mix(body, [104, 136, 104], 0.55), {
          alpha: 0.52, blur: 6 * scale, seed: `${seed}tree${index}`, wobble: 0.16,
        })
      c.ink([[x + w * 0.4, baseY], [x + w * 0.4, baseY - h * 0.4]],
        shade(body, 0.3), { width: 2 * scale, alpha: 0.45, t, seed: `${seed}tr${index}` })
    } else {
      c.poly(rectPoints(x, baseY - h, x + w, baseY), body, {
        alpha: 0.58, blur: 4 * scale, edge: 0.1, wobble: 2,
        seed: `${seed}b${index}`, layers: 2,
      })
      // 屋顶
      c.poly([
        [x - 6 * scale, baseY - h],
        [x + w / 2, baseY - h - hashRange(`${seed}r${index}`, 12, 32) * scale],
        [x + w + 6 * scale, baseY - h],
      ], roof, {
        alpha: 0.62, blur: 4 * scale, edge: 0.14, wobble: 2,
        seed: `${seed}roof${index}`, layers: 2,
      })
      // 窗灯：会闪
      if (lights > 0) {
        for (let k = 0; k < 2; k++) {
          if (hash01(`${seed}l${index}${k}`) < lights) {
            const wx = x + w * (0.26 + 0.44 * k)
            const flick = 0.8 + 0.2 * Math.sin(t * 1.6 + index * 2.1 + k)
            c.glow(wx, baseY - h * 0.56, 15 * scale, [255, 214, 140],
              { strength: 0.5 * lights * flick })
          }
        }
      }
      // 炊烟
      if (smoke > 0 && hash01(`${seed}sm${index}`) < smoke) {
        for (let k = 0; k < 4; k++) {
          const rise = ((t * 0.18 + k / 4 + hash01(`${seed}so${index}`)) % 1)
          const sx = x + w * 0.5 - rise * 26 * scale
            + Math.sin(t * 0.9 + k) * 5 * scale
          const sy = baseY - h - rise * 70 * scale
          c.blob(sx, sy, (5 + rise * 13) * scale, mix(CREAM, body, 0.2), {
            alpha: (1 - rise) * 0.42, blur: (4 + rise * 7) * scale,
            seed: `${seed}sm${index}${k}`, wobble: 0.2,
          })
        }
      }
    }
    x += w + hashRange(`${seed}g${index}`, 4, 24) * scale
    index++
  }
}

/** 城市楼群：三层，窗灯闪烁。 */
export function cityBlocks(c, pal, opts = {}) {
  const {
    t = 0, horizon = 0.62, layers = 3, seed = 'city',
    lit = 0.7, lights = 0.5, recede = 0,
  } = opts
  const hy = c.h * horizon
  const build = pal.build || [
    mix(pal.sky[2], shade(pal.hill2, 0.35), 0.5),
    shade(pal.hill2, 0.3), shade(pal.hill2, 0.55),
  ]
  const ctx = c.ctx
  for (let layer = layers; layer >= 1; layer--) {
    const depth = layer / layers
    const near = 1 - depth
    const baseY = hy + c.h * (0.02 + 0.05 * near)
    const stop = Math.min(build.length - 1,
      Math.max(0, Math.round(near * (build.length - 1))))
    const color = build[stop]
    let x = -40 - recede * c.w * 0.3
    let index = 0
    while (x < c.w + 40) {
      const w = hashRange(`${seed}${layer}w${index}`, 40, 128) * (0.6 + depth * 0.6)
      const h = hashRange(`${seed}${layer}h${index}`, 60, 300) * (0.5 + depth * 0.8)
      c.poly(rectPoints(x, baseY - h, x + w, baseY + 6), color, {
        alpha: 0.84 + near * 0.12, blur: 2 + near * 3, edge: 0.16,
        wobble: 1.5, seed: `${seed}${layer}b${index}`, layers: 2,
      })
      c.ink([[x, baseY - h], [x + w, baseY - h]], shade(color, 0.35), {
        width: 2, alpha: 0.32 + near * 0.22, t,
        seed: `${seed}${layer}t${index}`, boil: 0.6, taper: false,
      })
      // 窗
      const cols = Math.max(1, Math.floor(w / (14 + 8 * (1 - depth))))
      const rows = Math.max(1, Math.floor(h / (20 + 10 * (1 - depth))))
      const winSize = (2.4 + lights * 2.2) * (0.7 + depth * 0.7)
      ctx.save()
      ctx.fillStyle = rgb(mix(pal.light, [255, 214, 140], 0.45))
      for (let cc = 0; cc < cols; cc++) {
        for (let rr = 0; rr < rows; rr++) {
          const key = `${seed}${layer}${index}${cc}${rr}`
          if (hash01(key) > lit) continue
          const wx = x + 6 + (w - 12) * (cc + 0.5) / cols
          const wy = baseY - h + 8 + (h - 16) * (rr + 0.5) / rows
          const flick = 0.7 + 0.3 * Math.sin(t * 0.8 + hash01(`${key}f`) * 6.28)
          ctx.globalAlpha = clamp(0.5 + lights * 0.4) * flick * (0.55 + near * 0.45)
          ctx.fillRect(wx - winSize / 2, wy - winSize / 2, winSize, winSize)
        }
      }
      ctx.restore()
      if (lights > 0.4) {
        for (let cc = 0; cc < 4; cc++) {
          const gx = x + w * (cc + 0.5) / 4
          c.glow(gx, baseY - h * 0.45, w * 0.28, [255, 206, 132],
            { strength: 0.08 * lights * (0.4 + near * 0.6) })
        }
      }
      x += w + hashRange(`${seed}${layer}g${index}`, 2, 14)
      index++
    }
  }
}

// ---------------------------------------------------------------------------
// 人物
// ---------------------------------------------------------------------------

/**
 * 人物：两色赛璐璐 + 月牙阴影（移植自 huashu 的 ``cel``）。
 *
 * 比 v1 的手绘小像更「像动画」：先整块填阴影色，再朝光平移填基色，
 * 只剩背光侧一道月牙。这是吉卜力式的两色赛璐璐。
 *
 * ``view`` 决定朝向：``front`` / ``back`` / ``side``。
 */
/**
 * 人物：v3 起全部走 ``figure.js`` 的蜡笔小人。
 *
 * ## 为什么把这个函数改成一层包装
 *
 * 上一版这里是一个 260 行的独立实现（圆头 + 圆角矩形身体 + 豆豆眼 + 腮红），
 * 而 4 个特写镜头又各自画了一遍脸——**全片有 5 套人物**。
 * 结果就是用户说的「人物构造很诡异」：换个景别就换个人。
 *
 * 现在唯一的人物来源是 ``figure.js``：
 * - 比例：``PROPORTION`` 一张表，全片共用
 * - 骨架：``skeleton()`` 算关节，远景和特写只是 ``height`` 不同
 * - 五官：``face()`` 一处实现，只有眼睛和嘴
 *
 * 这个函数保留只是为了不改 71 个镜头的调用点，内部直接转发。
 * ``view`` 参数（front/back/side）在新版里由 ``facing`` + 姿势表达，
 * 保留它是为了向后兼容。
 */
export function person(c, x, groundY, height, opts = {}) {
  const {
    kind = 'girl', facing = 1, t = 0, phase = 0, pose = 'stand',
    seed = 'p', view = 'side',
    skin = [246, 214, 190], hair = [58, 44, 52],
    cloth = [196, 122, 108], cloth2 = [120, 138, 170],
    alpha = 1, look = 0, armLift = 0, wind = 1,
    expr = null,
  } = opts
  if (height < 8) return {}

  // 表情：没显式给就按姿势推一个（这是「表演是具体的」的最低保证）
  const autoExpr = expr || {
    look_up: 'look_up', run: 'happy', walk: 'neutral',
    hug: 'happy', hold: 'happy', reach: 'determined',
  }[pose] || 'neutral'

  // view: back 时不画五官（背影本来就没脸）
  const isBack = view === 'back'

  const result = drawFigure(c, x, groundY, height, {
    kind, t, alpha, seed, pose, facing, phase, look,
    cloth, cloth2, hair, skin,
    expr: isBack ? 'neutral' : autoExpr,
    lineColor: [46, 38, 44],
    lineWidth: Math.max(2.2, height * 0.019),
    boil: 8,
  })
  if (!result) return {}
  // 兼容旧返回结构：调用方用 .hand / .head / .height
  return {
    ...result,
    hand: result.hand,
    hands: result.hands,
    head: result.head,
    headR: result.headR,
    shoulder: result.sk.shoulder,
    hip: result.sk.hip,
    ground: result.sk.ground,
    height,
    width: result.sk.halfShoulder * 2,
  }
}

// ---------------------------------------------------------------------------
// 光效 / 天气
// ---------------------------------------------------------------------------

/** 光尘：慢慢上浮。 */
export function motes(c, t, opts = {}) {
  const {
    count = 26, color = [255, 246, 214], area = null,
    seed = 'mote', alpha = 0.5, drift = 20,
  } = opts
  const [x0, y0, x1, y1] = area || [0, c.h * 0.15, c.w, c.h * 0.95]
  const ctx = c.ctx
  ctx.save()
  ctx.fillStyle = rgb(color)
  for (let i = 0; i < count; i++) {
    const bx = hashRange(`${seed}${i}x`, x0, x1)
    const by = hashRange(`${seed}${i}y`, y0, y1)
    const speed = hashRange(`${seed}${i}v`, 5, 22)
    const sway = Math.sin(t * hashRange(`${seed}${i}s`, 0.4, 1.2)
      + hash01(`${seed}${i}p`) * 6.28) * drift
    const span = y1 - y0
    const y = y0 + (((by - y0 - t * speed) % span) + span) % span
    const r = hashRange(`${seed}${i}r`, 1, 2.6)
    const a = alpha * (0.4 + 0.6 * Math.sin(t * 0.8 + i))
    ctx.globalAlpha = clamp(a * 0.75)
    ctx.beginPath()
    ctx.arc(bx + sway, y, r, 0, Math.PI * 2)
    ctx.fill()
  }
  ctx.restore()
  for (let i = 0; i < count; i += 4) {
    const bx = hashRange(`${seed}${i}x`, x0, x1)
    const by = hashRange(`${seed}${i}y`, y0, y1)
    const speed = hashRange(`${seed}${i}v`, 5, 22)
    const span = y1 - y0
    const sway = Math.sin(t * hashRange(`${seed}${i}s`, 0.4, 1.2)
      + hash01(`${seed}${i}p`) * 6.28) * drift
    const y = y0 + (((by - y0 - t * speed) % span) + span) % span
    c.glow(bx + sway, y, 10, color, { strength: 0.12 })
  }
}

/** 雨：斜着落，位置由 t 闭式算。 */
export function rain(c, opts = {}) {
  const {
    t = 0, count = 110, slant = 0.26, color = [226, 236, 248],
    alpha = 0.45, seed = 'rain', speed = 560, width = 2,
  } = opts
  const ctx = c.ctx
  ctx.save()
  ctx.strokeStyle = rgb(color)
  ctx.lineCap = 'round'
  const span = c.h + 200
  for (let i = 0; i < count; i++) {
    const bx = hashRange(`${seed}${i}x`, -c.w * 0.1, c.w * 1.1)
    const len = hashRange(`${seed}${i}l`, 24, 76)
    const fall = hash01(`${seed}${i}s`) * span + t * speed * hashRange(`${seed}${i}v`, 0.85, 1.4)
    const y = (fall % span) - 100
    const x = bx + (y + 100) * slant
    ctx.globalAlpha = alpha * hashRange(`${seed}${i}a`, 0.5, 1)
    ctx.lineWidth = width
    ctx.beginPath()
    ctx.moveTo(x, y)
    ctx.lineTo(x - len * slant, y - len)
    ctx.stroke()
  }
  ctx.restore()
}

/** 玻璃雨：水珠往下滑 + 拖尾。 */
export function rainGlass(c, opts = {}) {
  const {
    t = 0, color = [214, 228, 240], alpha = 0.5, seed = 'glass', slant = 0.08,
    count = 26,
  } = opts
  const ctx = c.ctx
  ctx.save()
  ctx.strokeStyle = rgb(color)
  ctx.fillStyle = rgb(color)
  const span = c.h + 140
  for (let i = 0; i < count; i++) {
    const bx = hashRange(`${seed}${i}x`, 0, c.w)
    const speed = hashRange(`${seed}${i}v`, 20, 80)
    const y = ((hash01(`${seed}${i}o`) * span + t * speed) % span) - 70
    const r = hashRange(`${seed}${i}r`, 2, 6)
    ctx.globalAlpha = alpha * 0.45
    ctx.lineWidth = Math.max(1, r * 0.7)
    ctx.beginPath()
    ctx.moveTo(bx, y - r * 8)
    ctx.lineTo(bx + slant * 6, y)
    ctx.stroke()
    ctx.globalAlpha = alpha * 0.8
    ctx.beginPath()
    ctx.arc(bx, y, r, 0, Math.PI * 2)
    ctx.fill()
  }
  ctx.restore()
}

/** 光斑（树影/窗光）：会飘会闪。 */
export function komorebi(c, opts = {}) {
  const {
    t = 0, count = 34, color = [255, 236, 180], seed = 'komo',
    area = null, alpha = 0.4,
  } = opts
  const [x0, y0, x1, y1] = area || [0, 0, c.w, c.h]
  const ctx = c.ctx
  ctx.save()
  ctx.globalCompositeOperation = 'screen'
  for (let i = 0; i < count; i++) {
    const bx = hashRange(`${seed}${i}x`, x0, x1)
    const by = hashRange(`${seed}${i}y`, y0, y1)
    const r = hashRange(`${seed}${i}r`, 12, 46)
    const dx = Math.sin(t * 0.35 + i * 1.3) * 14
    const dy = Math.cos(t * 0.28 + i * 0.9) * 9
    const bright = 0.35 + 0.65 * Math.abs(Math.sin(t * 0.9 + i * 1.7))
    ctx.globalAlpha = alpha * bright
    const g = ctx.createRadialGradient(bx + dx, by + dy, 0, bx + dx, by + dy, r)
    g.addColorStop(0, rgb(color))
    g.addColorStop(1, rgb(color, 0))
    ctx.fillStyle = g
    ctx.beginPath()
    ctx.arc(bx + dx, by + dy, r, 0, Math.PI * 2)
    ctx.fill()
  }
  ctx.restore()
}

/** 星星：会闪。 */
export function stars(c, opts = {}) {
  const {
    t = 0, count = 120, area = null, color = [255, 246, 214],
    seed = 'star', alpha = 0.85, rise = 0,
  } = opts
  const [x0, y0, x1, y1] = area || [0, 0, c.w, c.h * 0.7]
  const ctx = c.ctx
  ctx.save()
  for (let i = 0; i < count; i++) {
    const sx = hashRange(`${seed}${i}x`, x0, x1)
    const sy = hashRange(`${seed}${i}y`, y0, y1) + rise * c.h
    if (sy < -10 || sy > c.h + 10) continue
    const size = hashRange(`${seed}${i}s`, 0.7, 2.4)
    const twinkle = 0.5 + 0.5 * Math.sin(t * (0.8 + hash01(`${seed}${i}w`) * 2.4)
      + hash01(`${seed}${i}p`) * 6.28)
    const a = alpha * twinkle * hashRange(`${seed}${i}a`, 0.3, 1)
    ctx.globalAlpha = clamp(a)
    ctx.fillStyle = rgb(color)
    ctx.beginPath()
    ctx.arc(sx, sy, size, 0, Math.PI * 2)
    ctx.fill()
  }
  ctx.restore()
  for (let i = 0; i < count; i += 8) {
    const sx = hashRange(`${seed}${i}x`, x0, x1)
    const sy = hashRange(`${seed}${i}y`, y0, y1) + rise * c.h
    c.glow(sx, sy, 12, color, { strength: 0.12 })
  }
}

/** 月亮。 */
export function moon(c, center, radius, opts = {}) {
  const { color = [250, 240, 208], strength = 1 } = opts
  c.glow(center[0], center[1], radius * 3.2, color, { strength: 0.5 * strength })
  c.blob(center[0], center[1], radius, color, {
    alpha: 0.92, blur: radius * 0.14, seed: 'moon', wobble: 0.04,
  })
  // 环形山
  for (let i = 0; i < 5; i++) {
    const a = hash01(`crater${i}`) * Math.PI * 2
    const d = hashRange(`craterd${i}`, 0.15, 0.6) * radius
    c.blob(center[0] + Math.cos(a) * d, center[1] + Math.sin(a) * d,
      radius * hashRange(`craterr${i}`, 0.08, 0.2), shade(color, 0.12), {
        alpha: 0.3, blur: radius * 0.08, seed: `cr${i}`, wobble: 0.1,
      })
  }
}

/** 太阳。 */
export function sun(c, center, radius, opts = {}) {
  const { color = [255, 226, 168], strength = 0.9 } = opts
  c.glow(center[0], center[1], radius * 3.0, color, { strength: strength * 0.65 })
  c.blob(center[0], center[1], radius, mix(color, CREAM, 0.5), {
    alpha: 0.6, blur: radius * 0.3, seed: 'sun', wobble: 0.03,
  })
}

/** 视差推近：把整幅放大到焦点（景别变化）。 */
export function pushIn(c, scale, focusX = 0.5, focusY = 0.6) {
  if (!(scale > 1.001)) return
  const snapshot = document.createElement('canvas')
  snapshot.width = c.w
  snapshot.height = c.h
  snapshot.getContext('2d').drawImage(c.canvas, 0, 0)
  const ctx = c.ctx
  ctx.save()
  ctx.setTransform(1, 0, 0, 1, 0, 0)
  ctx.clearRect(0, 0, c.w, c.h)
  const fx = c.w * focusX
  const fy = c.h * focusY
  ctx.translate(fx, fy)
  ctx.scale(scale, scale)
  ctx.translate(-fx, -fy)
  ctx.drawImage(snapshot, 0, 0)
  ctx.restore()
}
