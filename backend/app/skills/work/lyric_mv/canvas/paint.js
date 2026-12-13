/**
 * 画法底层（Canvas 版）：水彩晕染、会抖的墨线、纸纹、光。
 *
 * 和 lib/paint.py 是同一套规则，但跑在浏览器 Canvas 里——所以能用
 * 无头 Chrome 逐帧渲，速度是 PIL 的几十倍。
 *
 * ## 为什么不用 ctx.filter = 'blur()'
 *
 * 这是这份代码里最重要的一条：`ctx.filter='blur(10px)'` 在 headless Chrome 上
 * **一次约 9ms**，一帧二十笔就是 180ms（实测 328ms/帧）。改成「离屏小画布画好、
 * 放大贴回来」之后是 **0.1ms/笔**，快 90 倍。
 *
 * 柔边 = 在 1/8 尺寸的小画布上画硬边形状，再 drawImage 放大 + 双线性插值。
 * 观感几乎一样（水彩本来就是柔边），但代价差了三个数量级。
 *
 * ## 三条硬规则（同 PIL 版）
 *
 * 1. 每一帧必须是 t 的**纯函数**：没有跨帧状态，一切从 t 用闭式公式算；
 * 2. 每个独立元素前先 ``seed(key)``（用键哈希，不用 Math.random）；
 * 3. 不用纯黑纯白，用 ``INK`` / ``CREAM``。
 */

// ---------------------------------------------------------------- 随机

/** 稳定的 0..1 伪随机：同样的键永远同样的值（FNV-1a 哈希）。 */
export function hash01(key) {
  const s = String(key)
  let h = 2166136261
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i)
    h = Math.imul(h, 16777619)
  }
  return ((h >>> 0) % 1000003) / 1000003
}

export function hashRange(key, lo, hi) {
  return lo + (hi - lo) * hash01(key)
}

/** 会沸腾的抖动：每 1/BOIL 秒换一次值。 */
export const BOIL = 12

export function jit(key, t, amount = 1) {
  const step = Math.floor(t * BOIL)
  return (hash01(`${key}:${step}`) - 0.5) * 2 * amount
}

// ---------------------------------------------------------------- 缓动

export const clamp = (v, lo = 0, hi = 1) => (v < lo ? lo : v > hi ? hi : v)

export const smooth = (v) => {
  v = clamp(v)
  return v * v * (3 - 2 * v)
}

export const easeOut = (v) => 1 - (1 - clamp(v)) ** 3
export const easeInOut = smooth

/** t 在 [start, end] 上的进度（0..1，两端夹住）。 */
export function ramp(t, start, end) {
  if (end <= start) return t >= end ? 1 : 0
  return clamp((t - start) / (end - start))
}

/** 淡入淡出窗口。 */
export function windowFade(t, start, end, fade = 0.4) {
  if (t < start || t > end) return 0
  const rise = fade > 0 ? ramp(t, start, start + fade) : 1
  const fall = fade > 0 ? 1 - ramp(t, end - fade, end) : 1
  return Math.min(rise, fall)
}

// ---------------------------------------------------------------- 颜色

export const PAPER = [243, 236, 222]
export const CREAM = [250, 245, 232]
export const INK = [43, 34, 51]
export const INK_SOFT = [86, 74, 96]

export function rgb(c, alpha = 1) {
  return `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${clamp(alpha).toFixed(3)})`
}

export function mix(a, b, k) {
  k = clamp(k)
  return [
    Math.round(a[0] + (b[0] - a[0]) * k),
    Math.round(a[1] + (b[1] - a[1]) * k),
    Math.round(a[2] + (b[2] - a[2]) * k),
  ]
}

/** 变暗（k>0）/变亮（k<0）。 */
export function shade(c, k) {
  return k >= 0 ? mix(c, [12, 10, 18], k) : mix(c, [255, 250, 240], -k)
}

export function warm(c, k = 0.12) {
  return mix(c, [255, 216, 150], k)
}

