/**
 * 笔触渲染器：把「平涂底稿」重画成一幅画。
 *
 * ## 这是本次改造的核心
 *
 * 用户要求「把之前的画面全盘去掉，采用 huashu-art-motion 的动画风格」。
 * huashu 的 36 种风格之所以一眼认得出，不是靠调色或者滤镜，
 * 而是靠**每一种风格都有自己的笔法**——梵高的流场长笔触、
 * 莫奈的冷暖色点、包豪斯的几何平涂。
 *
 * 前两版一直在扁平矢量上想办法（加水彩洗染、加赛璐珞阴影、加光效），
 * 本质上都是「给色块做后期」。画之所以不像画，是因为**没有笔触**。
 *
 * ## 管线（照 huashu 09_postimp 标杆）
 *
 * ```
 * 平涂底稿（场景函数正常画）        ← 这一层决定构图
 *   ↓
 * 笔触重画（流场方向 + 区域色板）    ← 这一层决定「这是谁的画」
 *   ↓
 * 道具/角色层（小笔触，source-atop） ← 小东西不能被大笔触打碎
 *   ↓
 * 会动的高光（灯晕、星光、热气）
 * ```
 *
 * ## 三个关键参数（都是 huashu 实测出来的）
 *
 * 1. **方向场比颜色重要**。梵高的感觉来自「笔触都在流动」——
 *    墙竖着流、地板指向消失点、星空绕漩涡转。
 *    只抖颜色出来的是一堆噪点，不是画。
 * 2. **区域色板**。同一个蓝的 20 种色相，不是 rgb 抖动。
 *    huashu 的 09 号配方里墙用了 8 个颜色、星空 6 个、地板 7 个。
 * 3. **分遍重画**。同一套参数跑全图会糊成地毯——
 *    墙、地、其余必须分三遍，各自不同的 cell/len/width。
 *
 * ## 性能（实测）
 *
 * 整幅取像素 + 逐笔 stroke 在 1280×720 上约 60–110ms。
 * 关键优化：**只在需要的地方取像素**，不要每帧 `getImageData` 整幅。
 * 我们用一个 1/2 尺寸的采样源来取色，笔触画在全尺寸上。
 */

import { rng } from './watercolor.js'
export { rng }
import { rgb, mix, clamp } from './paint.js'

/** 十六进制 → rgb 数组。 */
export function hex(h) {
  let s = String(h).replace('#', '')
  if (s.length === 3) s = s.split('').map((c) => c + c).join('')
  const n = parseInt(s, 16)
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255]
}

/**
 * 区域色板：给一组颜色，返回「按种子抽一个」的函数。
 *
 * ``mixBase`` 把底稿色混进来，保留明暗结构——
 * 全用色板色会失去光影，混 30–45% 底稿色最像真画。
 */
export function swatch(hexes, mixBase = 0.35) {
  const cs = hexes.map(hex)
  return (col, r) => {
    const k = cs[(r() * cs.length) | 0]
    return mix(k, col, 1 - mixBase)
  }
}

/** 颜色抖动：每个通道 ±amt。 */
function jitter(col, r, amt) {
  return [
    col[0] + (r() - 0.5) * amt,
    col[1] + (r() - 0.5) * amt,
    col[2] + (r() - 0.5) * amt,
  ]
}

/**
 * 取一幅画的像素采样器。
 *
 * 只取一次、缓存在离屏上，之后每次取色都是数组索引。
 * 每帧 `getImageData` 整幅在 1280×720 上要 15–25ms，
 * 而这个渲染器本身就要读整幅，所以取一次是对的。
 */
export function sampler(source, w, h, scale = 2) {
  // source 可以是 canvas 元素，也可以是 2d context —— 两种都接受。
  //
  // **scale 默认 2 是有性能考虑的**：`getImageData` 的耗时和像素数成正比。
  // 全尺寸 1280×720 取一次要 15–25ms，1/2 尺寸只要 4–6ms。
  // 而笔触取色本来就是「取一块区域的平均色」，1/2 尺寸完全够。
  const canvasEl = source.canvas || source
  const sw = Math.max(2, Math.floor(w / scale))
  const sh = Math.max(2, Math.floor(h / scale))
  const off = document.createElement('canvas')
  off.width = sw
  off.height = sh
  const g = off.getContext('2d', { willReadFrequently: true })
  // imageSmoothingQuality 'low'：缩小时高质量重采样要 30ms+，
  // 而我们要的就是模糊的平均色，low 就够。
  g.imageSmoothingEnabled = true
  g.imageSmoothingQuality = 'low'
  g.drawImage(canvasEl, 0, 0, sw, sh)
  const data = g.getImageData(0, 0, sw, sh).data
  return {
    sw, sh, scale,
    at(x, y) {
      const i = (clamp(y / scale | 0, 0, sh - 1) * sw
        + clamp(x / scale | 0, 0, sw - 1)) * 4
      return [data[i], data[i + 1], data[i + 2]]
    },
  }
}

