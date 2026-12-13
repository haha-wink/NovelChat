/**
 * 美术层：从 huashu-art-motion 的 ``lib/render.js`` / ``brush.js`` / ``medium.js``
 * / ``finish.js`` 移植过来的「画材」。
 *
 * ## 为什么要这一层
 *
 * 上一版的画面是「水彩色块 + 柔和阴影」，看着像插画但不像**一部片子**：
 * 角色是扁平的、光没有方向、整帧没有质感收尾。huashu 的规范里把这种
 * 症状叫「一眼 AI 味」和「贴上去的剪贴画」——角色没有过一遍画材处理。
 *
 * 这一层补的就是四件事：
 *
 * 1. **赛璐珞硬阴影**（``cel``）：吉卜力/新海诚的两色分面。背光侧是
 *    **一条硬边带**，不是高斯糊出来的渐变。做法是把形状减去「沿光方向
 *    平移后的自己」，剩下的月牙就是阴影带。这是动画感的关键。
 * 2. **厚涂高光**（``impasto``）：一笔 = 一束平行鬃毛，亮度各自抖。
 *    用在头发、水光、瓷器上，读成「被刷开的一坨颜料」。
 * 3. **投影**（``castShadow``）：剪影剪切仿射后整体乘上去，
 *    重叠处不会加深（先画进离屏再整体叠）。
 * 4. **成片质感**（``finishFilm``）：泛光 + 颗粒 + 暗角 + 微暖。
 *    huashu 的 ``finish`` 预设里 ``film`` 就是给叙事片用的。
 *
 * ## 性能
 *
 * ``bloom`` 在 1/6 尺寸上做模糊再放大叠回——整幅 ``ctx.filter`` 模糊要
 * 300ms（实测），缩小后只要 3ms。所有花招都遵守这条：**永远在小的离屏上糊**。
 */

import { clamp, rgb, mix, shade, hash01, hashRange } from './paint.js'

// ---------------------------------------------------------------------------
// 赛璐珞：硬边阴影带
// ---------------------------------------------------------------------------

/**
 * 把 ``path`` 裁剪到「沿 (dx,dy) 平移后的自己之外」的那一条带。
 *
 * 光从左上来（dx=-1, dy=-0.55 指向背光方向）时，这一条就是背光侧的
 * 月牙。``evenodd`` 让「大矩形 ∪ 平移后的形状」减去原形状。
 */
function clipBeside(c, path, dx, dy) {
  const big = new Path2D()
  big.rect(-80, -80, c.canvas.width + 160, c.canvas.height + 160)
  const m = new Path2D()
  m.addPath(big)
  m.addPath(path, new DOMMatrix().translate(dx, dy))
  c.clip(path)
  c.clip(m, 'evenodd')
}

/**
 * 赛璐珞上色：底色 → 背光侧硬阴影 → 受光侧亮边 → 描线。
 *
 * @param c     2d context
 * @param path  Path2D（形状）
 * @param base  底色 [r,g,b]
 * @param opts  shade 阴影色 / rim 亮边色 / sd 阴影宽度 / rw 亮边宽度
 *              line 描线色 / lw 线宽 / lx,ly 光方向
 */
export function cel(c, path, base, opts = {}) {
  const {
    shade: sh = null, rim = null, sd = 22, rw = 7,
    line = null, lw = 2.2, lx = -1, ly = -0.55,
  } = opts
  c.save()
  c.fillStyle = rgb(base)
  c.fill(path)
  if (sh) {
    c.save()
    clipBeside(c, path, lx * sd, ly * sd)
    c.fillStyle = rgb(sh)
    c.fill(path)
    c.restore()
  }
  if (rim) {
    c.save()
    clipBeside(c, path, -lx * rw, -ly * rw)
    c.fillStyle = rgb(rim)
    c.fill(path)
    c.restore()
  }
  if (line && lw > 0) {
    c.strokeStyle = rgb(line)
    c.lineWidth = lw
    c.lineJoin = 'round'
    c.stroke(path)
  }
  c.restore()
}