// ---------------------------------------------------------------- 离屏柔边

/**
 * 离屏画布池：柔边笔触全靠它。
 *
 * 每笔都在 1/SCALE 尺寸的小画布上画硬边形状，再放大贴回主画布。
 * 放大时的双线性插值就是「柔边」，代价只有 ctx.filter 的百分之一。
 */
const SCALE = Number(globalThis.__SCALE || 8)

export class Offscreen {
  constructor() {
    this.canvas = document.createElement('canvas')
    this.ctx = this.canvas.getContext('2d')
    this.w = 0
    this.h = 0
  }

  /** 按目标区域的 1/SCALE 尺寸准备画布，返回 ctx。 */
  prepare(x, y, w, h, pad = 0) {
    const ow = Math.max(2, Math.ceil((w + pad * 2) / SCALE))
    const oh = Math.max(2, Math.ceil((h + pad * 2) / SCALE))
    if (this.canvas.width !== ow || this.canvas.height !== oh) {
      this.canvas.width = ow
      this.canvas.height = oh
    }
    this.ctx.setTransform(1, 0, 0, 1, 0, 0)
    this.ctx.clearRect(0, 0, ow, oh)
    this.w = ow
    this.h = oh
    return this.ctx
  }

  /** 贴回主画布：dest 是目标矩形（左上 + 宽高）。 */
  blit(c, destX, destY, destW, destH, alpha = 1) {
    if (alpha <= 0.003) return
    const prev = c.globalAlpha
    c.globalAlpha = prev * clamp(alpha)
    c.imageSmoothingEnabled = true
    // **必须是 'low'**：'high' 在 headless Chrome 上做双线性插值要 312ms/帧，
    // 'low' 只要 79ms（实测），而水彩柔边根本看不出区别。
    c.imageSmoothingQuality = 'low'
    c.drawImage(this.canvas, destX, destY, destW, destH)
    c.globalAlpha = prev
  }
}

// ---------------------------------------------------------------- 纸

const paperCache = new Map()

/** 水彩纸：底色 + 纤维颗粒 + 低频污渍。同尺寸/种子只生成一次。 */
export function makePaper(w, h, base = PAPER, seed = 'paper') {
  const key = `${w}x${h}:${seed}`
  const cached = paperCache.get(key)
  if (cached) return cached

  const canvas = document.createElement('canvas')
  canvas.width = w
  canvas.height = h
  const c = canvas.getContext('2d')
  c.fillStyle = rgb(base)
  c.fillRect(0, 0, w, h)

  // 低频污渍：小画布 + 放大
  const small = document.createElement('canvas')
  small.width = Math.max(2, Math.ceil(w / 32))
  small.height = Math.max(2, Math.ceil(h / 32))
  const sc = small.getContext('2d')
  const img = sc.createImageData(small.width, small.height)
  for (let i = 0; i < img.data.length; i += 4) {
    const n = (hash01(`${seed}stain${i}`) - 0.5) * 12
    img.data[i] = 128 + n
    img.data[i + 1] = 128 + n
    img.data[i + 2] = 128 + n
    img.data[i + 3] = 255
  }
  sc.putImageData(img, 0, 0)
  c.save()
  c.globalAlpha = 0.055
  c.globalCompositeOperation = 'overlay'
  c.imageSmoothingEnabled = true
  c.drawImage(small, 0, 0, w, h)
  c.restore()

  // 高频纤维：1px 噪点图放大不可行，直接铺一层细密的小点
  c.save()
  c.globalAlpha = 0.035
  for (let i = 0; i < 5200; i++) {
    const x = hash01(`${seed}fx${i}`) * w
    const y = hash01(`${seed}fy${i}`) * h
    c.fillStyle = hash01(`${seed}fc${i}`) > 0.5 ? '#fff8ec' : '#6a5a4a'
    c.fillRect(x, y, 1.4, 1.4)
  }
  c.restore()

  paperCache.set(key, canvas)
  return canvas
}