/**
 * 用**已有的采样器**画一遍笔触（省掉重复取样）。
 *
 * ``strokes()`` 每次都自己取样；一帧要画三遍就有三次
 * `drawImage` 整幅 + 三次 `getImageData`，实测占总耗时的一半以上。
 * 这个版本接收外部算好的 `S` 和随机数发生器，三遍共用一个采样。
 */
export function strokesWithSampler(dst, S, r, opts = {}) {
  const {
    cell = 12, len = 22, width = 7, angle = null,
    outline = 0.35, outlineCol = [20, 25, 60], outlineMix = 0.55,
    jitterCol = 18, mask = null, palette = null, cap = 'round',
    t = 0,
  } = opts
  const W = dst.canvas.width
  const H = dst.canvas.height
  const buckets = new Map()
  const outlineBuckets = new Map()

  // **笔触要连续地动，不能换种子重洗**。
  //
  // huashu 的 08 号配方 v2 返修里记着这个坑：
  // 「整屏每 7–8 帧笔触重洗，帧差 18」——那就是闪，不是活。
  // 我第一版也踩了：`boil` 每秒换 8 次种子，24fps 下每 3 帧一次，
  // 实测帧差序列是 `4.5, 4.5, 13.1, 4.2, 4.0, 12.8, 3.6, 3.4, 12.5`
  // ——规律性尖峰，观众看到的是整屏在抖。
  //
  // 正确做法（huashu 原文）：**笔触位置固定，让方向场随时间连续变化**。
  // 所以这里不改种子，改成给每笔一个「随时间的轻微漂移 + 角度摆动」：
  // 位置不动、方向缓慢转，笔触像被风吹的草一样起伏，但不会闪。
  const driftAmp = cell * 0.18        // 位置漂移 ±18% 网格
  const swingAmp = 0.10               // 角度摆动 ±0.1 弧度

  for (let y = 0; y < H + cell; y += cell) {
    for (let x = 0; x < W + cell; x += cell) {
      const px = x + (r() - 0.5) * cell
      const py = y + (r() - 0.5) * cell
      if (mask && !mask(px, py)) continue
      let col = S.at(px, py)
      const pc = palette ? palette(col, r) : null
      if (pc) col = pc
      // 方向：方向场 + 随时间连续摆动（用位置做相位，全屏不同步）
      const wob = Math.sin(t * 1.9 + px * 0.021 + py * 0.013) * swingAmp
      const a = (angle ? angle(px, py) : 0) + wob
      const l = len * (0.7 + r() * 0.6)
      // 位置：随时间连续漂移（不是重新随机）
      const ox = Math.sin(t * 1.3 + px * 0.017) * driftAmp
      const oy = Math.cos(t * 1.1 + py * 0.019) * driftAmp
      const dx = Math.cos(a) * l / 2
      const dy = Math.sin(a) * l / 2
      const x0 = px - dx + ox
      const y0 = py - dy + oy
      const x1 = px + dx + ox
      const y1 = py + dy + oy

      if (outline > 0) {
        const oc = mix(col, outlineCol, outlineMix)
        const key = `${(oc[0] / 12) | 0}_${(oc[1] / 12) | 0}_${(oc[2] / 12) | 0}`
        let b = outlineBuckets.get(key)
        if (!b) {
          b = { path: new Path2D(), col: [oc[0], oc[1], oc[2]] }
          outlineBuckets.set(key, b)
        }
        b.path.moveTo(x0, y0)
        b.path.lineTo(x1, y1)
      }

      const fill = pc ? col : jitter(col, r, jitterCol)
      // **每笔独立的明暗偏移**：这是笔触能被看见的关键。
      //
      // 批处理会把同色笔触并成一个大 Path，如果颜色完全相同，
      // 那些笔就融成一整块色面，看起来还是一块平涂。
      // 给每笔 ±14% 的亮度偏移（并且量化到 16 级分桶），
      // 同一块区域里就有 5–8 档明暗，笔触的边缘自然显出来。
      const lift = 1 + (r() - 0.5) * 0.30
      const lit = [
        clamp(fill[0] * lift, 0, 255),
        clamp(fill[1] * lift, 0, 255),
        clamp(fill[2] * lift, 0, 255),
      ]
      const key = `${(lit[0] / 10) | 0}_${(lit[1] / 10) | 0}_${(lit[2] / 10) | 0}`
      let b = buckets.get(key)
      if (!b) {
        b = { path: new Path2D(), col: lit, n: 0 }
        buckets.set(key, b)
      }
      b.path.moveTo(x0, y0)
      b.path.lineTo(x1, y1)
      b.n++
    }
  }

  dst.save()
  dst.lineCap = cap
  if (outline > 0) {
    dst.lineWidth = width + 2.5
    for (const b of outlineBuckets.values()) {
      dst.strokeStyle = rgb(b.col, outline)
      dst.stroke(b.path)
    }
  }
  dst.lineWidth = width
  for (const b of buckets.values()) {
    dst.strokeStyle = rgb(b.col)
    dst.stroke(b.path)
  }
  dst.restore()
}