/** 点列 → Path2D（Catmull-Rom 平滑，手绘轮廓不出现折角）。 */
export function smoothPath(pts, closed = true, k = 0.5) {
  const p = new Path2D()
  const n = pts.length
  if (n < 2) return p
  const at = (i) => pts[closed ? (i + n) % n : Math.max(0, Math.min(n - 1, i))]
  p.moveTo(pts[0][0], pts[0][1])
  const last = closed ? n : n - 1
  for (let i = 0; i < last; i++) {
    const p0 = at(i - 1), p1 = at(i), p2 = at(i + 1), p3 = at(i + 2)
    p.bezierCurveTo(
      p1[0] + (p2[0] - p0[0]) * k / 3, p1[1] + (p2[1] - p0[1]) * k / 3,
      p2[0] - (p3[0] - p1[0]) * k / 3, p2[1] - (p3[1] - p1[1]) * k / 3,
      p2[0], p2[1])
  }
  if (closed) p.closePath()
  return p
}

/** 椭圆/圆形 → Path2D。 */
export function ellipsePath(cx, cy, rx, ry, n = 20) {
  const pts = []
  for (let i = 0; i < n; i++) {
    const a = (i / n) * Math.PI * 2
    pts.push([cx + Math.cos(a) * rx, cy + Math.sin(a) * ry])
  }
  return smoothPath(pts, true, 0.55)
}

/** 矩形 → Path2D（带圆角）。 */
export function rectPath(x0, y0, x1, y1, r = 0) {
  const p = new Path2D()
  const rr = Math.min(r, (x1 - x0) / 2, (y1 - y0) / 2)
  if (rr <= 0.5) {
    p.rect(x0, y0, x1 - x0, y1 - y0)
    return p
  }
  p.moveTo(x0 + rr, y0)
  p.lineTo(x1 - rr, y0)
  p.quadraticCurveTo(x1, y0, x1, y0 + rr)
  p.lineTo(x1, y1 - rr)
  p.quadraticCurveTo(x1, y1, x1 - rr, y1)
  p.lineTo(x0 + rr, y1)
  p.quadraticCurveTo(x0, y1, x0, y1 - rr)
  p.lineTo(x0, y0 + rr)
  p.quadraticCurveTo(x0, y0, x0 + rr, y0)
  p.closePath()
  return p
}

// ---------------------------------------------------------------------------
// 厚涂高光
// ---------------------------------------------------------------------------

/**
 * 一笔厚涂：``w`` 宽的一束鬃毛，亮度各自抖，下侧一道淡投影、上侧零星亮点。
 *
 * 只用在**受光处**（金发、水面反光、瓷碗、白衬衣）。上游的坑：
 * 画成「暗影 + 主笔 + 亮脊」三条整齐的线会读成创可贴。
 */
