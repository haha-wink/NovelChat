/**
 * 水彩洗染渲染器（移植自 huashu-art-motion 的 brush.js，MIT）。
 *
 * 这是让画面「像画」而不是「像色块」的核心：
 *
 * 1. **中点位移变形**（``deform``）：每条边中点沿法向推一个近似高斯量，
 *    幅度和边长成正比。变形 3 轮，形状就有了手绘的不规则边缘。
 * 2. **多层低 α multiply 叠色**（``watercolor``）：同一形状再变形 2 轮，
 *    每层用 ``multiply`` 以 0.13 左右的 α 填一遍。透明颜料叠色 = 水彩的
 *    「越叠越深」，不是「越叠越实」。
 * 3. **水痕边**：每层沿边描一道同色细线，颜料在边缘沉积的效果。
 *
 * 和旧版 ``paint.js`` 的 wash 的区别：
 * - 旧版是「一次柔边填充 + 一圈深边」，看着像色块；
 * - 新版是「多层透明叠色」，边缘会自然出现深浅不均的水痕，像真水彩。
 *
 * 坑（都是上游踩过的，直接抄过来）：
 * - 暗部用大幅变形多边形（amp 60），**别用矩形拼**——矩形接缝处会出硬边；
 * - 色晕 α 别超 0.05×3 层，否则画面像发霉的旧羊皮纸；
 * - 不透明的白（窗框、云、桌布）用 ``blend:'source-over'``、α 0.9–0.95。
 */

/** 可复现的伪随机（和上游 rng 同构）。 */
export function rng(seed) {
  let s = (seed >>> 0) || 1
  return () => {
    s ^= s << 13; s >>>= 0
    s ^= s >> 17
    s ^= s << 5; s >>>= 0
    return s / 4294967296
  }
}

/** 中点位移：每轮在每条边中点沿法向推一个近似高斯量。 */
export function deform(pts, depth, amp, rand) {
  let out = pts
  for (let d = 0; d < depth; d++) {
    const next = []
    for (let i = 0; i < out.length; i++) {
      const a = out[i]
      const b = out[(i + 1) % out.length]
      const len = Math.hypot(b[0] - a[0], b[1] - a[1])
      // 3 个均匀数相加近似高斯
      const g = (rand() + rand() + rand() - 1.5) * amp * Math.min(1, len / 80)
      const nx = -(b[1] - a[1]) / (len || 1)
      const ny = (b[0] - a[0]) / (len || 1)
      next.push(a, [(a[0] + b[0]) / 2 + nx * g, (a[1] + b[1]) / 2 + ny * g])
    }
    out = next
    amp *= 0.6
  }
  return out
}

function fillPath(g, pts) {
  g.beginPath()
  pts.forEach((q, i) => (i ? g.lineTo(q[0], q[1]) : g.moveTo(q[0], q[1])))
  g.closePath()
}

/**
 * 一次水彩洗染。
 *
 * @param g      canvas 2d context
 * @param pts    多边形顶点 [[x,y], ...]
 * @param color  颜色（'#rrggbb' 或 rgb 数组）
 * @param opts   layers 层数 / alpha 每层透明度 / amp 变形幅度 / seed 种子
 *               edge 水痕边强度 / blend 混合模式 / fill 渐变（可选）
 */
export function watercolor(g, pts, color, opts = {}) {
  const {
    layers = 7, alpha = 0.13, amp = 10, seed = 1,
    edge = 0.1, blend = 'multiply', fill = null,
  } = opts
  const rand = rng(seed * 7919 + 13)
  const base = deform(pts, 3, amp, rand)
  const paint = typeof color === 'string' ? color : `rgb(${color.map(Math.round).join(',')})`

  g.save()
  g.globalCompositeOperation = blend
  g.lineJoin = 'round'
  for (let k = 0; k < layers; k++) {
    const q = deform(base, 2, amp * 0.55, rand)
    fillPath(g, q)
    g.globalAlpha = alpha
    g.fillStyle = fill || paint
    g.fill()
    if (edge) {
      g.globalAlpha = edge
      g.strokeStyle = paint
      g.lineWidth = 1.6
      g.stroke()
    }
  }
  g.restore()
}

/** 矩形顶点。 */
export function rectPts(x, y, w, h) {
  return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]
}

/** 椭圆顶点（水彩的圆要变形才像手画的）。 */
export function ellipsePts(cx, cy, rx, ry, n = 18) {
  return Array.from({ length: n }, (_, i) => {
    const a = (i / n) * Math.PI * 2
    return [cx + Math.cos(a) * rx, cy + Math.sin(a) * ry]
  })
}

// ---------------------------------------------------------------------------
// 常用配比（上游实测值，直接用）
// ---------------------------------------------------------------------------

/** 大面积背景（墙、天空、地面）。 */
export const WASH_WALL = { layers: 5, alpha: 0.4, amp: 12, edge: 0 }

/** 色晕（让大片底色不均匀，避免「一块死色」）。 */
export const WASH_BLOOM = { layers: 3, alpha: 0.045, amp: 40, edge: 0.04 }

/** 暗部（用大幅变形，别用矩形）。 */
export const WASH_SHADOW = { layers: 4, alpha: 0.06, amp: 60, edge: 0.03 }

/** 不透明的白（窗框、云、桌布）。 */
export const WASH_OPAQUE = { layers: 3, alpha: 0.92, amp: 2, edge: 0.2, blend: 'source-over' }