/**
 * 流场笔触：把 ``src`` 重画成一幅有笔法的画。
 *
 * @param dst      目标 2d context（直接画在这上面）
 * @param src      底稿 Canvas（画好的平涂）
 * @param opts     cell 网格间距 / len 笔长 / width 笔宽
 *                 angle(px,py,t) 方向场，返回弧度
 *                 palette(col, r) 区域色板
 *                 outline 深色描边强度（梵高等后印象派要 0.8）
 *                 boil 每秒换几次种子（手绘沸腾）
 *                 mask(px,py) 只画某块区域
 */
export function strokes(dst, src, opts = {}) {
  const {
    cell = 12, len = 22, width = 7, angle = null, seed = 1, t = 0,
    boil = 8, outline = 0.35, outlineCol = [20, 25, 60], outlineMix = 0.55,
    jitterCol = 18, mask = null, palette = null, cap = 'round',
    alphaMask = false, scale = 2,
  } = opts
  const W = dst.canvas.width
  const H = dst.canvas.height
  const S = sampler(src, W, H, scale)
  // 种子：整秒内固定，boil 次/秒换种子 → 线条在「沸腾」
  const st = boil > 0 ? Math.floor(t * boil) : 0
  const r = rng((seed * 7919 + st * 131 + 17) >>> 0)

  // ---- 性能：按「颜色 + 线宽」分批画，而不是逐笔 stroke ----
  //
  // 逐笔 stroke 在 1280×720 / cell 12 上是 6000+ 次 draw call，
  // 实测 597ms/帧（全片要渲 70 分钟）。
  //
  // 批处理：把所有笔触按「量化后的颜色」分组，每组一条 Path，
  // 一次 stroke。颜色量化到 12 级（每个通道），127 笔并成一笔，
  // 视觉上看不出差别，draw call 从 6000 降到 300 左右。
  //
  // 但**描边（outline）不能批**：它每笔颜色都不同（是底色和深蓝的混合）。
  // 所以描边单独走，且量化更粗（8 级）——描边是「暗线」，
  // 颜色深浅差一点看不出来。
  const buckets = new Map()
  const outlineBuckets = new Map()

  for (let y = 0; y < H + cell; y += cell) {
    for (let x = 0; x < W + cell; x += cell) {
      const px = x + (r() - 0.5) * cell
      const py = y + (r() - 0.5) * cell
      if (mask && !mask(px, py)) continue
      let col = S.at(px, py)
      const pc = palette ? palette(col, r) : null
      if (pc) col = pc
      const a = angle ? angle(px, py, t) : 0
      const l = len * (0.7 + r() * 0.6)
      const dx = Math.cos(a) * l / 2
      const dy = Math.sin(a) * l / 2
      const x0 = px - dx
      const y0 = py - dy
      const x1 = px + dx
      const y1 = py + dy

      if (outline > 0) {
        const oc = mix(col, outlineCol, outlineMix)
        const key = `${(oc[0] / 10) | 0}_${(oc[1] / 10) | 0}_${(oc[2] / 10) | 0}`
        let b = outlineBuckets.get(key)
        if (!b) {
          b = { path: new Path2D(), col: [oc[0], oc[1], oc[2]] }
          outlineBuckets.set(key, b)
        }
        b.path.moveTo(x0, y0)
        b.path.lineTo(x1, y1)
      }

      const fill = pc ? col : jitter(col, r, jitterCol)
      const key = `${(fill[0] / 12) | 0}_${(fill[1] / 12) | 0}_${(fill[2] / 12) | 0}`
      let b = buckets.get(key)
      if (!b) {
        b = { path: new Path2D(), col: [fill[0], fill[1], fill[2]] }
        buckets.set(key, b)
      }
      b.path.moveTo(x0, y0)
      b.path.lineTo(x1, y1)
    }
  }

  dst.save()
  dst.lineCap = cap
  if (outline > 0) {
    dst.lineWidth = width + 2.5
    for (const b of outlineBuckets.values()) {
      dst.strokeStyle = rgb(b.col, outline)
      dst.stroke(b.path)
    }
  }
  dst.lineWidth = width
  for (const b of buckets.values()) {
    dst.strokeStyle = rgb(b.col)
    dst.stroke(b.path)
  }
  dst.restore()
}