export function impasto(c, pts, w, color, hi = null) {
  const A = pts[0]
  const B = pts[pts.length - 1]
  const ang = Math.atan2(B[1] - A[1], B[0] - A[0])
  const nx = -Math.sin(ang)
  const ny = Math.cos(ang)
  const rand = (i) => hash01(`imp${Math.round(A[0])}_${Math.round(A[1])}_${i}`)
  const nb = Math.max(3, Math.round(w / 1.3))
  c.save()
  c.lineCap = 'round'
  // 下侧的淡投影：让这一笔「离画面有点厚度」
  c.strokeStyle = rgb([40, 18, 6], 0.24)
  c.lineWidth = w * 0.9
  c.beginPath()
  pts.forEach((p, i) => {
    const x = p[0] + nx * w * 0.45 + 1
    const y = p[1] + ny * w * 0.45 + 1.5
    i ? c.lineTo(x, y) : c.moveTo(x, y)
  })
  c.stroke()
  // 鬃毛
  for (let k = 0; k < nb; k++) {
    const o = (k / (nb - 1) - 0.5) * w
    const s0 = rand(k * 3) * 0.25
    const s1 = 1 - rand(k * 3 + 1) * 0.25
    const sh = (rand(k * 3 + 2) - 0.5) * 34 + (k < nb / 2 ? 14 : -10)
    c.strokeStyle = rgb([color[0] + sh, color[1] + sh, color[2] + sh * 0.8],
      0.5 + rand(k * 5) * 0.45)
    c.lineWidth = 1.4 + rand(k * 7) * 1.2
    c.beginPath()
    const n = pts.length - 1
    for (let i = 0; i <= 8; i++) {
      const q = s0 + (s1 - s0) * (i / 8)
      const j = Math.min(n - 1, Math.floor(q * n))
      const f = q * n - j
      const x = pts[j][0] + (pts[j + 1][0] - pts[j][0]) * f + nx * o
      const y = pts[j][1] + (pts[j + 1][1] - pts[j][1]) * f + ny * o
      i ? c.lineTo(x, y) : c.moveTo(x, y)
    }
    c.stroke()
  }
  // 上侧的亮点
  const hiCol = hi || [255, 250, 232]
  c.fillStyle = rgb(hiCol, 0.65)
  for (let k = 0; k < 2 + w / 3; k++) {
    const q = rand(100 + k)
    const x = A[0] + (B[0] - A[0]) * q - nx * w * 0.3
    const y = A[1] + (B[1] - A[1]) * q - ny * w * 0.3
    c.beginPath()
    c.arc(x, y, 0.9 + rand(200 + k), 0, Math.PI * 2)
    c.fill()
  }
  c.restore()
}

// ---------------------------------------------------------------------------
// 投影
// ---------------------------------------------------------------------------

/**
 * 落地投影：把所有剪影先画进一张离屏（纯黑），再用剪切仿射压到地上，
 * 整体乘上去——重叠处不会加深（逐个画会叠成黑块）。
 *
 * @param layers [[groundY, drawFn], ...]，drawFn 在离屏上画黑色剪影
 * @param opts   kx 影子往右倒的程度（越大影子越长，黄昏）；ky 前后压缩
 */
export function castShadow(c, layers, opts = {}) {
  const {
    kx = 1, ky = 0.22, clipY = 0, alpha = 0.42, blur = 2.2, key = 'cast',
  } = opts
  const W = c.canvas.width
  const H = c.canvas.height
  const off = document.createElement('canvas')
  off.width = W
  off.height = H
  const g = off.getContext('2d')
  g.fillStyle = '#000'
  g.strokeStyle = '#000'
  for (const [gy, fn] of layers) {
    g.setTransform(1, 0, -kx, ky, kx * gy, gy * (1 - ky))
    fn(g)
  }
  g.setTransform(1, 0, 0, 1, 0, 0)
  c.save()
  c.beginPath()
  c.rect(0, clipY, W, H - clipY)
  c.clip()
  c.globalAlpha = alpha
  if (blur > 0) c.filter = `blur(${blur}px)`
  c.drawImage(off, 0, 0)
  c.filter = 'none'
  c.restore()
  return off
}

// ---------------------------------------------------------------------------
// 光
// ---------------------------------------------------------------------------

/** 光池：一团径向渐变的光（画在 context 上，用 lighter 叠）。 */
export function lightPool(g, x, y, r, color, a = 0.5) {
  const rg = g.createRadialGradient(x, y, 0, x, y, r)
  rg.addColorStop(0, rgb(color, a))
  rg.addColorStop(0.45, rgb(color, a * 0.55))
  rg.addColorStop(1, rgb(color, 0))
  g.fillStyle = rg
  g.fillRect(x - r, y - r, r * 2, r * 2)
}