// ---------------------------------------------------------------- 画布

export class Canvas {
  constructor(w = 1280, h = 720, opts = {}) {
    this.w = w
    this.h = h
    this.base = opts.baseImage || makePaper(w, h, opts.paper || PAPER, opts.seed || 'paper')
    this.canvas = document.createElement('canvas')
    this.canvas.width = w
    this.canvas.height = h
    this.ctx = this.canvas.getContext('2d')
    this.off = new Offscreen()
    this.off2 = new Offscreen()
    this._reset()
  }

  _reset() {
    const c = this.ctx
    c.setTransform(1, 0, 0, 1, 0, 0)
    c.globalAlpha = 1
    c.globalCompositeOperation = 'source-over'
    c.clearRect(0, 0, this.w, this.h)
    c.drawImage(this.base, 0, 0)
  }

  // -- 上色 -------------------------------------------------

  /**
   * 水彩平涂：一块柔边色块 + 一圈更深的「水痕边」。
   *
   * 形状用 path 回调，这样能画任意多边形/椭圆/弧。
   * **bbox 必须给**：不给就退回整幅画布，那样一次 wash 就是 1280×720 的
   * 离屏 + 贴图，一帧二十笔直接把速度打死。
   */
  wash(pathFn, color, opts = {}) {
    const {
      alpha = 0.55, blur = 6, edge = 0.35, wobble = 3,
      seed = 'wash', bbox = null,
    } = opts
    const box = bbox || this._bbox(pathFn)
    if (!box) return
    const { x, y, w, h } = box
    const pad = blur * 2 + wobble * 2 + 4

    // 主体
    const oc = this.off.prepare(x, y, w, h, pad)
    const s = 1 / SCALE
    // **两个都要减**：先 translate 到离屏坐标系，再 scale 到 1/SCALE。
    // 之前写成 `translate(-(x-pad)*s, ...)` 又 `scale(s,s)`，偏移被缩了两次，
    // 结果每一笔都画到离屏画布左上角外面——贴回来就是一大块纯色（实测
    // alpha=0.62 的草地色被贴成了不透明深块，整片下半屏发黑）。
    oc.save()
    oc.scale(s, s)
    oc.translate(-(x - pad), -(y - pad))
    oc.globalAlpha = 1
    oc.fillStyle = rgb(color, 1)
    pathFn(oc, wobble, `${seed}body`)
    oc.fill()
    oc.restore()
    this.off.blit(this.ctx, x - pad, y - pad, w + pad * 2, h + pad * 2, alpha)

    // 水痕边
    if (edge > 0) {
      const oc2 = this.off2.prepare(x, y, w, h, pad)
      oc2.save()
      oc2.scale(s, s)
      oc2.translate(-(x - pad), -(y - pad))
      oc2.strokeStyle = rgb(shade(color, 0.18), 1)
      // 水痕边要细：以前按 blur 放大，poly 的 wobble 会把边加粗成一条黑带
      oc2.lineWidth = Math.max(1.2, Math.min(blur * 0.35, 3.5))
      oc2.lineJoin = 'round'
      pathFn(oc2, wobble * 0.6, `${seed}rim`)
      oc2.stroke()
      oc2.restore()
      this.off2.blit(this.ctx, x - pad, y - pad, w + pad * 2, h + pad * 2, edge)
    }
  }

  /** 多边形平涂（最常用）。 */
  poly(points, color, opts = {}) {
    const pts = points
    // 注意顺序：bbox 必须**最后**写进展开对象。
    // 写成 `{ bbox: bboxOf(pts), ...opts }` 时，调用方只要传了 `bbox: undefined`
    // （或任何键），就会把算好的 bbox 覆盖成 undefined，wash 于是退回整幅画布，
    // 贴回来变成一块不透明色块——草地/地面整片发黑就是这个。
    this.wash((c, wobble, seed) => {
      c.beginPath()
      for (let i = 0; i < pts.length; i++) {
        const [px, py] = pts[i]
        const dx = (hash01(`${seed}${i}a`) - 0.5) * 2 * wobble
        const dy = (hash01(`${seed}${i}b`) - 0.5) * 2 * wobble
        if (i === 0) c.moveTo(px + dx, py + dy)
        else c.lineTo(px + dx, py + dy)
      }
      c.closePath()
    }, color, { ...opts, bbox: opts.bbox || bboxOf(pts) })
  }