/**
 * 色点：印象派的短笔触。
 *
 * 和点彩（修拉）的区别：这个是**椭圆短点、大小不一、冷暖偏移**，
 * 不是等大纯色点。huashu 的 08 号配方用这个。
 */
export function dabs(dst, src, opts = {}) {
  const {
    cell = 10, size = 9, seed = 2, t = 0, boil = 8,
    angle = -0.6, shift = 22, scale = 2, mask = null, palette = null,
  } = opts
  const W = dst.canvas.width
  const H = dst.canvas.height
  const S = sampler(src, W, H, scale)
  const st = boil > 0 ? Math.floor(t * boil) : 0
  const r = rng((seed * 7919 + st * 131 + 23) >>> 0)

  dst.save()
  for (let y = 0; y < H + cell; y += cell) {
    for (let x = 0; x < W + cell; x += cell) {
      const px = x + (r() - 0.5) * cell * 1.2
      const py = y + (r() - 0.5) * cell * 1.2
      if (mask && !mask(px, py)) continue
      let col = S.at(px, py)
      const pc = palette ? palette(col, r) : null
      if (pc) col = pc
      // 冷暖偏移：一半偏暖、一半偏冷
      const warm = r() < 0.5
        ? [shift, shift * 0.5, -shift]
        : [-shift * 0.6, 0, shift]
      dst.fillStyle = rgb([
        col[0] + warm[0], col[1] + warm[1], col[2] + warm[2],
      ])
      dst.beginPath()
      dst.ellipse(px, py, size * (0.8 + r() * 0.6), size * 0.45,
        angle + (r() - 0.5) * 0.5, 0, Math.PI * 2)
      dst.fill()
    }
  }
  dst.restore()
}

/**
 * 小笔触重画某个区域（用在角色、道具上）。
 *
 * ``source-atop`` 让笔触只出现在已有像素上——角色不会被刷到背景外，
 * 也不会被大笔触打碎。huashu 的角色层就是这么做。
 */
export function refinish(dst, opts = {}) {
  const { cell = 7, len = 13, width = 4, angle = -0.9, seed = 5, t = 0,
    boil = 8, palette = null, scale = 2 } = opts
  const W = dst.canvas.width
  const H = dst.canvas.height
  const S = sampler(dst, W, H, scale)
  const st = boil > 0 ? Math.floor(t * boil) : 0
  const r = rng((seed * 7919 + st * 131 + 29) >>> 0)

  dst.save()
  dst.globalCompositeOperation = 'source-atop'
  dst.lineCap = 'round'
  for (let y = 0; y < H + cell; y += cell) {
    for (let x = 0; x < W + cell; x += cell) {
      const px = x + (r() - 0.5) * cell
      const py = y + (r() - 0.5) * cell
      let col = S.at(px, py)
      const pc = palette ? palette(col, r) : null
      if (pc) col = pc
      const a = angle + (r() - 0.5) * 0.4
      const l = len * (0.7 + r() * 0.6)
      const dx = Math.cos(a) * l / 2
      const dy = Math.sin(a) * l / 2
      dst.strokeStyle = rgb(jitter(col, r, 14), 0.55)
      dst.lineWidth = width
      dst.beginPath()
      dst.moveTo(px - dx, py - dy)
      dst.lineTo(px + dx, py + dy)
      dst.stroke()
    }
  }
  dst.restore()
}