/**
 * 整幅乘一张光照图。
 *
 * 夜景、烛光、逆光都用这个：先正常画（亮态），再整幅 ``multiply`` 一张
 * 光照图。比逐个物体画明暗统一得多，也不会出现「人物是亮的、背景是暗的」
 * 那种贴纸感。
 */
export function applyLight(c, map) {
  c.save()
  c.globalCompositeOperation = 'multiply'
  c.drawImage(map, 0, 0)
  c.restore()
}

/** 造一张光照图：环境光打底 + 光池（已用 lighter 叠好）。 */
export function lightMap(w, h, ambient, fn) {
  const off = document.createElement('canvas')
  off.width = w
  off.height = h
  const g = off.getContext('2d')
  g.fillStyle = rgb(ambient)
  g.fillRect(0, 0, w, h)
  g.globalCompositeOperation = 'lighter'
  fn(g)
  g.globalCompositeOperation = 'source-over'
  return off
}

// ---------------------------------------------------------------------------
// 成片质感（huashu ``finish.js`` 的 film 预设）
// ---------------------------------------------------------------------------

const finishCache = {}

function scratch(key, w, h) {
  let item = finishCache[key]
  if (!item || item.width !== w || item.height !== h) {
    item = document.createElement('canvas')
    item.width = w
    item.height = h
    finishCache[key] = item
  }
  return item
}

let grainTiles = null

/** 三张 256×256 的颗粒 tile（固定种子，24fps 换格）。 */
function grain() {
  if (grainTiles) return grainTiles
  grainTiles = []
  for (let k = 0; k < 3; k++) {
    const cv = document.createElement('canvas')
    cv.width = cv.height = 256
    const g = cv.getContext('2d')
    const im = g.createImageData(256, 256)
    for (let i = 0; i < 256 * 256; i++) {
      const v = 128 + (hash01(`g${k}${i}`) + hash01(`g${k}b${i}`)
        + hash01(`g${k}c${i}`) - 1.5) * 90
      im.data[i * 4] = v
      im.data[i * 4 + 1] = v
      im.data[i * 4 + 2] = v
      im.data[i * 4 + 3] = 255
    }
    g.putImageData(im, 0, 0)
    grainTiles.push(cv)
  }
  return grainTiles
}

/** 成片质感预设（照抄 huashu 的标定值）。 */
export const FINISH_PRESETS = {
  clean: {},
  // 任何深色/浅色底都不显脏，口播片默认
  soft: { vignette: 0.20, bloom: 0.10, grain: 0.030 },
  // 叙事片、故事型：暗角更重、泛光、可见颗粒、一点暖
  film: { vignette: 0.30, bloom: 0.13, grain: 0.055, warm: 0.035 },
  // 需要抓眼的段落：对比 + 饱和各抬一点
  punch: { vignette: 0.16, bloom: 0.09, contrast: 1.07, saturate: 1.10 },
}

/**
 * 后期：泛光 + 暖罩 + 颗粒 + 暗角。
 *
 * 顺序有讲究：泛光要在颗粒**之前**（颗粒盖在光晕上才像胶片），
 * 暗角放最后（压住边角的泛光）。
 *
 * @param opts 预设名或参数对象；``bloom`` 是强度 0–0.4
 */