  /** 圆形色团（云、树冠、月亮、脑袋、星星）。 */
  blob(cx, cy, radius, color, opts = {}) {
    if (radius < 0.6) return
    const {
      alpha = 0.6, blur = 5, squash = 1, seed = 'blob', wobble = 0.14,
      edge = null,
    } = opts
    const rx = radius * 1.15
    const ry = radius * 1.15 * squash
    this.wash((c, wob, s) => {
      c.beginPath()
      const n = 14
      for (let i = 0; i < n; i++) {
        const a = (i / n) * Math.PI * 2
        const r = radius * (1 + (hash01(`${s}${i}`) - 0.5) * 2 * wobble)
        const px = cx + Math.cos(a) * r
        const py = cy + Math.sin(a) * r * squash
        if (i === 0) c.moveTo(px, py)
        else c.lineTo(px, py)
      }
      c.closePath()
    }, {
      alpha, blur, wobble: 0, seed,
      edge: edge === null ? Math.min(0.5, alpha * 0.6) : edge,
      bbox: { x: cx - rx, y: cy - ry, w: rx * 2, h: ry * 2 },
    })
  }

  /** 墨线：会沸腾的手绘线，起笔重收笔轻。 */
  ink(points, color = INK, opts = {}) {
    const {
      width = 3, alpha = 0.85, boil = 0.9, t = 0, seed = 'ink',
      closed = false, taper = true,
    } = opts
    let pts = points
    if (pts.length < 2) return
    if (closed) pts = [...pts, pts[0]]

    const box = bboxOf(pts)
    const pad = width * 2 + boil * 2 + 6
    const c = this.ctx
    c.save()
    c.globalAlpha = alpha
    c.strokeStyle = rgb(color, 1)
    c.lineCap = 'round'
    c.lineJoin = 'round'
    const total = pts.length - 1
    for (let i = 0; i < total; i++) {
      const [x0, y0] = pts[i]
      const [x1, y1] = pts[i + 1]
      const dx0 = jit(`${seed}${i}x`, t, boil)
      const dy0 = jit(`${seed}${i}y`, t, boil)
      const dx1 = jit(`${seed}${i + 1}x`, t, boil)
      const dy1 = jit(`${seed}${i + 1}y`, t, boil)
      const k = i / Math.max(1, total)
      c.lineWidth = taper ? Math.max(1, width * (0.55 + 0.65 * Math.sin(Math.PI * k))) : width
      c.beginPath()
      c.moveTo(x0 + dx0, y0 + dy0)
      c.lineTo(x1 + dx1, y1 + dy1)
      c.stroke()
    }
    c.restore()
  }

  /**
   * 加色的光。
   *
   * 用 radial-gradient + `lighter` 混合：这才是真正的「加光」，
   * 而且只要 1.1ms（PIL 版要开一块整幅 RGBA 做加法）。
   */
  glow(cx, cy, radius, color, opts = {}) {
    const { strength = 0.8, squash = 1 } = opts
    if (strength <= 0.01 || radius < 2) return
    const c = this.ctx
    c.save()
    c.globalCompositeOperation = 'lighter'
    c.translate(cx, cy)
    c.scale(1, squash)
    const g = c.createRadialGradient(0, 0, 0, 0, 0, radius)
    g.addColorStop(0, rgb(color, clamp(strength) * 0.9))
    g.addColorStop(0.45, rgb(color, clamp(strength) * 0.35))
    g.addColorStop(1, rgb(color, 0))
    c.fillStyle = g
    c.beginPath()
    c.arc(0, 0, radius, 0, Math.PI * 2)
    c.fill()
    c.restore()
  }