// ---------------------------------------------------------------------------
// 三种风格的方向场与色板（huashu 配方里的实测值）
// ---------------------------------------------------------------------------

/**
 * 梵高（09_postimp）：流场长笔触。
 *
 * 方向场按 **区域** 写——墙竖向、地板指向消失点、天空绕漩涡转。
 * 这是「梵高」和「一堆彩色噪点」的唯一区别。
 */
export const VAN_GOGH = {
  // 墙 / 天空 / 地面各自的方向场
  angleWall: (px, py, t) => -Math.PI / 2 + Math.sin(px * 0.015 + t * 0.4) * 0.22,
  angleGround: (px, py, t, vx = 0.5, vy = 0.46) => {
    // 指向消失点
    const W = 1
    return Math.atan2(py - vy * 720, px - vx * 1280) + Math.PI
  },
  angleSky: (px, py, t) => {
    // 绕两个漩涡转
    const cx = 640 + Math.sin(t * 0.3) * 20
    const cy = 240
    const a = Math.atan2(py - cy, px - cx)
    return a - Math.PI / 2 + t * 0.3
  },
  // 区域色板（huashu 09 号的实测色值）
  palWall: ['#7f9be6', '#5f7fd8', '#a7bbf2', '#6c6fd2',
    '#8ad0e6', '#c3cbf6', '#4f6cc8', '#9a8fe0'],
  palSky: ['#22339a', '#2f4fb8', '#5c86dc', '#8fb6ee',
    '#1b2a78', '#3c6bd0'],
  palGround: ['#c0573c', '#a8453a', '#d7774a', '#8e3b30',
    '#5f8f6a', '#c96a52', '#e08a5c'],
  // 天空：更密、更短、更强扰动（漩涡）
  passSky: { cell: 13, len: 40, width: 9, outline: 0.5 },
  // 笔触参数：三遍，各自不同
  // 性能：cell 从 14 放大到 22，笔触数从 6600 降到 2700，视觉上更「大笔」
  passWall: { cell: 17, len: 68, width: 12, outline: 0.75 },
    passOther: { cell: 12, len: 26, width: 9, outline: 0.8 },
    passGround: { cell: 15, len: 48, width: 13, outline: 0.72 },
}

/**
 * 莫奈（08_impressionism）：冷暖色点。
 *
 * 两遍笔触：主画面粗、窗景细。色点带冷暖偏移。
 */
export const MONET = {
  angleWall: (px, py, t) => -0.55 + Math.sin(px * 0.01 + t * 0.3) * 0.55,
  angleGround: (px, py) => -0.08,
  angleCurtain: (px, py) => Math.PI / 2,
  // 粉紫墙：9 色
  palWall: ['#d8bede', '#e8c8d4', '#f0c8cc', '#f2c4d4', '#e0d4e8',
    '#f6dce4', '#d4c0dc', '#eed0d8', '#e4ccd8'],
  // 阳光墙：奶黄
  palSun: ['#fdf0c8', '#fbe8b4', '#fef6e0', '#f8e4a8', '#fff2cc',
    '#f6e0b0', '#fcecc4'],
  // 地面：玫瑰橙紫
  palGround: ['#c8907c', '#d8a890', '#b88070', '#e0b8a0', '#c8a090',
    '#d4b0a8', '#bc9484'],
    passMain: { cell: 16, len: 24, width: 10, outline: 0, jitterCol: 26 },
  passFine: { cell: 6, len: 11, width: 4.5, outline: 0, jitterCol: 18 },
}

/**
 * 包豪斯（12_bauhaus）：几何平涂，不描曲线。
 *
 * 这个风格**不用笔触**——它的「画法」就是几何体。
 * 所以给的是色板和形状规则，不是方向场。
 */
export const BAUHAUS = {
  paper: '#ebe3cf',
  ink: '#161514',
  red: '#d3262b',
  blue: '#2a58b4',
  yellow: '#efc12f',
  lightBlue: '#b9cee0',
  grey: '#c6c3bb',
  cream: '#f2ecdf',
  orange: '#ee8a2a',
  deepOrange: '#c25a14',
}