export function finishFilm(c, t, opts = 'film', fps = 24) {
  const o = typeof opts === 'string'
    ? (FINISH_PRESETS[opts] || {})
    : { ...(FINISH_PRESETS[opts.preset || 'film'] || {}), ...opts }
  if (!o || !Object.keys(o).length) return
  const W = c.canvas.width
  const H = c.canvas.height

  // 1. 泛光：缩小到 1/6 再糊再放大，比整幅 filter 快 100 倍
  if (o.bloom > 0) {
    const sw = Math.max(64, Math.round(W / 6))
    const sh = Math.max(64, Math.round(H / 6))
    const s = scratch('bloom', sw, sh)
    const g = s.getContext('2d')
    g.setTransform(1, 0, 0, 1, 0, 0)
    g.clearRect(0, 0, sw, sh)
    g.filter = 'blur(5px) brightness(1.15)'
    g.drawImage(c.canvas, 0, 0, sw, sh)
    g.filter = 'none'
    c.save()
    c.setTransform(1, 0, 0, 1, 0, 0)
    c.globalCompositeOperation = 'screen'
    c.globalAlpha = clamp(o.bloom, 0, 0.5)
    c.imageSmoothingQuality = 'high'
    c.drawImage(s, 0, 0, W, H)
    c.restore()
  }

  // 2. 暖罩
  if (o.warm > 0) {
    c.save()
    c.setTransform(1, 0, 0, 1, 0, 0)
    c.globalCompositeOperation = 'soft-light'
    c.fillStyle = rgb([255, 190, 120], clamp(o.warm, 0, 0.2) * 2)
    c.fillRect(0, 0, W, H)
    c.restore()
  }

  // 3. 颗粒：24fps 换格
  if (o.grain > 0) {
    const tiles = grain()
    const f = Math.floor(t * fps + 1e-6)
    const tile = tiles[((f % 3) + 3) % 3]
    const ox = Math.floor(hash01(`ox${f}`) * 256)
    const oy = Math.floor(hash01(`oy${f}`) * 256)
    c.save()
    c.setTransform(1, 0, 0, 1, 0, 0)
    c.globalCompositeOperation = 'soft-light'
    c.globalAlpha = clamp(o.grain, 0, 0.2) * 3.2
    c.fillStyle = c.createPattern(tile, 'repeat')
    c.translate(-ox, -oy)
    c.fillRect(ox, oy, W, H)
    c.restore()
  }

  // 4. 暗角
  if (o.vignette > 0) {
    const R = Math.hypot(W, H) / 2
    const g = c.createRadialGradient(W / 2, H / 2, R * 0.45, W / 2, H / 2, R)
    g.addColorStop(0, rgb([0, 0, 0], 0))
    g.addColorStop(1, rgb([0, 0, 0], clamp(o.vignette, 0, 0.7)))
    c.save()
    c.setTransform(1, 0, 0, 1, 0, 0)
    c.fillStyle = g
    c.fillRect(0, 0, W, H)
    c.restore()
  }
}

// ---------------------------------------------------------------------------
// 大气
// ---------------------------------------------------------------------------

/**
 * 空气透视：远处压一层大气色。
 *
 * 吉卜力的远景永远「灰一点、蓝一点」——不加这层，远山和近树是一个颜色，
 * 画面就没有纵深。按 y 渐变：越靠地平线越浓。
 */
export function aerial(c, horizonY, color, opts = {}) {
  const { strength = 0.22, spread = 0.34, blend = 'source-over' } = opts
  const W = c.canvas.width
  const H = c.canvas.height
  const g = c.createLinearGradient(0, horizonY - H * spread, 0, horizonY + H * 0.04)
  g.addColorStop(0, rgb(color, 0))
  g.addColorStop(0.7, rgb(color, strength))
  g.addColorStop(1, rgb(color, strength * 0.55))
  c.save()
  c.globalCompositeOperation = blend
  c.fillStyle = g
  c.fillRect(0, horizonY - H * spread, W, H * spread + H * 0.04)
  c.restore()
}

/**
 * 丁达尔光柱：从光源往一个方向散开的锥形光。
 *
 * 用 ``screen`` 叠，所以底下的东西不会被遮住，只是被照亮——
 * 这是新海诚那套「逆光房间里一道道光」的做法。
 */