  /** 大片压暗/压亮。 */
  shadeArea(points, color, opts = {}) {
    const { alpha = 0.35, blur = 22 } = opts
    const box = bboxOf(points)
    const pad = blur * 2
    const oc = this.off.prepare(box.x, box.y, box.w, box.h, pad)
    const s = 1 / SCALE
    oc.save()
    oc.scale(s, s)
    oc.translate(-(box.x - pad), -(box.y - pad))
    oc.fillStyle = rgb(color, 1)
    oc.beginPath()
    points.forEach(([px, py], i) => (i ? oc.lineTo(px, py) : oc.moveTo(px, py)))
    oc.closePath()
    oc.fill()
    oc.restore()
    this.off.blit(this.ctx, box.x - pad, box.y - pad, box.w + pad * 2, box.h + pad * 2, alpha)
  }

  /** 雨丝：位置由 t 闭式算，不靠逐帧累加。 */
  rain(opts = {}) {
    const {
      t = 0, count = 90, slant = 0.28, color = [226, 236, 248],
      alpha = 0.5, seed = 'rain', speed = 520,
      area = [0, -40, this.w, this.h + 60], width = 2,
    } = opts
    const [x0, y0, x1, y1] = area
    const span = y1 - y0 + 160
    const c = this.ctx
    c.save()
    c.strokeStyle = rgb(color, 1)
    c.lineCap = 'round'
    for (let i = 0; i < count; i++) {
      const bx = hashRange(`${seed}${i}x`, x0, x1)
      const len = hashRange(`${seed}${i}l`, 26, 78)
      const fall = hash01(`${seed}${i}s`) * span + t * speed * hashRange(`${seed}${i}v`, 0.8, 1.5)
      const y = y0 + (fall % span) - 40
      const x = bx + (y - y0) * slant
      c.globalAlpha = alpha * hashRange(`${seed}${i}a`, 0.5, 1)
      c.lineWidth = width
      c.beginPath()
      c.moveTo(x, y)
      c.lineTo(x - len * slant, y - len)
      c.stroke()
    }
    c.restore()
  }

  /** 写字（字幕也走这里）。 */
  text(x, y, content, opts = {}) {
    const {
      size = 40, color = INK, alpha = 1, anchor = 'center',
      bold = true, halo = 0, haloColor = CREAM, family = null,
    } = opts
    if (!content || alpha <= 0.01) return
    const c = this.ctx
    c.save()
    c.globalAlpha = alpha
    c.font = `${bold ? '700' : '400'} ${size}px ${family || FONT_STACK}`
    c.textAlign = anchor === 'center' ? 'center' : anchor === 'right' ? 'right' : 'left'
    c.textBaseline = 'middle'
    if (halo > 0) {
      c.lineWidth = halo * 2
      c.strokeStyle = rgb(haloColor, alpha * 0.9)
      c.lineJoin = 'round'
      c.strokeText(content, x, y)
    }
    c.fillStyle = rgb(color, 1)
    c.fillText(content, x, y)
    c.restore()
  }

  measure(content, size, bold = true) {
    const c = this.ctx
    c.save()
    c.font = `${bold ? '700' : '400'} ${size}px ${FONT_STACK}`
    const w = c.measureText(content).width
    c.restore()
    return w
  }