export function godRays(c, origin, angle, opts = {}) {
  const {
    count = 7, length = null, width = 0.06, color = [255, 240, 200],
    strength = 0.16, spread = 0.42, seed = 'ray',
  } = opts
  const W = c.canvas.width
  const H = c.canvas.height
  const L = length || Math.hypot(W, H)
  c.save()
  c.setTransform(1, 0, 0, 1, 0, 0)
  c.globalCompositeOperation = 'screen'
  c.translate(origin[0], origin[1])
  for (let i = 0; i < count; i++) {
    const a = angle + (hash01(`${seed}a${i}`) - 0.5) * spread
    const w = width * (0.5 + hash01(`${seed}w${i}`))
    const alpha = strength * (0.4 + hash01(`${seed}i${i}`) * 0.6)
    const g = c.createLinearGradient(0, 0, Math.cos(a) * L, Math.sin(a) * L)
    g.addColorStop(0, rgb(color, alpha))
    g.addColorStop(0.55, rgb(color, alpha * 0.45))
    g.addColorStop(1, rgb(color, 0))
    c.fillStyle = g
    c.beginPath()
    c.moveTo(0, 0)
    c.lineTo(Math.cos(a - w) * L, Math.sin(a - w) * L)
    c.lineTo(Math.cos(a + w) * L, Math.sin(a + w) * L)
    c.closePath()
    c.fill()
  }
  c.restore()
}

/**
 * 镜头光晕：沿「光源 → 画心」连线排一串彩色光斑 + 一个星芒。
 *
 * 这是新海诚的标志之一。只在**真的对着光源**的镜头上用——
 * 每个镜头都加就变成廉价滤镜了。
 */
export function lensFlare(c, sun, opts = {}) {
  const {
    strength = 0.5, color = [255, 246, 214], ghosts = 5, starburst = true,
  } = opts
  const W = c.canvas.width
  const H = c.canvas.height
  const cx = W / 2
  const cy = H / 2
  const dx = cx - sun[0]
  const dy = cy - sun[1]
  c.save()
  c.setTransform(1, 0, 0, 1, 0, 0)
  c.globalCompositeOperation = 'screen'
  // 光斑：沿连线，越远越小越淡
  for (let i = 1; i <= ghosts; i++) {
    const q = i / (ghosts + 1)
    const x = sun[0] + dx * q * 1.7
    const y = sun[1] + dy * q * 1.7
    const r = Math.min(W, H) * (0.10 - q * 0.06)
    const hue = i % 2 ? color : mix(color, [180, 220, 255], 0.5)
    const g = c.createRadialGradient(x, y, 0, x, y, r)
    g.addColorStop(0, rgb(hue, strength * 0.30 * (1 - q)))
    g.addColorStop(0.6, rgb(hue, strength * 0.14 * (1 - q)))
    g.addColorStop(1, rgb(hue, 0))
    c.fillStyle = g
    c.beginPath()
    c.arc(x, y, r, 0, Math.PI * 2)
    c.fill()
  }
  // 星芒
  if (starburst) {
    const len = Math.min(W, H) * 0.34
    for (let k = 0; k < 4; k++) {
      const a = (k / 4) * Math.PI + 0.2
      const g = c.createLinearGradient(
        sun[0] - Math.cos(a) * len, sun[1] - Math.sin(a) * len,
        sun[0] + Math.cos(a) * len, sun[1] + Math.sin(a) * len)
      g.addColorStop(0, rgb(color, 0))
      g.addColorStop(0.5, rgb(color, strength * 0.42))
      g.addColorStop(1, rgb(color, 0))
      c.strokeStyle = g
      c.lineWidth = 1.6 + k * 0.4
      c.beginPath()
      c.moveTo(sun[0] - Math.cos(a) * len, sun[1] - Math.sin(a) * len)
      c.lineTo(sun[0] + Math.cos(a) * len, sun[1] + Math.sin(a) * len)
      c.stroke()
    }
  }
  c.restore()
}

export default {
  cel, smoothPath, ellipsePath, rectPath, impasto, castShadow,
  lightPool, applyLight, lightMap, finishFilm, FINISH_PRESETS,
  aerial, godRays, lensFlare,
}