  /**
   * 收尾：压暗角 + 加颗粒。
   *
   * **调色不在这里做**：`ctx.filter` 在 headless Chrome 上处理整幅 1280×720
   * 要 319ms/帧（实测），是整个管线里最贵的一步。对比/饱和/亮度改由 ffmpeg
   * 的 `eq` 滤镜在编码时做，那边是免费且更准的。
   */
  finish(opts = {}) {
    const { vignette = 0.2, grain = 1 } = opts
    const c = this.ctx
    if (vignette > 0) {
      const g = c.createRadialGradient(
        this.w / 2, this.h / 2, Math.min(this.w, this.h) * 0.32,
        this.w / 2, this.h / 2, Math.max(this.w, this.h) * 0.72)
      g.addColorStop(0, 'rgba(26,20,34,0)')
      g.addColorStop(1, rgb([26, 20, 34], vignette))
      c.save()
      c.fillStyle = g
      c.fillRect(0, 0, this.w, this.h)
      c.restore()
    }
    if (grain > 0) {
      // 颗粒用预生成的噪点图平铺。
      // **不能用 overlay**：overlay 会把中灰以下的整片区域压黑（实测一帧
      // 亮度 p5 从 120 掉到 6，草地直接变黑块）。用 'soft-light' 才只是
      // 轻微起伏，观感接近纸张纤维。
      c.save()
      c.globalCompositeOperation = 'soft-light'
      c.globalAlpha = 0.06 * grain
      c.fillStyle = c.createPattern(grainTile(), 'repeat')
      c.fillRect(0, 0, this.w, this.h)
      c.restore()
    }
    return this.canvas
  }

  _bbox(pathFn) {
    // 形状太自由，交给调用方给 bbox；没给就退回整幅（慢但正确）
    return { x: 0, y: 0, w: this.w, h: this.h }
  }
}

//: 中文字体栈（Windows 优先微软雅黑）
export const FONT_STACK = '"Microsoft YaHei","PingFang SC","Noto Sans CJK SC","Source Han Sans SC",sans-serif'

let grainCache = null

function grainTile() {
  if (grainCache) return grainCache
  const size = 128
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = size
  const c = canvas.getContext('2d')
  const img = c.createImageData(size, size)
  for (let i = 0; i < img.data.length; i += 4) {
    const v = 118 + (hash01(`grain${i}`) - 0.5) * 74
    img.data[i] = v
    img.data[i + 1] = v
    img.data[i + 2] = v
    img.data[i + 3] = 255
  }
  c.putImageData(img, 0, 0)
  grainCache = canvas
  return canvas
}

// ---------------------------------------------------------------- 形状工具

export function bboxOf(points) {
  let x0 = Infinity
  let y0 = Infinity
  let x1 = -Infinity
  let y1 = -Infinity
  for (const [x, y] of points) {
    if (x < x0) x0 = x
    if (y < y0) y0 = y
    if (x > x1) x1 = x
    if (y > y1) y1 = y
  }
  if (!Number.isFinite(x0)) return null
  return { x: x0, y: y0, w: Math.max(1, x1 - x0), h: Math.max(1, y1 - y0) }
}

export const rectPoints = (x0, y0, x1, y1) => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]

export function ellipsePoints(cx, cy, rx, ry, count = 22) {
  const out = []
  for (let i = 0; i < count; i++) {
    const a = (i / count) * Math.PI * 2
    out.push([cx + Math.cos(a) * rx, cy + Math.sin(a) * ry])
  }
  return out
}

export function arcPoints(cx, cy, rx, ry, start, end, count = 18) {
  const out = []
  for (let i = 0; i < count; i++) {
    const a = start + ((end - start) * i) / (count - 1)
    out.push([cx + Math.cos(a) * rx, cy + Math.sin(a) * ry])
  }
  return out
}

/** 远山的起伏轮廓（闭合到画面底部）。 */
export function hillPoints(width, baseY, amplitude, seed = 'hill', count = 9, phase = 0) {
  const pts = []
  for (let i = 0; i <= count; i++) {
    const x = (width * i) / count
    const h = (hash01(`${seed}${i}`) - 0.5) * 2 * amplitude
    const wave = Math.sin(i * 1.7 + phase) * amplitude * 0.45
    pts.push([x, baseY + h + wave])
  }
  pts.push([width, baseY + amplitude * 3])
  pts.push([0, baseY + amplitude * 3])
  return pts
}
